"""Schedules approved posts in Buffer (GraphQL API). Nothing else in this project talks to Buffer."""
import datetime as dt, json, os, shlex, shutil, subprocess, time, urllib.request

import approval, common, hub

API = "https://api.buffer.com"

CREATE = """mutation($input: CreatePostInput!){ createPost(input:$input){ __typename
  ... on PostActionSuccess { post { id status dueAt } } ... on MutationError { message } } }"""
POSTS = """query($i: PostsInput!){ posts(first: 50, input: $i){ edges { node { id status dueAt sentAt error { message }
  metrics { type value unit } metricsUpdatedAt } } } }"""
DELETE = """mutation($i: DeletePostInput!){ deletePost(input:$i){ __typename ... on VoidMutationError { message } } }"""


def env(name: str) -> str:
    if not os.environ.get(name):
        raise common.Refused(f"{name} is not set")
    return os.environ[name]


def call(query: str, variables: dict) -> dict:
    req = urllib.request.Request(API, json.dumps({"query": query, "variables": variables}).encode(),
                                 {"Authorization": f"Bearer {env('BUFFER_API_KEY')}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def channel_posts(channel: str) -> list[dict]:
    r = call(POSTS, {"i": {"organizationId": env("BUFFER_ORGANIZATION_ID"), "filter": {"channelIds": [channel]}}})
    if r.get("errors"):
        raise common.Refused(f"Buffer: {r['errors'][0].get('message')}")
    return [e["node"] for e in r["data"]["posts"]["edges"]]


def delete(post_id: str) -> None:
    r = call(DELETE, {"i": {"id": post_id}})
    result = (r.get("data") or {}).get("deletePost") or {}
    if result.get("__typename") != "DeletePostSuccess":
        raise common.Refused(f"Buffer did not delete {post_id}: {result.get('message') or r}")


def free_slot(cfg: dict, wanted: dt.datetime, taken: set, now: dt.datetime) -> dt.datetime:
    """The wanted slot if it is free and more than 15 minutes ahead, else the first free one after it, never before."""
    start = max(wanted, now + dt.timedelta(minutes=15)).astimezone(common.zone(cfg))
    monday = (start - dt.timedelta(days=start.weekday())).date()
    for offset in range(6):
        for slot in common.week_slots(cfg, monday + dt.timedelta(weeks=offset)):
            if slot >= start and slot not in taken:
                return slot
    raise common.Refused("no free slot in the next 6 weeks")


def _served(url: str, size: int) -> bool:
    """True when url answers with exactly size bytes (a just-deployed site may still serve the previous
    deployment, or a 200 fallback page, for a while after the upload command returns)."""
    req = urllib.request.Request(url, headers={"User-Agent": "social-drafts"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            length = r.headers.get("Content-Length")
            return int(length) == size if length is not None else len(r.read()) == size
    except (OSError, ValueError):
        return False


def wait_online(expected: dict, timeout: float = 180, interval: float = 5) -> None:
    """Waits until every expected url serves its file size, else refuses (the post stays approved)."""
    deadline = time.monotonic() + timeout
    pending = dict(expected)
    while pending:
        pending = {url: size for url, size in pending.items() if not _served(url, size)}
        if not pending:
            return
        if time.monotonic() >= deadline:
            raise common.Refused(f"media not reachable yet: {', '.join(sorted(pending))}")
        time.sleep(interval)


def publish_media(cfg: dict, week: dict, post: dict) -> list[dict]:
    """Copies the files of one approved post to the public folder, uploads it and returns Buffer's asset list."""
    if not post["files"]:
        return []
    base = env("SOCIAL_MEDIA_BASE_URL").rstrip("/")
    folder = common.PUBLIC / cfg["id"] / week["folder"]
    folder.mkdir(parents=True, exist_ok=True)
    for source in approval.media_paths(cfg, week, post):
        shutil.copy(source, folder / source.name)
    command = os.environ.get("SOCIAL_MEDIA_PUBLISH_CMD")   # unset when the public folder is served as it is
    if command:
        args = [a.replace("{dir}", str(common.PUBLIC)) for a in shlex.split(command)]
        r = subprocess.run(args, capture_output=True, text=True, timeout=600)
        if r.returncode:
            raise common.Refused(f"media upload failed: {(r.stderr or r.stdout)[-300:]}")
        # The upload returning does not mean the public site serves the new files yet: Buffer fetches
        # the urls itself, so hand them over only once they answer with the files' own sizes.
        wait_online({f"{base}/{cfg['id']}/{week['folder']}/{name}": (folder / name).stat().st_size
                     for name in post["files"]})
    url = f"{base}/{cfg['id']}/{week['folder']}"
    main = post["files"][0]
    if main.endswith(".pdf"):   # the second file is the cover
        return [{"document": {"url": f"{url}/{main}", "thumbnailUrl": f"{url}/{post['files'][1]}", "title": post["title"]}}]
    if main.endswith(".mp4"):
        return [{"video": {"url": f"{url}/{main}"}}]
    return [{"image": {"url": f"{url}/{main}"}}]


def schedule(name: str, dry_run: bool = False, now: dt.datetime | None = None) -> tuple[list[str], list[str]]:
    """Returns (what was done, what needs attention). A dry run touches neither the network nor the store."""
    cfg = common.account(name)
    with common.lock(name):
        return _schedule(cfg, dry_run, now or dt.datetime.now(dt.timezone.utc))


def _schedule(cfg: dict, dry_run: bool, now: dt.datetime) -> tuple[list[str], list[str]]:
    name, channel = cfg["id"], common.channel(cfg)
    done, alerts = [], []
    weeks = [(p, json.loads(p.read_text())) for p in common.weeks(name)]
    existing = {}
    if not dry_run:
        if not channel:
            raise common.Refused(f"no Buffer channel for {name}")
        try:
            existing = {p["id"]: p for p in channel_posts(channel)}
        except (OSError, ValueError) as e:   # network, HTTP status or unreadable answer; nothing was sent
            raise common.Refused(f"could not read Buffer: {e}") from None
        seen_file = common.DATA / name / "reported.json"   # a failed Buffer post is reported once
        seen = set(json.loads(seen_file.read_text())) if seen_file.exists() else set()
        for p in existing.values():
            if p.get("status") == "error" and p["id"] not in seen:
                alerts.append(f"Buffer post {p['id']} failed: {(p.get('error') or {}).get('message', 'no reason given')}")
                seen.add(p["id"])
        common.write_json(seen_file, sorted(seen))
    taken = {dt.datetime.fromisoformat(p["dueAt"].replace("Z", "+00:00"))
             for p in existing.values() if p.get("status") in ("scheduled", "sending") and p.get("dueAt")}

    for path, week in weeks:
        for fmt, post in week["posts"].items():
            ref = f"{name}/{week['week']}/{fmt}"
            if post["status"] == "sending":
                alerts.append(f"{ref}: outcome of an earlier send unknown, check Buffer then \"reopen --deleted\"")
            if post["status"] != "approved":
                continue
            if hub.held(cfg, post.get("approval", {}).get("by")):
                alerts.append(f"{ref}: approved in the hub, which is not configured: not sent")
                continue
            try:
                if not approval.is_approved(cfg, week, fmt):
                    alerts.append(f"{ref}: text, media or channel changed since approval, back to pending")
                    if not dry_run:
                        post["status"] = "pending"
                        post.pop("approval", None)
                        common.write_json(path, week)
                    continue
                old = post.get("replaces")
                slot = free_slot(cfg, dt.datetime.fromisoformat(post["due"]), taken, now)
                due = slot.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
                if dry_run:
                    taken.add(slot)
                    done.append(f"(dry run) {ref} -> {slot:%a %d %b %H:%M %Z}")
                    continue
                if old and existing.get(old, {}).get("status") not in ("draft", "error"):
                    alerts.append(f"{ref}: the old Buffer post {old} is not a draft: move it to drafts in Buffer, or "
                                  "delete it and run \"reopen --deleted\"")
                    continue
                entry = {"text": post["text"], "channelId": channel, "schedulingType": "automatic",
                         "mode": "customScheduled", "dueAt": due}
                assets = publish_media(cfg, week, post)
                if assets:
                    entry["assets"] = assets
                post["status"] = "sending"   # written before the call: a crash must not lead to a second send
                common.write_json(path, week)
                r = call(CREATE, {"input": entry})
                result = (r.get("data") or {}).get("createPost") or {}
                if result.get("__typename") != "PostActionSuccess":
                    post["status"] = "approved"
                    common.write_json(path, week)
                    alerts.append(f"Buffer refused {ref}: {result.get('message') or r}")
                    continue
                post.update(status="scheduled", buffer_post=result["post"]["id"], scheduled_for=due)
                post.pop("replaces", None)
                common.write_json(path, week)
                taken.add(slot)
                done.append(f"{ref} scheduled for {slot:%a %d %b %H:%M %Z}, Buffer post {result['post']['id']}")
                if old:
                    try:
                        delete(old)
                    except Exception as e:
                        alerts.append(f"{ref}: old draft {old} is still in Buffer ({e})")
            except Exception as e:   # one post failing must not stop the others
                alerts.append(f"{ref}: {e}")
    return done, alerts

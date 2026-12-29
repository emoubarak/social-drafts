"""The human gate. An approval is tied to a fingerprint of exactly what was shown: any change voids it."""
import datetime as dt, hashlib, json

import common, generate

# Values of approval["by"] that mean "approved in the hub". "routines" is the stored value of earlier data, still
# written so that an older version keeps honouring withdrawals.
HUB = ("routines", "hub")

def locate(ref: str) -> tuple[dict, str, object, str]:
    """"account/2030-01-07/text" -> (account config, week date, week file, format)."""
    parts = ref.split("/")
    if len(parts) != 3:
        raise common.Refused(f"a post is named account/week/format, not {ref!r}")
    name, monday, fmt = parts
    cfg = common.account(name)
    try:
        dt.date.fromisoformat(monday)
    except ValueError:
        raise common.Refused(f"not a date: {monday!r}") from None
    path = common.week_file(name, monday)
    if not path.exists() or fmt not in json.loads(path.read_text())["posts"]:
        raise common.Refused(f"no such post: {ref}")
    return cfg, monday, path, fmt


def media_paths(cfg: dict, week: dict, post: dict) -> list:
    return [common.DATA / cfg["id"] / "media" / week["folder"] / f for f in post["files"]]


def fingerprint(cfg: dict, week: dict, fmt: str) -> str:
    post = week["posts"][fmt]
    h = hashlib.sha256()
    h.update(json.dumps([cfg["id"], week["week"], fmt, common.channel(cfg), post["text"], post["title"],
                         week["folder"]]).encode())
    extra = [post[k] for k in ("farcaster_text", "only", "channel") if post.get(k)]
    if extra:
        h.update(json.dumps(extra).encode())
    h.update(media_hash(cfg, week, post).encode())
    return h.hexdigest()


def media_hash(cfg: dict, week: dict, post: dict) -> str:
    h = hashlib.sha256()
    for p in media_paths(cfg, week, post):
        if not p.is_file():
            raise common.Refused(f"media file missing: {p}")
        h.update(p.name.encode() + hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def shown_hash(cfg: dict, week: dict, post: dict) -> str:
    """Everything a hub draft shows besides its editable text."""
    extra = [post.get(k) for k in ("farcaster_text", "only", "channel")]
    return hashlib.sha256((json.dumps(extra) + media_hash(cfg, week, post)).encode()).hexdigest()


def approve_from_hub(cfg: dict, week: dict, fmt: str, text: str) -> bool:
    """A person approved `text` in the approval hub. Refused (False) if anything else changed since the draft was shown."""
    post = week["posts"][fmt]
    if not text.strip() or post.get("draft", {}).get("shown") != shown_hash(cfg, week, post):
        return False
    api = common.publisher(cfg) == "api"
    if api and post["draft"].get("publisher") != "api":
        return False   # it was shown as "typed for your click", not as "published by the approval"
    post["text"], post["status"] = text.strip(), "approved"
    post["approval"] = {"hash": fingerprint(cfg, week, fmt), "by": "routines",
                        "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                        **({"publisher": "api"} if api else {})}
    return True


def is_approved(cfg: dict, week: dict, fmt: str) -> bool:
    post = week["posts"][fmt]
    return post["status"] == "approved" and post.get("approval", {}).get("hash") == fingerprint(cfg, week, fmt)


def describe(ref: str) -> str:
    cfg, _, path, fmt = locate(ref)
    week = json.loads(path.read_text())
    post = week["posts"][fmt]
    if cfg.get("platform") == "x":
        lines = [f"{ref}  [{post['status']}]  {cfg['name']} @{cfg.get('handle', '')}, slot {post['due']}", "", post["text"], ""]
        if post.get("farcaster_text"):
            lines += ["Farcaster text:", post["farcaster_text"], ""]
        lines += [f"file: {p}" for p in media_paths(cfg, week, post)]
        if common.publisher(cfg) == "api" and post.get("only") != "farcaster":
            lines += ["", "Approving publishes it: sent through the X API at its slot, no further click. "
                          "X bills $0.015 a post, $0.200 with a link (checked 2026-12-24)."]
            if post["files"]:
                lines += ["It will NOT be sent: it has a visual and the API publisher sends text only."]
        lines += ["", "checks: " + ("; ".join(post.get("findings", [])) or "nothing found")]
        return "\n".join(lines)
    found = generate.findings(cfg, {**week["batch"], **{fmt: {**week["batch"][fmt], "text": post["text"]}}},
                              common.sources(cfg), week.get("plan"))[fmt]
    lines = [f"{ref}  [{post['status']}]  {cfg['name']}, slot {post['due']}",
             f"Buffer channel: {common.channel(cfg) or 'not set'}", "", post["text"], ""]
    lines += [f"file: {p}" for p in media_paths(cfg, week, post)]
    part = week["batch"][fmt]
    if part.get("image"):
        entry = cfg.get("images", {}).get(part["image"], {})
        lines += [f"image: {part['image']} — {entry.get('shows', '')}"]
        if part.get("alt"):
            lines += [f"alt: {part['alt']}"]
    if fmt == "carousel":
        lines += [f"document title: {post['title']}", "slides:"] + [f"  {i}. {s.get('title', '')} | {s.get('text', '')}".rstrip(" |")
                                for i, s in enumerate(week["batch"][fmt]["slides"], 1)]
    elif fmt == "video":
        lines += ["clips: " + ", ".join(week["batch"][fmt].get("clips", [])), "captions on the video:"]
        lines += ["  " + " ".join(c) for c in week["batch"][fmt].get("captions", [])]
        lines += ["  " + c for c in week["batch"][fmt].get("end", [])]
    elif week["batch"][fmt].get("visual"):
        visual = week["batch"][fmt]["visual"]
        lines += ["words on the image:"] + [f"  {visual[k]}" for k in ("kicker", "title", "text") if visual.get(k)]
    lines += ["", "checks: " + ("; ".join(found) if found else "nothing found")]
    return "\n".join(lines)


def _change(ref: str, allowed: tuple, apply) -> dict:
    cfg, _, path, fmt = locate(ref)
    with common.lock(cfg["id"]):
        week = json.loads(path.read_text())
        post = week["posts"][fmt]
        if post["status"] not in allowed:
            raise common.Refused(f"{ref} is {post['status']}: not possible")
        apply(cfg, week, fmt, post)
        if "draft" in post and post["status"] != "approved":
            post["draft"]["closed"] = True   # decided here: the hub draft no longer counts
        common.write_json(path, week)
        return post


def review(ref: str, ask=input, show=print) -> bool:
    """Shows the post and records an approval only if the person types "approve"."""
    cfg, _, path, fmt = locate(ref)
    week = json.loads(path.read_text())
    if week["posts"][fmt]["status"] not in ("pending", "rejected", "approved"):
        raise common.Refused(f"{ref} is {week['posts'][fmt]['status']}: not possible")
    seen = fingerprint(cfg, week, fmt)
    show(describe(ref))
    if ask('\nType "approve" to approve this post: ').strip() != "approve":
        return False

    def apply(cfg, week, fmt, post):
        if fingerprint(cfg, week, fmt) != seen:
            raise common.Refused(f"{ref} changed while you were reading it: review it again")
        post["status"] = "approved"
        post["approval"] = {"hash": seen, "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                            **({"publisher": "api"} if common.publisher(cfg) == "api" else {})}
    _change(ref, ("pending", "rejected", "approved"), apply)
    return True


def edit(ref: str, text: str) -> None:
    def apply(cfg, week, fmt, post):
        if not text.strip():
            raise common.Refused("empty text")
        post["text"], post["status"] = text.strip(), "pending"
        post.pop("approval", None)
        post.pop("api_tries", None)
    _change(ref, ("pending", "rejected", "approved"), apply)


def reject(ref: str) -> None:
    def apply(cfg, week, fmt, post):
        post["status"] = "rejected"
        post.pop("approval", None)
    _change(ref, ("pending", "approved"), apply)


def refused_by_api(post: dict) -> bool:
    """Given up after clear refusals of the X API, with nothing out anywhere."""
    send = post.get("send") or {}
    return bool(post.get("api_tries")) and send.get("x", {}).get("state") == "abandoned" \
        and not any(s.get("state") in ("published", "to_click") for s in send.values())


def reopen(ref: str, deleted: bool = False, posted: bool = False) -> None:
    """Takes a post that reached Buffer back to pending.

    Without --deleted the old Buffer post is remembered: the scheduler replaces it only once it is a draft in Buffer.
    With --deleted the person states that nothing is left in Buffer (or on X, after an X API send of unknown
    outcome). With --posted they state that such a send did reach X: it is recorded as published.
    """
    def apply(cfg, week, fmt, post):
        if post["status"] == "failed":
            if not refused_by_api(post):
                raise common.Refused(f"{ref} is failed: only a post the X API refused can be reopened")
            post.pop("send")
            post.pop("api_tries")
            post["status"] = "pending"
            post.pop("approval", None)
            return
        sent = post.get("send", {}).get("x", {})
        if sent.get("state") == "sending":
            if not (deleted or posted):
                raise common.Refused(f"{ref}: the outcome of the last send is unknown. Check X, then run reopen "
                                     "--posted if the post is there, or reopen --deleted if it is not")
            if posted:
                sent["state"], post["status"] = "published", "published"
                return
            post.pop("send")
            post.pop("api_tries", None)
        elif posted:
            raise common.Refused(f"{ref}: --posted is only for an X API send of unknown outcome")
        old = post.pop("buffer_post", None) or post.get("replaces")
        if post["status"] == "sending" and not deleted:
            raise common.Refused(f"{ref}: the outcome of the last send is unknown. Check Buffer, delete the post there "
                                 "if it exists, then run reopen --deleted")
        post["status"] = "pending"
        post.pop("approval", None)
        if deleted:
            post.pop("replaces", None)
        elif old:
            post["replaces"] = old
    _change(ref, ("sending", "scheduled", "pending", "failed"), apply)

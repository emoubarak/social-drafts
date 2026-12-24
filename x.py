"""X accounts ("platform": "x"): a week of short posts written from the account's documents, then each approved post
typed into X (and Farcaster) by browser-agents at its slot. The final click is the person's own, unless the account
sets "auto_click": true: the approval then stands for that click. An account with "x_publisher": "api" sends the X post
through the official API instead: there the approval is the publication."""
import datetime as dt, json, re, secrets, shutil, subprocess

import agents, approval, checks, common, farcaster, generate, hub, xapi

EARLY = dt.timedelta(minutes=30)   # prepared by the first hourly run less than 30 minutes before the slot
RETRIES = 3                        # Farcaster preparation that failed before the click


def documents(cfg: dict) -> str:
    docs = [common.sources(cfg)]
    for g in cfg.get("git_sources", []):   # what happened recently, from the commit messages of a repository
        repo, days = common.path_of(cfg, g["repo"]), g.get("days", 8)
        r = subprocess.run(["git", "-C", str(repo), "log", f"--since={days}.days", "--no-merges",
                            "--format=%ad %s%n%b", "--date=short"], capture_output=True, text=True)
        docs.append(f"=== commits of {repo.name}, last {days} days (internal notes) ===\n{r.stdout.strip()[:12000] or '(none)'}")
    return "\n\n".join(docs)


def problems(cfg: dict, text: str, visual: str | None = None, source_text: str = "") -> list[str]:
    """The account's checks. Defaults for X: no link and no hashtag unless the account allows them."""
    allowed = cfg.get("allowed_links", [])
    bare = text
    for link in allowed:
        bare = bare.replace(link, " ")
    rules = {**cfg, "links": {}, "max_hashtags": cfg.get("max_hashtags", 0), "links_allowed": True}
    out = checks.problems(text, rules, source_text=source_text)
    if checks.URL.search(bare):
        out.append("contains a link" + (" other than the allowed one" if allowed else ""))
    numbers = cfg.get("allowed_numbers")
    if numbers is not None:   # a closed list: invented examples in the documents are not a source
        out += [f"number {n} not allowed" for n in sorted(set(checks.NUMBER.findall(bare))) if n not in numbers]
    visuals = cfg.get("visuals", {})
    if visuals:
        v = visuals.get(visual)
        if v is None:
            out.append(f"unknown visual {visual!r}")
        else:
            out += [f"the visual {visual} requires \"{w}\"" for w in v.get("require_all", []) if w.lower() not in text.lower()]
            if v.get("require_any") and not any(w.lower() in text.lower() for w in v["require_any"]):
                out.append(f"the visual {visual} requires one of {v['require_any']}")
    return out


def all_problems(cfg: dict, post: dict, source_text: str) -> list[str]:
    out = problems(cfg, post.get("text", ""), post.get("visual"), source_text)
    if cfg.get("farcaster"):
        out += [f"farcaster: {p}" for p in farcaster.problems(cfg, post.get("farcaster", ""), post.get("visual"))]
    return out


def past_topics(name: str) -> list[str]:
    out = []
    for f in common.weeks(name):
        out += [p.get("topic", "") for p in json.loads(f.read_text())["posts"].values()]
    return [t for t in out if t][-40:]


def write(cfg: dict) -> dict:
    n, fc, plan = len(cfg["slots"]), cfg.get("farcaster"), cfg.get("plan")
    fields = ', "pillar": "...", "call": "call to action", "visual": "key"' if cfg.get("visuals") else ""
    fields += ', "farcaster": "..."' if fc else ""
    rules = list(cfg.get("rules", []))
    links = cfg.get("allowed_links", [])
    rules.append(f"Only one link is possible, exactly {links[0]}, alone on the last line." if links else "No link.")
    rules.append(f"At most {cfg.get('max_hashtags', 0)} hashtags.")
    if cfg.get("forbidden"):
        rules.append("Never use: " + ", ".join(f"\"{w}\"" for w in cfg["forbidden"]))
    if plan:
        rules.append("One post per slot, in this order: " + "; ".join(
            f"post {i + 1} = pillar {p['pillar']}, visual {p['visual']}" for i, p in enumerate(plan)))
    if fc:
        rules.append(f"\"farcaster\" is the Farcaster version of the same post (same idea, other words), at most "
                     f"{fc.get('bytes', 1024)} bytes, no hashtag" + (f", last line exactly {fc['link']}" if fc.get("link") else ""))
    visuals = "".join(f"- {k}: {v['shows']}\n" for k, v in cfg.get("visuals", {}).items())
    docs = documents(cfg)
    prompt = (f"Write the {n} X posts of the week for {cfg['name']} (@{cfg['handle']}), in {cfg.get('language', 'English')}. "
              f"Answer with one JSON object and nothing around it: {{\"posts\": [{{\"text\": \"...\", \"topic\": \"a few words\"{fields}}}]}}\n\n"
              f"Rules:\n- Exactly {n} posts, at most {cfg.get('max_chars', 280)} characters each, all opening differently.\n"
              "- No number, result, name, quote or fact that is not in the documents.\n"
              + "".join(f"- {r}\n" for r in rules)
              + f"- Topics already covered, do not reuse them: {'; '.join(past_topics(cfg['id'])) or '(none)'}.\n"
              + (f"\nVisuals (one per post; the text never describes anything else):\n{visuals}" if visuals else "")
              + f"\nDocuments:\n{docs}")

    def parse(answer):
        found = re.search(r"\{.*\}", answer, re.S)
        if not found:
            raise common.Refused("no JSON object in the model's answer")
        return json.loads(found.group(0))

    def control(batch):
        out = {}
        for i, p in enumerate(batch.get("posts", [])):
            found = all_problems(cfg, p, docs)
            if plan and i < len(plan) and p.get("visual") != plan[i]["visual"]:
                found.append(f"visual must be {plan[i]['visual']}")
            if found:
                out[f"post {i + 1}"] = found
        if len(batch.get("posts", [])) != n:
            out["batch"] = [f"exactly {n} posts are needed"]
        return out

    batch = parse(generate.llm(prompt))
    for _ in range(2):
        bad = control(batch)
        if not bad:
            break
        listed = "\n".join(f"- {k}: {'; '.join(v)}" for k, v in bad.items())
        batch = parse(generate.llm(f"{prompt}\n\nYour first version had these problems, fix them:\n{listed}\n"
                                   f"First version:\n{json.dumps(batch, ensure_ascii=False)}"))
    return {"posts": batch.get("posts", [])[:n]}


def generate_week(name: str, monday: dt.date, batch: dict | None = None, regenerate: bool = False) -> dict:
    cfg = common.account(name)
    path = common.week_file(name, monday.isoformat())
    with common.lock(name):
        if path.exists() and not regenerate:
            return json.loads(path.read_text())
        if path.exists() and any(p.get("send") for p in json.loads(path.read_text())["posts"].values()):
            raise common.Refused(f"{name}/{monday}: a post of this week was already prepared")
        generate.pull_sources(cfg)
        batch = batch or write(cfg)
        folder = f"{monday.isoformat()}-{secrets.token_hex(6)}"
        media = common.DATA / name / "media" / folder
        source_text, posts = common.sources(cfg), {}
        for i, (p, due) in enumerate(zip(batch["posts"], common.week_slots(cfg, monday)), 1):
            files = []
            if cfg.get("visuals") and p.get("visual") in cfg["visuals"]:
                source = common.path_of(cfg, cfg.get("visuals_dir", ".")) / cfg["visuals"][p["visual"]]["file"]
                if not source.is_file():
                    raise common.Refused(f"visual {p['visual']}: {source} is missing")
                media.mkdir(parents=True, exist_ok=True)
                shutil.copy(source, media / source.name)
                files = [source.name]
                if source.suffix == ".mp4" and source.with_suffix(".png").is_file():   # still image for Farcaster
                    shutil.copy(source.with_suffix(".png"), media / source.with_suffix(".png").name)
            post = {"text": p["text"].strip(), "title": "", "files": files, "due": due.isoformat(), "status": "pending",
                    "topic": p.get("topic", "")}
            if cfg.get("farcaster"):
                post["farcaster_text"] = (p.get("farcaster") or "").strip() or farcaster.default_text(cfg, post["text"])
            post["findings"] = problems(cfg, post["text"], p.get("visual"), source_text) + (
                [f"farcaster: {q}" for q in farcaster.problems(cfg, post["farcaster_text"], p.get("visual"))] if cfg.get("farcaster") else [])
            posts[f"post{i}"] = post
        week = {"week": monday.isoformat(), "folder": folder, "batch": batch, "posts": posts}
        common.write_json(path, week)
        return week


def settle(post: dict, ref: str, done: list, alerts: list) -> bool:
    """Follows the person's clicks. True while a platform still waits for one."""
    for platform, s in post.get("send", {}).items():
        if s["state"] != "to_click":
            continue
        status = agents.task_status(s["task"])
        if status == "termine":
            s["state"] = "published"
            done.append(f"{ref} posted on {platform} (task #{s['task']})")
        elif status in ("echec", "annulee"):
            s["state"] = "abandoned"
            alerts.append(f"{ref}: browser-agents task #{s['task']} ({platform}) ended {status}, nothing was posted")
    states = [s["state"] for s in post.get("send", {}).values()]
    if "sending" in states:
        post["status"] = "sending"   # X API, outcome unknown: a person decides
    elif "to_click" in states:
        post["status"] = "typed"
    elif states:
        post["status"] = "published" if "published" in states else "approved" if "retry" in states else "failed"
    return "to_click" in states


def typed(ref: str, platform: str, button: str, task: int, words: str | None) -> str:
    """What happened to a freshly typed post: published by the script, or waiting for the person's click."""
    if words:
        try:
            if agents.task_status(task) == "termine":
                return f"{ref} published on {platform} (task #{task}, auto_click)"
        except Exception:
            pass   # unread: the next run settles it
    return f"{ref} typed into {platform} (task #{task}): click {button} in browser-agents"


def cast(cfg: dict, week: dict, post: dict, ref: str, done: list, alerts: list, save) -> None:
    """Prepares the Farcaster cast; a failure before the click is retried at the next run, a few times."""
    previous = post["send"].get("farcaster", {})
    media = approval.media_paths(cfg, week, post)
    post["send"]["farcaster"] = {"task": None, "state": "preparing", "tries": previous.get("tries", 0)}
    save()   # written before anything opens: never typed twice
    try:
        task = farcaster.prepare(cfg, ref, post.get("farcaster_text") or (post["text"] if post.get("only") else
                                 farcaster.default_text(cfg, post["text"])), media[0] if media else None, post.get("channel"))
    except Exception as e:
        tries = previous.get("tries", 0) + 1
        again = isinstance(e, agents.BeforeClick) and tries <= RETRIES
        post["send"]["farcaster"] = {"task": None, "state": "retry" if again else "abandoned", "tries": tries}
        alerts.append(f"{ref}: not prepared on Farcaster ({e})" + (", retried at the next run" if again else ""))
        save()
        return
    post["send"]["farcaster"] = {"task": task, "state": "to_click"}
    save()
    done.append(typed(ref, "Farcaster", "Cast", task, agents.approval_words(cfg)))


def publish_api(cfg: dict, week: dict, post: dict, ref: str, done: list, alerts: list, save) -> bool:
    """Sends one approved post through the X API. True when it is out. "sending" is written before the call, so that
    nothing can send it twice: only a definite refusal takes it back to approved, a few times."""
    post["send"], post["status"] = {"x": {"task": None, "state": "sending"}}, "sending"
    save()
    try:
        ident = xapi.post(cfg["id"], post["text"], f"{ref.replace('/', '-')}-{post['approval']['hash'][:32]}")
    except xapi.NotPosted as error:
        tries = post.get("api_tries", 0) + 1
        post["api_tries"] = tries
        if tries > RETRIES:
            post["send"]["x"]["state"], post["status"] = "abandoned", "failed"
        else:
            del post["send"]
            post["status"] = "approved"
        save()
        alerts.append(f"{ref}: not published on X ({error})" + ("" if tries > RETRIES else ", retried at the next run"))
        return False
    except Exception as error:
        alerts.append(f"{ref}: {error}. Never retried: check X, then run reopen --posted or --deleted")
        return False
    post["send"]["x"] = {"task": None, "state": "published", "id": ident}
    post["status"] = "published"
    post.pop("api_tries", None)
    save()
    done.append(f"{ref} published on X through the API (post {ident})")
    return True


def schedule(name: str, dry_run: bool = False, now: dt.datetime | None = None) -> tuple[list[str], list[str]]:
    """Prepares at most one due, approved post. Returns (done, alerts)."""
    cfg = common.account(name)
    now = now or dt.datetime.now(dt.timezone.utc)
    words = agents.approval_words(cfg)
    api = common.publisher(cfg) == "api"
    drafts = hub.import_approvals(cfg) if hub.enabled(cfg) and not dry_run else {}
    done, alerts = [], []
    with common.lock(name):
        weeks = [(p, json.loads(p.read_text())) for p in common.weeks(name)]
        waiting = False
        for path, week in weeks:   # 1. follow the clicks and the retries
            for fmt, post in week["posts"].items():
                ref = f"{name}/{week['week']}/{fmt}"
                unknown = post.get("send", {}).get("x", {}).get("state") == "sending"
                if not post.get("send") or dry_run:
                    waiting = waiting or unknown or post.get("status") == "typed"
                    continue
                waiting = waiting or unknown
                if post["send"].get("x", {}).get("state") == "sending":
                    alerts.append(f"{ref}: outcome of an earlier X API send unknown, check X then "
                                  "\"reopen --posted\" or \"reopen --deleted\"")
                if post["send"].get("farcaster", {}).get("state") == "retry":
                    states = [s.get("state") for s in post["send"].values()]
                    if "to_click" not in states and "published" not in states:   # nothing is out yet
                        if post["status"] in ("pending", "rejected"):
                            continue   # edited or refused since: nothing goes out without a new approval
                        if post["status"] == "approved" and (not approval.is_approved(cfg, week, fmt)
                                                             or hub.held(cfg, post["approval"].get("by"))):
                            continue
                    cast(cfg, week, post, ref, done, alerts, lambda: common.write_json(path, week))
                waiting = settle(post, ref, done, alerts) or waiting
                draft = drafts.get(post.get("draft", {}).get("ref", ""))
                if draft and post["status"] == "published":
                    x_done = post["send"].get("x", {}).get("state") == "published"
                    link = f"https://x.com/{cfg['handle']}" if x_done else f"https://farcaster.xyz/{cfg['farcaster']['handle']}"
                    if post["send"].get("x", {}).get("id"):
                        link = f"https://x.com/{cfg['handle']}/status/{post['send']['x']['id']}"
                    hub.published(common.task(cfg, "drafts"), draft, link)
                common.write_json(path, week)
        for path, week in weeks:   # 2. one post at a time, never two in a row
            for fmt, post in week["posts"].items():
                ref = f"{name}/{week['week']}/{fmt}"
                if post["status"] != "approved" or post.get("send") or now < dt.datetime.fromisoformat(post["due"]) - EARLY:
                    continue
                if not approval.is_approved(cfg, week, fmt):
                    alerts.append(f"{ref}: text or media changed since approval, back to pending")
                    if not dry_run:
                        post["status"] = "pending"
                        post.pop("approval", None)
                        common.write_json(path, week)
                    continue
                if hub.held(cfg, post["approval"].get("by")):
                    alerts.append(f"{ref}: approved in the hub, which is not configured: not sent")
                    continue
                by_api = api and post.get("only") != "farcaster"
                if by_api and post["approval"].get("publisher") != "api":
                    alerts.append(f"{ref}: approved before the account switched to the X API, back to pending")
                    if not dry_run:
                        post["status"] = "pending"
                        post.pop("approval", None)
                        common.write_json(path, week)
                    continue
                if by_api and post["files"]:
                    alerts.append(f"{ref}: has a visual and the X API publisher sends text only: not sent (use the "
                                  "browser publisher for this account, or remove the visual)")
                    continue
                if waiting:
                    done.append(f"{ref} waits: the previous post of @{cfg['handle']} is not posted yet")
                    return done, alerts
                if dry_run:
                    how = "published through the X API" if by_api else "typed"
                    done.append(f"(dry run) {ref} would be {how} now ({len(post['text'])} characters)")
                    return done, alerts
                if by_api:
                    if not publish_api(cfg, week, post, ref, done, alerts, lambda: common.write_json(path, week)):
                        return done, alerts
                else:
                    post["send"], post["status"] = {}, "typed"
                if not by_api and post.get("only") != "farcaster":
                    post["send"]["x"] = {"task": None, "state": "preparing"}
                    common.write_json(path, week)   # written before anything opens: never prepared twice
                    media = approval.media_paths(cfg, week, post)
                    try:
                        task = agents.prepare(cfg["browser_profile"], f"[social] X post @{cfg['handle']} {ref}",
                                              post["text"], media[0] if media else None, auto_click=words)
                    except Exception as e:
                        post.pop("send")
                        post["status"] = "approved"
                        common.write_json(path, week)
                        alerts.append(f"{ref}: not prepared ({e})")
                        return done, alerts
                    post["send"]["x"] = {"task": task, "state": "to_click"}
                    done.append(typed(ref, "X", "Post", task, words))
                    common.write_json(path, week)
                if cfg.get("farcaster"):
                    cast(cfg, week, post, ref, done, alerts, lambda: common.write_json(path, week))
                if cfg.get("farcaster") or words and not by_api:
                    settle(post, ref, [] if words else done, alerts)   # with auto_click `typed` already said it
                common.write_json(path, week)
                return done, alerts
    return done, alerts

#!/usr/bin/env python3
"""Optional web dashboard: every drafted post by project and account, with its state (standard library only).

    HOST=127.0.0.1 PORT=8500 python3 dashboard/server.py

GET  /                        the page
GET  /api/social              projects, accounts, posts and what needs attention; ?fresh=1 reads everything again
GET  /api/status              health check
GET  /media/<account>/<path>  post visuals
GET  /avatar/<id>             picture of a Buffer channel, cached (LinkedIn links expire)

A project (projects.json) groups channels: Buffer channel ids, and x-<account> for X accounts. A post's state comes
from the furthest source that knows it: Buffer or the browser task > the approval hub draft > the local store.
Approving stays in the hub or the terminal.
"""
import datetime as dt
import json
import mimetypes
import os
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import agents  # noqa: E402
import buffer  # noqa: E402
import common  # noqa: E402
import hub  # noqa: E402

FREE_SLOTS = int(os.environ.get("SOCIAL_BUFFER_SLOTS") or 10)   # scheduled posts per channel on the free plan
CACHE = Path(os.environ.get("SOCIAL_CACHE") or common.DATA / "cache")
LAST = CACHE / "last.json"   # the last reading, kept across restarts so the page never waits
STATIC = {"/": "index.html", **{"/" + p: p for p in (
    "app.js", "style.css", "apple-ui.css", "fonts/Geist.woff2", "fonts/GeistMono.woff2", "fonts/Inter.woff2", "favicon.svg", "manifest.webmanifest", "sw.js",
    "hub.js", "icons/icon-192.png", "icons/icon-512.png", "icons/maskable-512.png", "icons/apple-touch-icon.png")}}
TTL = 60
CHANNELS_Q = """query($o: OrganizationId!){ channels(input: {organizationId: $o}){ id name displayName service type avatar isDisconnected isLocked } }"""
POSTS_Q = """query($i: PostsInput!){ posts(first: 50, input: $i){ edges { node { id status dueAt text error { message } assets { source thumbnail } } } } }"""
_cache = {"t": 0, "d": None, "error": None}
_lock = threading.Lock()


def links():
    return {"review": os.environ.get("SOCIAL_REVIEW_URL", ""), "buffer": "https://publish.buffer.com/",
            "agents": os.environ.get("SOCIAL_AGENTS_URL", "")}


def allowed_hosts():
    extra = os.environ.get("SOCIAL_HOSTS", "").split(",")
    return {h.strip().lower() for h in [*extra, os.environ.get("HOST", ""), "127.0.0.1", "localhost"] if h.strip()}


def read_json(f, default):
    try:
        return json.loads(Path(f).read_text())
    except Exception:
        return default


def media_url(account, folder, name):
    """URL of a media file of a week, if this server has it."""
    rel = f"{account}/{folder}/{name}"
    if (common.DATA / account / "media" / folder / name).is_file() or (common.PUBLIC / rel).is_file():
        return f"/media/{rel}"
    return None


def media_file(rel):
    """<account>/<folder>/<file>, or <account>/<file> for media published flat."""
    parts = rel.split("/")
    if len(parts) not in (2, 3) or any(p in ("", ".", "..") for p in parts) or parts[-1] == "index.html":
        return None
    places = [common.PUBLIC.joinpath(*parts)]
    if len(parts) == 3:
        places.insert(0, common.DATA / parts[0] / "media" / parts[1] / parts[2])
    return next((f for f in places if f.is_file()), None)


def from_url(url):
    """Public URL of a media -> the same file served here."""
    base = os.environ.get("SOCIAL_MEDIA_BASE_URL", "").rstrip("/")
    if not base or not (url or "").startswith(base + "/"):
        return None
    rel = url[len(base) + 1:]
    return f"/media/{rel}" if media_file(rel) else None


def utc(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(dt.timezone.utc).isoformat() if s else None


def drafts(tasks):
    """Latest hub draft per post ref (a rewrite makes a new one). Read with the rest, so cached with it."""
    latest = {}
    for b in hub.all_drafts() if hub.command() else []:   # newest first
        if b.get("task") in tasks and b.get("ref") and b["ref"] not in latest:
            latest[b["ref"]] = b
    return latest


def paused_tasks():
    return hub.paused() if hub.command() else set()


def cache_file(name, url, size):
    f = CACHE / name
    if f.exists() and time.time() - f.stat().st_mtime < 86400:
        return True
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=15) as r:
            data = r.read(size)
        CACHE.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    except Exception:
        pass
    return f.exists()


def buffer_thumb(bp):
    """Picture of a Buffer post whose media this server does not have, kept once."""
    t = ((bp.get("assets") or [{}])[0] or {}).get("thumbnail") or ""
    if re.fullmatch(r"[0-9a-f]{24}", bp["id"]) and t.startswith("https://") and cache_file(f"thumb-{bp['id']}.jpg", t, 5_000_000):
        return f"/thumb/{bp['id']}"
    return None


def status_of(bp, draft, post, buffer_ok=False, with_hub=False):
    """LinkedIn."""
    if bp:
        return {"sent": "published", "error": "failed", "sending": "scheduled", "scheduled": "scheduled", "draft": "paused"}.get(bp.get("status"), "scheduled")
    if post.get("buffer_post"):   # Buffer down = still scheduled; Buffer up but post absent = deleted there
        return "missing" if buffer_ok else "scheduled"
    return local_status(draft, post, with_hub)


def local_status(draft, post, with_hub):
    if post.get("status") in ("sending", "published", "failed"):
        return "scheduled" if post["status"] == "sending" else post["status"]
    if draft:
        return {"approved": "approved", "rejected": "rejected", "published": "scheduled"}.get(draft.get("status"), "review")
    if post.get("status") in ("approved", "rejected", "scheduled"):
        return post["status"]
    return "written" if with_hub else "review"


def status_x(draft, post, with_hub=False):
    """X: typed into X (and Farcaster) by browsie, then the person's own click."""
    send = post.get("send") or {}
    states = [s.get("state") for s in send.values()]
    if not states:
        return local_status(draft, post, with_hub)
    if "sending" in states:
        return "failed"   # X API, outcome unknown: needs a person
    if "to_click" in states:
        return "to_click"
    if "published" in states:
        return "published"
    return "approved" if "retry" in states else "failed" if "abandoned" in states else "written"


def live_send(post, task_status):
    """The store is only rewritten by the scheduled runs (paused = never): every click it still shows as waiting is
    checked in browsie now. Returns (a corrected copy, False if a task could not be read)."""
    out, checked = {**post, "send": {k: dict(v) for k, v in (post.get("send") or {}).items()}}, True
    for s in out["send"].values():
        if s.get("state") != "to_click":
            continue
        try:
            status = task_status(s["task"])
        except Exception:
            checked = False
            continue
        if status == "termine":
            s["state"] = "published"
        elif status in ("echec", "annulee"):
            s["state"] = "abandoned"
    return out, checked


def x_error(post):
    state = (post.get("send") or {}).get("x", {})
    if state.get("state") == "sending":
        return "Outcome of the X API send unknown: check X, then run social-drafts reopen <post> --posted or --deleted"
    if state.get("state") == "abandoned" and post.get("api_tries"):
        return "The X API refused the post"
    return "Browsie task ended without the post"


def click_of(post):
    """Which button waits for the person: (button, browsie task)."""
    send = post.get("send") or {}
    for platform, button in (("x", "Post"), ("farcaster", "Cast")):
        if send.get(platform, {}).get("state") == "to_click":
            return button, send[platform].get("task")
    return None, send.get("x", {}).get("task")


def waiting_drafts(latest, tasks, refs):
    """Hub drafts of these tasks that no week of the store knows (replies under other accounts)."""
    return sum(b.get("status") == "pending" and b.get("task") in tasks and ref not in refs for ref, b in latest.items())


def collect():
    now = dt.datetime.now(dt.timezone.utc)
    errors, url = [], links()
    reg = read_json(common.HOME / "projects.json", {}).get("projects", [])
    accounts_cfg = {}
    for n in common.account_names():
        try:
            accounts_cfg[n] = common.account(n)
        except common.Refused as e:
            errors.append(str(e))
    channel_of = {n: common.channel(c) or f"none:{n}" for n, c in accounts_cfg.items()}
    name_of = {ch: n for n, ch in channel_of.items()}
    project_of = {ch: p["id"] for p in reg for ch in p.get("channels", [])}
    try:
        dr = drafts({common.task(c, k) for c in accounts_cfg.values() for k in ("drafts", "schedule", "replies", "reply-send")})
    except Exception as e:
        dr, _ = {}, errors.append(f"Approval drafts not readable: {e}")
    try:
        pauses = paused_tasks()
    except Exception as e:
        pauses, _ = set(), errors.append(f"Paused tasks not readable: {e}")
    buffer_ok, channels, bps = True, [], {}
    organization = os.environ.get("BUFFER_ORGANIZATION_ID")
    linkedin = {n: c for n, c in accounts_cfg.items() if c.get("platform") != "x"}
    try:
        if linkedin:
            r = buffer.call(CHANNELS_Q, {"o": organization or buffer.env("BUFFER_ORGANIZATION_ID")})
            if r.get("errors"):
                raise RuntimeError(r["errors"][0].get("message"))
            channels = r["data"]["channels"]
    except Exception as e:
        buffer_ok, _ = False, errors.append(f"Buffer not reachable ({e})")
        channels = [{"id": channel_of[n], "name": n, "displayName": c.get("name", n), "service": "linkedin", "type": ""}
                    for n, c in linkedin.items()]
    for ch in channels:
        if re.fullmatch(r"[0-9a-f]{24}", ch["id"]) and ch.get("avatar"):
            cache_file(f"avatar-{ch['id']}.jpg", ch["avatar"], 2_000_000)
        if not buffer_ok:
            continue
        try:
            r = buffer.call(POSTS_Q, {"i": {"organizationId": organization, "filter": {"channelIds": [ch["id"]]}}})
            if r.get("errors"):
                raise RuntimeError(r["errors"][0].get("message"))
            for e in r["data"]["posts"]["edges"]:
                bps[e["node"]["id"]] = dict(e["node"], account=ch["id"])
        except Exception as e:
            buffer_ok, _ = False, errors.append(f"Buffer posts of {ch.get('displayName')} not readable ({e})")
    channels = channels + [{"id": channel_of[n], "name": c.get("handle", n), "displayName": c.get("name", n),
                            "service": "twitter", "type": "",
                            "via": "x-api" if common.publisher(c) == "api" else "browsie"}
                           for n, c in accounts_cfg.items() if c.get("platform") == "x"]
    posts, used, current = [], set(), {}
    for name, c in accounts_cfg.items():
        is_x = c.get("platform") == "x"
        with_hub = hub.enabled(c)
        for wf in reversed(common.weeks(name)):
            week = read_json(wf, {})
            for fmt, post in week.get("posts", {}).items():
                ref = post.get("draft", {}).get("ref") or f"{name}/{week['week']}/{fmt}"
                draft, checked = dr.get(ref), True
                if is_x and post.get("send"):
                    post, checked = live_send(post, agents.task_status)
                    if not checked:
                        errors.append(f"Browsie not readable: the click waiting on {ref} could not be checked")
                click, task = click_of(post)
                current[ref] = post.get("buffer_post")
                bp = bps.get(post.get("buffer_post"))
                if bp:
                    used.add(bp["id"])
                files = post.get("files", [])
                urls = [media_url(name, week["folder"], f) for f in files]
                main = urls[0] if urls else None
                kind = "video" if main and main.endswith(".mp4") else "text" if is_x else fmt
                cover = urls[1] if main and main.endswith(".pdf") and len(urls) > 1 else \
                    main if main and main.endswith((".jpg", ".jpeg", ".png", ".webp")) else None
                status = status_x(draft, post, with_hub) if is_x else status_of(bp, draft, post, buffer_ok, with_hub)
                topic = post.get("topic") or week.get("batch", {}).get("topics", {}).get(fmt, "")
                posts.append({
                    "ref": ref, "account": channel_of[name], "format": kind, "topic": topic,
                    "title": post.get("title", "") if fmt == "carousel" else "", "status": status,
                    "due": utc((bp or {}).get("dueAt") or post.get("scheduled_for") or post.get("due")),
                    "text": (bp or {}).get("text") or (draft or {}).get("text") or post.get("text", ""),
                    "edited": bool(draft and draft.get("text") and draft.get("proposed_text")
                                   and draft["text"].strip() != draft["proposed_text"].strip()),
                    "error": ((bp or {}).get("error") or {}).get("message")
                    or (x_error(post) if is_x and status == "failed" else None),
                    "task": task, "click": click, "unverified": not checked, "cast_only": post.get("only") == "farcaster",
                    "cover": cover, "video": main if main and main.endswith(".mp4") else None, "file": main,
                    "buffer_id": (bp or {}).get("id") or post.get("buffer_post"),
                })
    # Buffer posts the store does not point to: made by hand, or older versions a rewrite replaced
    for bp in bps.values():
        if bp["id"] in used:
            continue
        src = ((bp.get("assets") or [{}])[0] or {}).get("source") or ""
        fmt = "carousel" if src.endswith(".pdf") else "video" if src.endswith(".mp4") else "text"
        m = re.search(r"/([^/]+)/(\d{4}-\d{2}-\d{2})-[0-9a-f]+/[^/]+$", src)
        ref = f"{m[1]}/{m[2]}/{fmt}" if m else None
        here = from_url(src)
        cover = from_url(src[:-4] + "-cover.jpg") if fmt == "carousel" else here if fmt == "text" else None
        status = "replaced" if ref in current and bp.get("status") != "sent" else status_of(bp, None, {})
        posts.append({"ref": None, "account": bp["account"], "format": fmt, "topic": "", "title": "",
                      "status": status, "due": utc(bp.get("dueAt")), "text": bp.get("text", ""), "edited": False,
                      "error": (bp.get("error") or {}).get("message"), "cover": cover or (None if here else buffer_thumb(bp)),
                      "video": here if fmt == "video" else None, "file": here, "buffer_id": bp["id"]})
    for p in posts:
        p["project"] = project_of.get(p["account"], "other")
    posts.sort(key=lambda p: p["due"] or "", reverse=True)
    week_ahead = (now + dt.timedelta(days=7)).isoformat()
    accounts = []
    for ch in channels:
        mine = [p for p in posts if p["account"] == ch["id"]]
        name = name_of.get(ch["id"])
        c = accounts_cfg.get(name, {})
        kinds = [k for k in ("drafts", "schedule", "replies", "reply-send") if k in c.get("tasks", {})]
        mine_tasks = sorted(common.task(c, k) for k in kinds)
        other = waiting_drafts(dr, mine_tasks, {p["ref"] for p in posts})
        sched = [p for p in mine if p["status"] in (("approved", "to_click") if ch.get("via") else ("scheduled",)) and p["due"] and p["due"] >= now.isoformat()]
        pub = [p for p in mine if p["status"] == "published"]
        accounts.append({
            "id": ch["id"], "name": ch.get("displayName") or ch.get("name"), "handle": ch.get("name"), "service": ch.get("service"),
            "type": ch.get("type"), "project": project_of.get(ch["id"], "other"),
            "avatar": f"/avatar/{ch['id']}" if (CACHE / f"avatar-{ch['id']}.jpg").exists() else None,
            "disconnected": bool(ch.get("isDisconnected") or ch.get("isLocked")),
            "automated": bool(name), "account_name": name, "slots": c.get("slots", []),
            "formats": [] if ch.get("via") else c.get("formats", []),
            "tasks": mine_tasks, "paused": bool(mine_tasks) and all(t in pauses for t in mine_tasks),
            "scheduled": (sum(p["status"] in ("approved", "to_click") for p in mine) if ch.get("via") else
                          sum(1 for b in bps.values() if b["account"] == ch["id"] and b.get("status") in ("scheduled", "sending"))),
            "free_slots": None if ch.get("via") else FREE_SLOTS, "via": ch.get("via", "buffer"),
            "to_click": sum(p["status"] == "to_click" for p in mine),
            "next_due": min((p["due"] for p in sched), default=None),
            "last_published": max((p["due"] for p in pub if p["due"]), default=None),
            "published": len(pub), "review": sum(p["status"] == "review" for p in mine) + other, "failed": sum(p["status"] == "failed" for p in mine),
        })
    projects = [{"id": p["id"], "name": p.get("name", p["id"]), "color": p.get("color", "#8e8e93"),
                 "accounts": [a["id"] for a in accounts if a["project"] == p["id"]]} for p in reg]
    if any(a["project"] == "other" for a in accounts):
        projects.append({"id": "other", "name": "No project", "color": "#8e8e93", "accounts": [a["id"] for a in accounts if a["project"] == "other"]})
    alerts = []
    for a in accounts:
        if a["disconnected"]:
            alerts.append({"sev": "bad", "account": a["id"], "text": f"{a['name']} is disconnected in Buffer", "fix": "Reconnect the channel in Buffer"})
        if a["failed"]:
            via_x = a["via"] == "browsie"
            if a["via"] == "x-api":
                alerts.append({"sev": "bad", "account": a["id"], "text": f"{a['name']}: {a['failed']} post(s) failed",
                               "fix": "Check X, then run social-drafts reopen on the post"})
            else:
                alerts.append({"sev": "bad", "account": a["id"], "text": f"{a['name']}: {a['failed']} post(s) failed" + ("" if via_x else " in Buffer"),
                               "fix": "See the task in Browsie" if via_x else "Open Buffer to retry or delete",
                               **({"link": url["agents"], "act": "Open"} if via_x else {})})
        miss = sum(p["status"] == "missing" for p in posts if p["account"] == a["id"])
        if miss:
            alerts.append({"sev": "bad", "account": a["id"], "text": f"{a['name']}: {miss} post(s) sent to Buffer are no longer there", "fix": "Deleted in Buffer? Reschedule it, or run social.py reopen <post> --deleted"})
        if a["review"]:
            alerts.append({"sev": "warn", "account": a["id"], "text": f"{a['name']}: {a['review']} draft(s) waiting for your approval", "fix": "Approve or reject in the review queue", "link": url["review"], "act": "Review"})
        if a["to_click"]:
            words = sorted({p["click"] for p in posts if p["account"] == a["id"] and p["status"] == "to_click" and p.get("click")})
            word = " and ".join(words) or "Post"
            unsure = any(p.get("unverified") for p in posts if p["account"] == a["id"] and p["status"] == "to_click")
            alerts.append({"sev": "warn", "account": a["id"], "text": f"{a['name']}: {a['to_click']} post(s) typed in, " +
                           (f"may be waiting for your click on {word} (could not verify)" if unsure else f"waiting for your click on {word}"),
                           "fix": f"Open the task in Browsie and click {word}", "link": url["agents"], "act": "Open"})
        paused = any(t in pauses for t in a["tasks"])   # paused on purpose: an empty week is not something to fix
        if a["automated"] and a["via"] == "buffer" and not paused and buffer_ok and not (a["next_due"] and a["next_due"] <= week_ahead):
            alerts.append({"sev": "warn", "account": a["id"], "text": f"{a['name']} has nothing scheduled in the next 7 days", "fix": "Check the weekly drafts task and the review queue in the review queue"})
        if a["free_slots"] and a["scheduled"] >= a["free_slots"] - 2:
            alerts.append({"sev": "warn" if a["scheduled"] < a["free_slots"] else "bad", "account": a["id"],
                           "text": f"{a['name']}: {a['scheduled']} of {a['free_slots']} Buffer slots used", "fix": "The free plan refuses an 11th scheduled post"})
    return {"projects": projects, "accounts": accounts, "posts": posts, "alerts": alerts, "errors": errors, "buffer_ok": buffer_ok,
            "collected_at": now.isoformat(), "links": url}


def read_now():
    """One reading, kept in memory and on disk. Call with _lock held."""
    try:
        d = collect()
    except Exception as e:
        _cache["error"] = f"Last read failed ({type(e).__name__}: {e})"
        raise
    _cache.update(d=d, t=time.time(), error=None)
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = LAST.with_suffix(".tmp")
        tmp.write_text(json.dumps({"t": _cache["t"], "d": d}))
        tmp.replace(LAST)
    except OSError as e:
        print("social: cache", e)


def load_last():
    j = read_json(LAST, None)
    if j and j.get("d"):
        _cache.update(d=j["d"], t=j.get("t", 0))


def data(fresh=False):
    """The last reading at once, whatever its age; older than TTL, it is read again in the background (Buffer and the
    journals take 3 to 5 s) and "refreshing" tells the page to ask again. fresh, or nothing read yet: read first."""
    if fresh or not _cache["d"]:
        with _lock:
            if fresh or not _cache["d"]:
                read_now()
    refreshing = False
    if time.time() - _cache["t"] > TTL:
        refreshing = True
        if _lock.acquire(blocking=False):
            def go():
                try:
                    read_now()
                except Exception as e:   # the last good reading stays
                    print("social: collect", e)
                finally:
                    _lock.release()
            threading.Thread(target=go, daemon=True).start()
    d = dict(_cache["d"], refreshing=refreshing)
    if _cache["error"]:
        d["errors"] = d.get("errors", []) + [_cache["error"]]
    return d


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json", cache="no-store", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self'; connect-src 'self'; manifest-src 'self'; worker-src 'self'; frame-ancestors 'self' " + os.environ.get("SOCIAL_HUB_ORIGIN", ""))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if (self.headers.get("Host") or "").split(":")[0].lower() not in allowed_hosts():
            return self.send(421, {"error": "unknown host"})
        path, _, query = self.path.partition("?")
        if path == "/api/status":
            return self.send(200, {"ok": True})
        if path == "/api/social":
            try:
                return self.send(200, data("fresh=1" in query))
            except Exception as e:
                return self.send(500, {"error": f"{type(e).__name__}: {e}"})
        if path.startswith(("/avatar/", "/thumb/")):
            kind, ident = path[1:].split("/", 1)
            f = CACHE / f"{kind}-{ident}.jpg"
            if re.fullmatch(r"[0-9a-f]{24}", ident) and f.is_file():
                return self.send(200, f.read_bytes(), "image/jpeg", "max-age=86400")
            return self.send(404, {"error": "not found"})
        if path.startswith("/media/"):
            f = media_file(urllib.parse.unquote(path[len("/media/"):]))
            if f is None:
                return self.send(404, {"error": "not found"})
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
            if m and (m[1] or m[2]):
                size = f.stat().st_size
                start, end = (int(m[1]), int(m[2] or size - 1)) if m[1] else (max(0, size - int(m[2])), size - 1)
                end = min(end, size - 1)
                if start > end:
                    return self.send(416, {"error": "range not satisfiable"})
                with f.open("rb") as fh:
                    fh.seek(start)
                    chunk = fh.read(end - start + 1)
                return self.send(206, chunk, ctype, "max-age=3600", {"Content-Range": f"bytes {start}-{end}/{size}", "Accept-Ranges": "bytes"})
            return self.send(200, f.read_bytes(), ctype, "max-age=3600", {"Accept-Ranges": "bytes"})
        if path in STATIC:
            f = HERE / STATIC[path]
            if path == "/hub.js":
                body = f.read_text().replace("__HUB__", os.environ.get("SOCIAL_HUB_ORIGIN", ""))
                return self.send(200, body.encode(), "text/javascript; charset=utf-8", "no-cache")
            if f.is_file():
                ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                if f.suffix == ".webmanifest":
                    ctype = "application/manifest+json"
                elif f.suffix == ".woff2":
                    ctype = "font/woff2"
                if ctype.startswith("text/") or f.suffix == ".js":
                    ctype = (ctype if f.suffix != ".js" else "text/javascript") + "; charset=utf-8"
                return self.send(200, f.read_bytes(), ctype, "no-cache" if f.suffix in (".html", ".js", ".css", ".webmanifest") else "max-age=86400")
        self.send(404, {"error": "not found"})


def main():
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8500"))
    print(f"social on http://{host}:{port}", flush=True)
    load_last()
    threading.Thread(target=data, daemon=True).start()   # read again at start: the first page does not wait on it
    ThreadingHTTPServer.request_queue_size = 128   # a burst of requests (icons, thumbnails) overflowed the default backlog of 5: the browser retried each refused connection 1 s later
    ThreadingHTTPServer((host, port), H).serve_forever()


if __name__ == "__main__":
    main()

"""Adapter for browser-agents (https://github.com/emoubarak/browser-agents), used for X and Farcaster.

It opens the composer in a logged-in browser profile, types the approved text, attaches the media, reads everything
back and stops: the task is left waiting for a person's own click. The one exception is a caller that passes
`auto_click` (off by default, see "auto_click" in the README): the approval then stands for that click.
"""
import json, os, re, subprocess, time
from pathlib import Path

import common

NAME_OK = re.compile(r"^\w[\w.-]{0,80}\.(png|jpe?g|webp|mp4)$", re.I)   # what `admin upload` accepts
BUSY = re.compile(r"\b(uploading|processing)\b|\d+\s*%", re.I)
X = {"name": "X", "compose": "https://x.com/compose/post", "field": "Post text", "button": "Post",
     "wait": "If a promotional window covers the page, close it (this is not a code request). Then wait until the post "
             "text box is visible and stop"}


class BeforeClick(RuntimeError):
    """Failed before the post was left for the click: nothing was published, it can be retried."""


def admin(*args, stdin: str | None = None, timeout: int = 300) -> str:
    command = os.environ.get("SOCIAL_AGENTS_CMD")
    if not command:
        raise common.Refused("SOCIAL_AGENTS_CMD is not set (path of the browser-agents bin/admin)")
    r = subprocess.run([command, *args], input=stdin, capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError(f"admin {' '.join(args[:2])}: {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout


def add_task(profile: str, goal: str, quiet: bool = True) -> int:
    out = admin("task", "add", profile, goal, "--egress", "home", *(["--quiet"] if quiet else []))
    return int(re.search(r"\d+", out).group(0))


def last_json(out: str) -> dict:
    for line in reversed(out.strip().splitlines()):
        if line.startswith("{"):
            return json.loads(line)
    raise ValueError("no JSON line")


def task_status(task: int) -> str:
    obj, _ = json.JSONDecoder().raw_decode(admin("task", "show", str(task)).lstrip())
    return obj.get("status", "")


def attached(before: str, after: str) -> bool:
    """The composer gained lines (its media buttons) and none of them says the media is still processing."""
    seen = set(before.splitlines())
    new = [line for line in after.splitlines() if line not in seen]
    return bool(new) and not any(BUSY.search(line) for line in new)


def attach(task: int, media: Path, fixed_wait: bool = False, timeout: int = 90) -> None:
    if not NAME_OK.match(media.name) or media.is_symlink():
        raise RuntimeError(f"media name not accepted by admin upload: {media.name}")
    before = last_json(admin("page", str(task))).get("dialog") or ""
    admin("task", "result", str(task), f"Visual staged for the post: {media.name}", "--attach", str(media))
    admin("upload", str(task), media.name)
    if fixed_wait:   # a composer with no readable upload signal (Farcaster)
        time.sleep(min(60, 15 + 4 * media.stat().st_size / 1e6))
        return
    end = time.monotonic() + timeout
    while not attached(before, last_json(admin("page", str(task))).get("dialog") or ""):
        if time.monotonic() > end:
            raise RuntimeError(f"media {media.name} not confirmed in the composer after {timeout} s")
        time.sleep(3)


def approval_words(section: dict) -> str | None:
    """The words recorded for the final click when `section` (an account, or its "replies") sets "auto_click".
    Only the JSON boolean counts: "false" as a string must not publish."""
    if section.get("auto_click") is not True:
        return None
    return section.get("auto_click_words") or "approved draft, auto_click is on in account.json"


def click_final(task: int, button: str, text: str, words: str, tries: int = 4, pause: int = 20) -> bool:
    """Clicks the final button and checks that the text left the composer. A button still disabled is tried again.
    False when the text is still there: the click then stays with the person. `words` is the approval browser-agents
    records for a final click."""
    start = text.strip().splitlines()[0][:40]
    for _ in range(tries):
        try:
            admin("click", str(task), button, "--final", words)
        except Exception:
            pass
        time.sleep(pause)
        try:
            left = (last_json(admin("page", str(task))).get("field") or {}).get("text", "")
        except Exception:
            left = ""
        if start not in left:
            return True
    return False


def prepare(profile: str, goal: str, text: str, media: Path | None = None, target: dict | None = None,
            trial: bool = False, auto_click: str | None = None) -> int:
    """Types `text` into the composer and leaves the task waiting for the person's click. Returns the task number.
    `trial` checks the whole path and closes the task without asking for a click. With `auto_click` (the words of the
    approval), the final button is clicked too and the task ends `termine` once the composer is empty."""
    target = target or X
    if media and not media.is_file():
        raise BeforeClick(f"media file missing: {media}")
    task, clicking = None, False
    try:
        task = add_task(profile, goal, quiet=not target.get("notify"))
        page = last_json(admin("jev", str(task), target["compose"], target["wait"], "--keep", "--budget", "60"))
        if page.get("needs"):
            raise RuntimeError(f"{target['name']} asks for {page['needs']} in profile {profile}")
        if target.get("expect"):   # a reply: the window must aim at the right account before anything is typed
            if target["expect"].lower() not in (last_json(admin("page", str(task))).get("dialog") or "").lower():
                raise RuntimeError(f"the composer does not show {target['expect']!r}")
        admin("type", str(task), "-", *(["--field", target["field"]] if target.get("field") else []), stdin=text)
        if media:
            attach(task, media, fixed_wait=bool(target.get("fixed_wait")))
        read = (last_json(admin("page", str(task))).get("field") or {}).get("text", "")
        if " ".join(read.split()) != " ".join(text.split()):
            raise RuntimeError(f"text read back differs: {read[:80]!r}")
        if trial:
            admin("task", "result", str(task), "trial")
            admin("task", "set", str(task), "termine", "--detail", "trial: typed and read back, nothing published")
            return task
        if auto_click:
            clicking = True   # from here on the post may be out: never reported as retryable
            if click_final(task, target["button"], text, auto_click):
                # the result comes first: browser-agents refuses to close a notifying task without one
                if target.get("notify"):
                    admin("task", "result", str(task), f"{target['name']} published: {target.get('proof') or goal}")
                admin("task", "set", str(task), "termine", "--detail", f"{goal}: published by the script after approval")
                return task
        admin("task", "set", str(task), "a_valider", "--click", target["button"], "--detail",
              f"{goal}: typed and read back ({len(text)} characters)"
              + (f", visual {media.name} attached" if media else "") + f": click {target['button']}")
        return task
    except Exception as e:
        if clicking:
            return task   # the caller keeps it as waiting and reads the task later: nothing is typed again
        if task is not None:
            try:
                if trial:
                    admin("task", "result", str(task), "trial")
                admin("task", "set", str(task), "termine" if trial else "echec", "--detail", str(e)[:300])
            except Exception:
                pass
        raise BeforeClick(str(e)) from e

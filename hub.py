"""Optional approval hub: any program with a review page that implements the "drafts hub" contract (README, "Works
with"): verbs over its command line, JSON on stdout.

Configured with hub_command = [...] in config.toml; an account uses it with "approval": "hub". `social-drafts review`
keeps working next to it. Nothing is cached here: an approval withdrawn in the hub must be seen by the very next run,
and an unreadable answer sends nothing.
"""
import json, os, subprocess, sys
from pathlib import Path

import approval, common


def wants(cfg: dict) -> bool:
    return cfg.get("approval") in ("hub", "routines")   # "routines": the value of earlier account files


def command() -> list[str]:
    configured = common.command_setting("hub_command", "SOCIAL_HUB_CMD")
    script = os.environ.get("SOCIAL_ROUTINES")   # earlier setting: the path of a Python script that is such a hub
    if script and ("SOCIAL_ROUTINES" in common.REAL_ENV or not configured) and "SOCIAL_HUB_CMD" not in common.REAL_ENV:
        return [sys.executable, "-I", common.expand(script)]
    return configured


def enabled(cfg: dict) -> bool:
    return wants(cfg) and bool(command())


def held(cfg: dict, by: str | None) -> bool:
    """An approval given in the hub cannot be checked without it: the post stays where it is."""
    return by in approval.HUB and not command()


def call(*args) -> str:
    argv = command()
    if not argv:
        raise common.Refused("no approval hub configured (hub_command)")
    try:
        r = subprocess.run([*argv, *args], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise common.Refused(f"approval hub did not answer: {type(error).__name__}") from None
    if r.returncode:
        raise common.Refused(f"approval hub failed on \"{' '.join(args[:2])}\": {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout


def _read(kind: type, *args):
    try:
        value = json.loads(call(*args))
    except ValueError:
        value = None
    if not isinstance(value, kind):
        raise common.Refused(f"approval hub: unreadable answer to \"{' '.join(args[:2])}\"")
    return value


def _drafts(*args) -> list[dict]:
    return [d for d in _read(list, "drafts", "list", *args, "--json") if isinstance(d, dict)]


def approved(task: str) -> dict:
    """{ref: draft} of the drafts a person approved and that are not marked published yet."""
    found = _drafts("--task", task, "--state", "approved")
    return {d.get("ref", ""): d for d in found if d.get("status") == "approved"}


def waiting(task: str) -> dict:
    """{ref: draft} of the drafts waiting for review or approved."""
    return {d.get("ref", ""): d for d in _drafts("--task", task, "--state", "open")}


def all_drafts() -> list[dict]:
    """Every draft, newest first."""
    return _drafts()


def paused() -> set:
    return set(_read(list, "tasks", "paused", "--json"))


def published(task: str, draft: dict, link: str) -> None:
    call("drafts", "publish", task, str(draft["run"]), str(draft["id"]), "--url", link)


def reject(task: str, draft: dict) -> None:
    call("drafts", "reject", task, str(draft["run"]), str(draft["id"]))


def import_approvals(cfg: dict) -> dict:
    """Copies the hub's approvals into the store. Returns the approved drafts by reference."""
    drafts = approved(common.task(cfg, "drafts"))
    with common.lock(cfg["id"]):
        for path in common.weeks(cfg["id"]):
            week, changed = json.loads(path.read_text()), False
            for fmt, post in week["posts"].items():
                shown = post.get("draft", {})
                if post["status"] not in ("pending", "rejected", "approved"):
                    continue
                by_hub = post.get("approval", {}).get("by") in approval.HUB
                if post["status"] == "approved" and not by_hub:
                    continue   # approved at the terminal
                draft = drafts.get(shown.get("ref", ""))
                # only the very draft that was deposited for this content, not an older run with the same reference
                if draft and not shown.get("closed") and draft.get("run") == shown_run(shown) \
                        and approval.approve_from_hub(cfg, week, fmt, str(draft.get("text", ""))):
                    changed = True
                elif post["status"] == "approved":   # withdrawn or rejected in the hub since
                    post["status"] = "pending"
                    post.pop("approval", None)
                    changed = True
            if changed:
                common.write_json(path, week)
    return drafts


def shown_run(shown: dict) -> str | None:
    return shown.get("run") or shown.get("passage")   # "passage": the key of earlier data


def run_folder() -> str | None:
    """The folder the hub gave this run, where drafts and summary are left."""
    return os.environ.get("DRAFTS_DIR")


def deposit(drafts: list[dict], summary: str) -> None:
    """Writes drafts.json and the summary into the run folder, if there is one. `media_files` are copied next to them."""
    run = run_folder()
    if not run:
        return
    for draft in drafts:
        files = draft.pop("media_files", [])
        if files:
            folder = Path(run, "media")
            folder.mkdir(exist_ok=True)
            draft["media"] = []
            for f in files:
                name = f.name if not (folder / f.name).exists() else f"{len(list(folder.iterdir()))}-{f.name}"
                (folder / name).write_bytes(f.read_bytes())
                draft["media"].append(name)
                if f.suffix == ".pdf" and subprocess.run(["pdftoppm", "-r", "96", "-jpeg", str(f), str(folder / "slide")]).returncode == 0:
                    draft["media"] += sorted(p.name for p in folder.glob("slide-*.jpg"))
    if drafts:
        Path(run, "drafts.json").write_text(json.dumps(drafts, ensure_ascii=False, indent=1))
    result(summary)


def result(text: str) -> None:
    if run_folder():
        Path(run_folder(), "result.md").write_text(text)


def week_drafts(cfg: dict, monday: str) -> list[dict]:
    """The drafts of one week for the hub; remembers what was shown so that a later change voids the approval."""
    path = common.week_file(cfg["id"], monday)
    run = run_folder()
    out = []
    if not run:   # nothing would be shown: keep the drafts already waiting in the hub
        return out
    with common.lock(cfg["id"]):
        week = json.loads(path.read_text())
        for fmt, post in week["posts"].items():
            if post["status"] not in ("pending", "rejected"):
                continue
            ref = f"{cfg['id']}/{monday}/{fmt}"
            post["draft"] = {"ref": ref, "run": Path(run).name, "shown": approval.shown_hash(cfg, week, post)}
            x = cfg.get("platform") == "x"
            api = common.publisher(cfg) == "api"
            if api:
                post["draft"]["publisher"] = "api"
            where = f"X @{cfg['handle']}" if x else "LinkedIn"
            context = [approval.describe(ref)]
            if api:
                context.append("Once approved it is published through the X API at its slot: the approval is the "
                               "publication, nothing else to click. The text approved here is the text that goes out.")
            elif x:
                click = ("and posted by the script: the approval is your final click"
                         if cfg.get("auto_click") is True else "you make the final click yourself")
                context.append(f"Once approved it is typed into the composer at its slot; {click}. "
                               "The text approved here is the text that goes out.")
            else:
                context.append("Once approved it is scheduled in Buffer. Slides and video cannot be edited here: reject, "
                               f"then run social-drafts generate {cfg['id']} --week {monday} --rewrite {fmt} \"reason\".")
            out.append({"title": f"{cfg['name']} {where}, {post['due'][:16].replace('T', ' ')}: {post.get('topic') or fmt}"[:120],
                        "context": "\n\n".join(context), "text": post["text"], "platform": "x" if x else "linkedin",
                        "link": f"https://x.com/{cfg['handle']}" if x else "", "ref": ref, "kind": "post",
                        "media_files": [p for p in approval.media_paths(cfg, week, post)
                                        if not p.name.endswith("-cover.jpg")]})
        common.write_json(path, week)
    return out

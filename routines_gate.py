"""Optional approval hub: a scheduler with a "To review" page (the `routines.py` command of the Routines tool).

An account enables it with "approval": "routines". Drafts are written into the run folder ($ROUTINES_PASSAGE) as
brouillons.json; approvals are read back with `routines.py valides <task>`. The terminal command `social.py review`
keeps working next to it.
"""
import json, os, subprocess, sys
from pathlib import Path

import approval, common


def enabled(cfg: dict) -> bool:
    return cfg.get("approval") == "routines"


def call(*args) -> str:
    path = os.environ.get("SOCIAL_ROUTINES")
    if not path:
        raise common.Refused("SOCIAL_ROUTINES is not set (path of routines.py)")
    return subprocess.run([sys.executable, "-I", path, *args], capture_output=True, text=True, check=True).stdout


def approved(task: str) -> dict:
    """{ref: draft} of the drafts a person approved and that are not marked published yet."""
    return {d.get("ref", ""): d for d in json.loads(call("valides", task) or "[]")}


def waiting(task: str) -> dict:
    return {d.get("ref", ""): d for d in json.loads(call("attente", task) or "[]")}


def published(task: str, draft: dict, link: str) -> None:
    call("publie", task, draft["passage"], str(draft["id"]), "--lien", link)


def reject(task: str, draft: dict) -> None:
    call("rejeter", task, draft["passage"], str(draft["id"]))


def import_approvals(cfg: dict) -> dict:
    """Copies the hub's approvals into the store. Returns the approved drafts by reference."""
    drafts = approved(common.task(cfg, "drafts"))
    with common.lock(cfg["id"]):
        for path in common.weeks(cfg["id"]):
            week, changed = json.loads(path.read_text()), False
            for fmt, post in week["posts"].items():
                draft = drafts.get(post.get("draft", {}).get("ref", ""))
                if not draft:
                    continue
                if post["status"] == "scheduled" and draft["passage"] != post.get("approval", {}).get("passage"):
                    post["replaces"] = post.pop("buffer_post", None)   # approved again: replaces the Buffer draft
                elif post["status"] not in ("pending", "rejected", "approved"):
                    continue
                if approval.approve_from_hub(cfg, week, fmt, draft["texte"]):
                    post["approval"]["passage"] = draft["passage"]
                    changed = True
            if changed:
                common.write_json(path, week)
    return drafts


def deposit(drafts: list[dict], summary: str) -> None:
    """Writes drafts and summary into the current run folder, if there is one. `media_files` are copied next to them."""
    passage = os.environ.get("ROUTINES_PASSAGE")
    if not passage:
        return
    for draft in drafts:
        files = draft.pop("media_files", [])
        if files:
            folder = Path(passage, "medias")
            folder.mkdir(exist_ok=True)
            draft["medias"] = []
            for f in files:
                name = f.name if not (folder / f.name).exists() else f"{len(list(folder.iterdir()))}-{f.name}"
                (folder / name).write_bytes(f.read_bytes())
                draft["medias"].append(name)
                if f.suffix == ".pdf" and subprocess.run(["pdftoppm", "-r", "96", "-jpeg", str(f), str(folder / "slide")]).returncode == 0:
                    draft["medias"] += sorted(p.name for p in folder.glob("slide-*.jpg"))
    if drafts:
        Path(passage, "brouillons.json").write_text(json.dumps(drafts, ensure_ascii=False, indent=1))
    result(summary)


def result(text: str) -> None:
    if os.environ.get("ROUTINES_PASSAGE"):
        Path(os.environ["ROUTINES_PASSAGE"], "resultat.md").write_text(text)


def week_drafts(cfg: dict, monday: str) -> list[dict]:
    """The drafts of one week for the hub; remembers what was shown so that a later change voids the approval."""
    path = common.week_file(cfg["id"], monday)
    out = []
    with common.lock(cfg["id"]):
        week = json.loads(path.read_text())
        for fmt, post in week["posts"].items():
            if post["status"] not in ("pending", "rejected"):
                continue
            ref = f"{cfg['id']}/{monday}/{fmt}"
            post["draft"] = {"ref": ref, "media": approval.media_hash(cfg, week, post)}
            x = cfg.get("platform") == "x"
            where = f"X @{cfg['handle']}" if x else "LinkedIn"
            context = [approval.describe(ref)]
            if x:
                context.append("Once approved it is typed into the composer at its slot; you make the final click "
                               "yourself. The text approved here is the text that goes out.")
            else:
                context.append("Once approved it is scheduled in Buffer. Slides and video cannot be edited here: reject, "
                               f"then run social.py generate {cfg['id']} --week {monday} --rewrite {fmt} \"reason\".")
            out.append({"titre": f"{cfg['name']} {where}, {post['due'][:16].replace('T', ' ')}: {post.get('topic') or fmt}"[:120],
                        "contexte": "\n\n".join(context), "texte": post["text"], "plateforme": "x" if x else "linkedin",
                        "lien": f"https://x.com/{cfg['handle']}" if x else "", "ref": ref, "nature": "post",
                        "media_files": [p for p in approval.media_paths(cfg, week, post)
                                        if not p.name.endswith("-cover.jpg")]})
        common.write_json(path, week)
    return out

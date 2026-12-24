"""The one stored key that changed: post["draft"]["passage"] is now post["draft"]["run"].

Both are read, so migrating is optional. --reverse gives the earlier key back, for a return to an earlier version.
"""
import json, shutil, time

import common


def rename(old: str, new: str, apply: bool) -> int:
    backup = common.DATA / "backups" / time.strftime("%Y%m%d-%H%M%S")
    total = 0
    for name in common.account_names():
        with common.lock(name):
            for path in common.weeks(name):
                week = json.loads(path.read_text())
                drafts = [p["draft"] for p in week["posts"].values() if old in p.get("draft", {})]
                if not drafts:
                    continue
                total += len(drafts)
                print(f"{name}/{path.name}: {len(drafts)} post(s), draft.{old} -> draft.{new}")
                if apply:
                    (backup / name).mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, backup / name / path.name)
                    for draft in drafts:
                        draft[new] = draft.pop(old)
                    common.write_json(path, week)
    print(f"{total} key(s) " + (f"renamed, earlier files in {backup}" if apply and total else
                                "to rename (dry run, add --apply)" if total else "to rename"))
    return 0


def add_verb(sub):
    p = sub.add_parser("migrate", help="rename the stored keys of earlier data (dry run without --apply)")
    p.add_argument("--apply", action="store_true")
    p.add_argument("--reverse", action="store_true", help="back to the earlier keys")
    p.set_defaults(func=lambda a: rename(*(("run", "passage") if a.reverse else ("passage", "run")), a.apply))

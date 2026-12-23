#!/usr/bin/env python3
"""Command line: draft a week of LinkedIn posts, review each one, schedule the approved ones in Buffer."""
import argparse, datetime as dt, json, os, shlex, subprocess, sys, tempfile
from pathlib import Path

import approval, buffer, common, generate


def cmd_generate(a):
    monday = dt.date.fromisoformat(a.week) if a.week else common.next_monday(dt.date.today())
    if monday.weekday():
        raise common.Refused(f"{monday} is not a Monday")
    batch = json.loads(Path(a.from_file).read_text()) if a.from_file else None
    week = generate.generate(a.account, monday, batch, a.regenerate, tuple(a.rewrite) if a.rewrite else None)
    for fmt, post in week["posts"].items():
        print(f"{a.account}/{week['week']}/{fmt}  [{post['status']}]  {len(post['text'])} characters")


def cmd_list(a):
    names = [a.account] if a.account else sorted(p.parent.name for p in common.ACCOUNTS.glob("*/account.json"))
    for name in names:
        common.account(name)
        for path in common.weeks(name):
            week = json.loads(path.read_text())
            for fmt, post in week["posts"].items():
                first = post["text"].splitlines()[0][:60]
                print(f"{post['status']:10} {name}/{week['week']}/{fmt}  {first}")


def cmd_show(a):
    print(approval.describe(a.post))


def cmd_review(a):
    if not sys.stdin.isatty():
        raise common.Refused("approval needs a person at a terminal")
    print("Approved." if approval.review(a.post) else "Not approved.")


def cmd_edit(a):
    if a.file:
        text = Path(a.file).read_text()
    else:
        cfg, _, path, fmt = approval.locate(a.post)
        with tempfile.TemporaryDirectory() as d:
            f = Path(d, "post.txt")
            f.write_text(json.loads(path.read_text())["posts"][fmt]["text"])
            subprocess.run([*shlex.split(os.environ.get("EDITOR") or "vi"), str(f)], check=True)
            text = f.read_text()
    approval.edit(a.post, text)
    print("Saved. The post is pending again.")


def cmd_reject(a):
    approval.reject(a.post)
    print("Rejected.")


def cmd_reopen(a):
    approval.reopen(a.post, a.deleted)
    print("Pending again.")


def cmd_schedule(a):
    done, alerts = buffer.schedule(a.account, a.dry_run)
    print("\n".join(done) or "Nothing to schedule.")
    for line in alerts:
        print("ATTENTION:", line, file=sys.stderr)
    return 1 if alerts else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(required=True)

    def command(name, func, help_, *positional):
        p = sub.add_parser(name, help=help_)
        for arg in positional:
            p.add_argument(arg, help="account/week/format" if arg == "post" else None)
        p.set_defaults(func=func)
        return p

    p = command("generate", cmd_generate, "write the drafts of a week", "account")
    p.add_argument("--week", help="Monday of the week, YYYY-MM-DD (default: next Monday)")
    p.add_argument("--from-file", help="use an already written batch (JSON) instead of calling a model")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--regenerate", action="store_true", help="replace the drafts of that week")
    g.add_argument("--rewrite", nargs=2, metavar=("FORMAT", "REASON"), help="replace one post only")
    p = command("list", cmd_list, "posts and their status")
    p.add_argument("account", nargs="?")
    command("show", cmd_show, "one post with its check findings", "post")
    command("review", cmd_review, "read one post and approve it (interactive)", "post")
    p = command("edit", cmd_edit, "change the text, which cancels an approval", "post")
    p.add_argument("--file", help="read the new text from a file instead of $EDITOR")
    command("reject", cmd_reject, "refuse a draft", "post")
    p = command("reopen", cmd_reopen, "take a sent post back to pending", "post")
    p.add_argument("--deleted", action="store_true", help="you removed the post from Buffer yourself")
    p = command("schedule", cmd_schedule, "send approved posts to Buffer", "account")
    p.add_argument("--dry-run", action="store_true", help="show the slots, no network call, nothing written")
    a = ap.parse_args(argv)
    try:
        return a.func(a) or 0
    except common.Refused as e:
        print(f"Refused: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

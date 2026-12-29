#!/usr/bin/env python3
"""Command line: draft a week of posts, review each one, send the approved ones (Buffer for LinkedIn; browsie
for X and Farcaster, where the final click stays yours unless the account sets auto_click)."""
import argparse, datetime as dt, json, os, shlex, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # also under python3 -I

import approval, buffer, common, generate, hub, migrate, replies, service, stats, x, xapi


def cmd_generate(a):
    monday = dt.date.fromisoformat(a.week) if a.week else common.next_monday(dt.date.today())
    if monday.weekday():
        raise common.Refused(f"{monday} is not a Monday")
    batch = json.loads(Path(a.from_file).read_text()) if a.from_file else None
    cfg = common.account(a.account)
    if cfg.get("platform") == "x":
        if a.rewrite:
            raise common.Refused("--rewrite is for LinkedIn accounts: use --regenerate")
        week = x.generate_week(a.account, monday, batch, a.regenerate)
    else:
        week = generate.generate(a.account, monday, batch, a.regenerate, tuple(a.rewrite) if a.rewrite else None)
    for fmt, post in week["posts"].items():
        print(f"{a.account}/{week['week']}/{fmt}  [{post['status']}]  {len(post['text'])} characters")
    if hub.wants(cfg):
        drafts = hub.week_drafts(cfg, week["week"])
        hub.deposit(drafts, f"{len(drafts)} posts drafted for {cfg['name']}, week of {week['week']}. "
                                      "Nothing goes out before approval.")


def cmd_list(a):
    names = [a.account] if a.account else common.account_names()
    for name in names:
        common.account(name)
        for path in common.weeks(name):
            week = json.loads(path.read_text())
            for fmt, post in week["posts"].items():
                first = post["text"].splitlines()[0][:60]
                print(f"{post['status']:10} {name}/{week['week']}/{fmt}  {first}")


def is_reply(ref):
    return ref.split("/")[1:2] == ["reply"]


def cmd_show(a):
    if is_reply(a.post):
        d = replies.load(a.post.split("/")[0])["drafts"].get(a.post)
        print(f"{d['link']}\n{d['context']}\n\n{d['text']}" if d else "no such reply")
        return
    print(approval.describe(a.post))


def cmd_review(a):
    if not sys.stdin.isatty():
        raise common.Refused("approval needs a person at a terminal")
    gate = replies.review if is_reply(a.post) else approval.review
    print("Approved." if gate(a.post) else "Not approved.")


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
    approval.reopen(a.post, a.deleted, a.posted)
    print("Pending again.")


def report(done, alerts, empty):
    print("\n".join(done) or empty)
    hub.result("\n".join(done + alerts) or empty)
    for line in alerts:
        print("ATTENTION:", line, file=sys.stderr)
    return 1 if alerts else 0


def cmd_schedule(a):
    cfg = common.account(a.account)
    if cfg.get("platform") == "x":
        return report(*x.schedule(a.account, a.dry_run), "Nothing to prepare.")
    drafts = hub.import_approvals(cfg) if hub.enabled(cfg) and not a.dry_run else {}
    done, alerts = buffer.schedule(a.account, a.dry_run)
    for path in common.weeks(a.account) if drafts else []:
        for post in json.loads(path.read_text())["posts"].values():
            draft = drafts.get(post.get("draft", {}).get("ref", ""))
            if draft and post["status"] == "scheduled":
                hub.published(common.task(cfg, "drafts"), draft, "https://publish.buffer.com/")
    return report(done, alerts, "Nothing to schedule.")


def cmd_stats(a):
    fresh = stats.snapshot(a.account, dry_run=a.dry_run)
    for row in fresh:
        print(f"{row['ref']}  {row['bucket']}  impressions {row.get('impressions')}  reach {row.get('reach')}  "
              f"engagement {row.get('engagement_rate')}%")
    print(f"{len(fresh)} snapshot(s)" + (" (dry run)" if a.dry_run else ""))
    return 0


def cmd_recap(a):
    print(stats.report(a.account))
    return 0


def cmd_replies(a):
    drafts, summary = replies.draft(a.account, a.trial)
    for d in drafts:
        print("---", d["link"], "\n=>", d["text"])
    print(summary)


def cmd_reply_send(a):
    return report(*replies.send(a.account, a.dry_run), "Nothing to prepare.")


def cmd_x_login(a):
    cfg = common.account(a.account)
    if cfg.get("platform") != "x":
        raise common.Refused(f"{a.account} is not an X account")
    if not sys.stdin.isatty():
        raise common.Refused("connecting an account needs a person at a terminal")
    with common.lock(cfg["id"]):
        xapi.login(cfg["id"])
    print("Connected." + ("" if common.publisher(cfg) == "api" else
                          ' The account still publishes through the browser: set "x_publisher": "api" to use the API.'))


def main(argv=None, prog=None) -> int:
    ap = argparse.ArgumentParser(prog=prog, description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True, metavar="verb")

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
    g = p.add_mutually_exclusive_group()
    g.add_argument("--deleted", action="store_true", help="the post is not in Buffer (or on X): you checked")
    g.add_argument("--posted", action="store_true", help="an X API send of unknown outcome did reach X: you checked")
    p = command("replies", cmd_replies, "draft replies under recent posts of the named accounts", "account")
    p.add_argument("--trial", action="store_true", help="read and draft, keep nothing")
    p = command("reply-send", cmd_reply_send, "type one approved reply under its post (you click Reply, unless replies.auto_click)", "account")
    p.add_argument("--dry-run", action="store_true")
    p = command("schedule", cmd_schedule, "send approved posts (Buffer, or typed into X at their slot)", "account")
    p.add_argument("--dry-run", action="store_true", help="show the slots, no network call, nothing written")
    p = command("stats", cmd_stats, "read Buffer metrics and store the 48h and 7d snapshots", "account")
    p.add_argument("--dry-run", action="store_true", help="show what would be stored, write nothing")
    command("recap", cmd_recap, "print the per-format performance report", "account")
    command("x-login", cmd_x_login, "connect an account that publishes through the official X API (interactive)", "account")
    migrate.add_verb(sub)
    service.add_verbs(sub)
    a = ap.parse_args(argv)
    code = service.run(a)
    if code is not None:
        return code
    try:
        return a.func(a) or 0
    except common.Refused as e:
        print(f"Refused: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

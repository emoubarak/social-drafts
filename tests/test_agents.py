"""X, Farcaster, replies and the approval hub with a fake browser-agents: nothing is opened, nothing is published."""
import datetime as dt, json, re, time, unittest
from pathlib import Path
from unittest import mock

from helpers import ROOT, WEEK, Sandbox, approval, buffer, common
import agents, farcaster, replies, routines_gate, x  # noqa: E402

LATE = dt.datetime(2030, 1, 20, tzinfo=dt.timezone.utc)
BATCH = {"posts": [{"text": "One owner per conversation.", "topic": "owner"}, {"text": "Read the open list.", "topic": "list"}]}


class FakeAdmin:
    def __init__(self):
        self.calls, self.status, self.typed, self.dialog, self.n, self.fail = [], {}, "", "", 0, set()

    def __call__(self, *args, stdin=None, timeout=0):
        self.calls.append(args)
        if args[:2] == ("task", "add"):
            self.n += 1
            return f"task {self.n}\n"
        if args[0] in self.fail:
            raise RuntimeError("boom")
        if args[0] == "jev":
            return "{}\n"
        if args[0] == "type":
            self.typed = stdin
        if args[0] == "page":
            return json.dumps({"field": {"text": self.typed}, "dialog": self.dialog}) + "\n"
        if args[:2] == ("task", "show"):
            return json.dumps({"status": self.status.get(args[2], "a_valider")})
        return ""


class Agents(Sandbox):
    def setUp(self):
        super().setUp()
        self.admin = FakeAdmin()
        p = mock.patch.object(agents, "admin", self.admin)
        p.start()
        self.addCleanup(p.stop)

    def account(self, **changes):
        f = self.tmp / "accounts/lanternfish-x/account.json"
        f.write_text(json.dumps({**json.loads(f.read_text()), **changes}))

    def week(self):
        return json.loads(common.week_file("lanternfish-x", WEEK.isoformat()).read_text())["posts"]

    def draft_x(self, approve=(1,)):
        x.generate_week("lanternfish-x", WEEK, json.loads(json.dumps(BATCH)))
        for i in approve:
            approval.review(f"lanternfish-x/{WEEK}/post{i}", ask=lambda _: "approve", show=lambda _: None)


class XPosts(Agents):
    def test_unapproved_post_is_never_typed(self):
        self.draft_x(approve=())
        self.assertEqual(x.schedule("lanternfish-x", now=LATE), ([], []))
        self.assertEqual(self.admin.calls, [])

    def test_typed_then_waits_for_the_person(self):
        self.draft_x(approve=(1, 2))
        x.schedule("lanternfish-x", now=LATE)
        self.assertEqual(self.week()["post1"]["status"], "typed")
        x.schedule("lanternfish-x", now=LATE)   # the second one waits: never two in a row
        self.assertEqual(self.week()["post2"]["status"], "approved")
        self.admin.status["1"] = "termine"
        x.schedule("lanternfish-x", now=LATE)
        self.assertEqual(self.week()["post1"]["status"], "published")
        self.assertEqual(self.week()["post2"]["status"], "typed")

    def test_dry_run_opens_nothing(self):
        self.draft_x()
        done, _ = x.schedule("lanternfish-x", dry_run=True, now=LATE)
        self.assertIn("dry run", done[0])
        self.assertEqual(self.admin.calls, [])

    def test_farcaster_retried_only_before_the_click(self):
        self.account(farcaster={"handle": "l", "bytes": 1024, "link": "https://example.com"})
        self.draft_x()
        with mock.patch.object(farcaster, "prepare", side_effect=agents.BeforeClick("down")):
            x.schedule("lanternfish-x", now=LATE)
        self.assertEqual(self.week()["post1"]["send"]["farcaster"]["state"], "retry")
        x.schedule("lanternfish-x", now=LATE)
        self.assertEqual(self.week()["post1"]["send"]["farcaster"]["state"], "to_click")
        self.assertEqual(sum(c[0] == "type" for c in self.admin.calls), 2)   # X typed once, Farcaster once

    def test_no_code_path_clicks(self):
        self.draft_x()
        x.schedule("lanternfish-x", now=LATE)
        self.assertNotIn("click", [c[0] for c in self.admin.calls])
        for source in ROOT.glob("*.py"):
            self.assertIsNone(re.search(r"admin\(\s*\"click\"", source.read_text()), source.name)


class Hub(Agents):
    def setUp(self):
        super().setUp()
        self.account(approval="routines")
        self.draft_x(approve=())
        self.drafts = routines_gate.week_drafts(common.account("lanternfish-x"), WEEK.isoformat())

    def valid(self, text):
        d = {**self.drafts[0], "texte": text, "passage": "p1", "id": 1, "statut": "valide"}
        return lambda *a: json.dumps([d]) if a[0] == "valides" else ""

    def test_edited_and_approved_in_the_hub(self):
        with mock.patch.object(routines_gate, "call", self.valid("The corrected text.")):
            x.schedule("lanternfish-x", now=LATE)
        self.assertEqual(self.admin.typed, "The corrected text.")

    def test_media_changed_since_the_draft_voids_the_approval(self):
        path = common.week_file("lanternfish-x", WEEK.isoformat())
        week = json.loads(path.read_text())
        week["posts"]["post1"]["draft"]["media"] = "another"
        common.write_json(path, week)
        with mock.patch.object(routines_gate, "call", self.valid("Text.")):
            x.schedule("lanternfish-x", now=LATE)
        self.assertEqual(self.admin.calls, [])


class Replies(Agents):
    def setUp(self):
        super().setUp()
        self.account(replies={"accounts": [{"handle": "other"}], "read_profile": "r", "drop_after_hours": 6})
        self.pid = str((int(time.time() * 1000) - replies.X_EPOCH) << 22)
        self.ref = f"lanternfish-x/reply/other/{self.pid}"
        common.write_json(replies.state_file("lanternfish-x"), {"seen": {}, "sends": {}, "drafts": {
            self.ref: {"text": "A reply.", "status": "pending", "context": "", "link": ""}}})
        self.admin.dialog = "Replying to @other"

    def test_approved_reply_is_typed_once_and_left_for_the_click(self):
        self.assertEqual(replies.send("lanternfish-x"), ([], []))
        self.assertTrue(replies.review(self.ref, ask=lambda _: "approve", show=lambda _: None))
        done, _ = replies.send("lanternfish-x")
        self.assertIn("click Reply", done[0])
        self.assertEqual(replies.send("lanternfish-x"), ([], []))
        self.assertNotIn("click", [c[0] for c in self.admin.calls])

    def test_wrong_window_types_nothing(self):
        replies.review(self.ref, ask=lambda _: "approve", show=lambda _: None)
        self.admin.dialog = "Replying to @someone"
        _, alerts = replies.send("lanternfish-x")
        self.assertTrue(alerts)
        self.assertNotIn("type", [c[0] for c in self.admin.calls])

    def test_ambiguous_text_is_dropped(self):
        page = {"links": [{"u": "https://x.com/other/status/1", "t": "2m"}],
                "text": "\nA\n@other\n·\n2m\nfirst\nB\n@other\n·\n2m\nsecond\n"}
        self.assertEqual(replies.parse_posts(page, ["other"]), [])


if __name__ == "__main__":
    unittest.main()

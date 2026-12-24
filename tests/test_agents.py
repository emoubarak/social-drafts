"""X, Farcaster, replies and the approval hub with a fake browser-agents: nothing is opened, nothing is published."""
import datetime as dt, json, re, time, unittest
from unittest import mock

from helpers import ROOT, WEEK, Sandbox, approval, common
import agents, farcaster, replies, hub, x  # noqa: E402

LATE = dt.datetime(2030, 1, 20, tzinfo=dt.timezone.utc)
BATCH = {"posts": [{"text": "One owner per conversation.", "topic": "owner"}, {"text": "Read the open list.", "topic": "list"}]}


class FakeAdmin:
    def __init__(self):
        self.calls, self.status, self.typed, self.dialog, self.n, self.fail = [], {}, "", "", 0, set()
        self.click_works = True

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
        if args[0] == "click" and self.click_works:
            self.typed = ""
        if args[:2] == ("task", "set"):
            self.status[args[2]] = args[3]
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

    def with_hub(self):
        p = mock.patch.dict("os.environ", {"SOCIAL_HUB_CMD": "fake-hub"})
        p.start()
        self.addCleanup(p.stop)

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

    def auto_posts(self, **changes):
        self.account(auto_click=True, farcaster={"handle": "l", "bytes": 1024, "link": "https://example.com"}, **changes)
        p = mock.patch.object(agents.time, "sleep", lambda s: None)
        p.start()
        self.addCleanup(p.stop)

    def clicked(self):
        return [c[2] for c in self.admin.calls if c[0] == "click"]

    def test_auto_click_posts_and_casts_once(self):
        self.auto_posts()
        self.draft_x()
        done, alerts = x.schedule("lanternfish-x", now=LATE)
        self.assertEqual(self.clicked(), ["Post", "Cast"])
        self.assertEqual([d.split(" (")[0].split(" ", 1)[1] for d in done], ["published on X", "published on Farcaster"])
        self.assertEqual(alerts, [])
        self.assertEqual(self.week()["post1"]["status"], "published")
        self.assertFalse([c for c in self.admin.calls if c[:2] == ("task", "result") and "published" in c[3]])
        x.schedule("lanternfish-x", now=LATE)
        self.assertEqual(self.clicked(), ["Post", "Cast"])

    def test_auto_click_never_posts_without_approval(self):
        self.auto_posts()
        self.draft_x(approve=())
        x.schedule("lanternfish-x", now=LATE)
        self.assertEqual(self.admin.calls, [])

    def test_auto_click_unconfirmed_is_left_to_the_person(self):
        self.auto_posts()
        self.draft_x()
        self.admin.click_works = False
        done, _ = x.schedule("lanternfish-x", now=LATE)
        self.assertIn("click Post", done[0])
        self.assertIn("click Cast", done[1])
        self.assertEqual(self.week()["post1"]["status"], "typed")

    def test_auto_click_on_a_retried_cast(self):
        self.auto_posts()
        self.draft_x()
        with mock.patch.object(farcaster, "prepare", side_effect=agents.BeforeClick("down")):
            x.schedule("lanternfish-x", now=LATE)
        done, _ = x.schedule("lanternfish-x", now=LATE)
        self.assertEqual(self.clicked(), ["Post", "Cast"])
        self.assertIn("published on Farcaster", done[0])

    def test_draft_of_a_post_says_who_clicks(self):
        for value, words in ((False, "you make the final click yourself"), (True, "approval is your final click")):
            self.account(auto_click=value, approval="routines")
            x.generate_week("lanternfish-x", WEEK, json.loads(json.dumps(BATCH)), regenerate=True)
            with mock.patch.dict("os.environ", {"DRAFTS_DIR": str(self.tmp / "p")}):
                drafts = hub.week_drafts(common.account("lanternfish-x"), WEEK.isoformat())
            self.assertIn(words, drafts[0]["context"])

    def test_posts_and_casts_are_not_clicked_by_default(self):
        self.account(farcaster={"handle": "l", "bytes": 1024, "link": "https://example.com"},
                     replies={"auto_click": True})   # concerns replies only
        self.draft_x()
        x.schedule("lanternfish-x", now=LATE)
        self.assertNotIn("click", [c[0] for c in self.admin.calls])
        for source in ROOT.glob("*.py"):
            if source.name != "agents.py":
                self.assertIsNone(re.search(r"admin\(\s*\"click\"", source.read_text()), source.name)


class Hub(Agents):
    def setUp(self):
        super().setUp()
        self.with_hub()
        self.account(approval="routines")
        self.draft_x(approve=())
        self.drafts = self.deposit("p1")

    def deposit(self, run):
        with mock.patch.dict("os.environ", {"DRAFTS_DIR": str(self.tmp / run)}):
            (self.tmp / run).mkdir(exist_ok=True)
            out = hub.week_drafts(common.account("lanternfish-x"), WEEK.isoformat())
            hub.deposit([dict(d) for d in out], "summary")
        return out

    def valid(self, text):
        d = {**self.drafts[0], "text": text, "run": "p1", "id": 1, "status": "approved"}
        return lambda *a: json.dumps([d]) if "approved" in a else ""

    def test_edited_and_approved_in_the_hub(self):
        with mock.patch.object(hub, "call", self.valid("The corrected text.")):
            x.schedule("lanternfish-x", now=LATE)
        self.assertEqual(self.admin.typed, "The corrected text.")

    def test_media_changed_since_the_draft_voids_the_approval(self):
        path = common.week_file("lanternfish-x", WEEK.isoformat())
        week = json.loads(path.read_text())
        week["posts"]["post1"]["draft"]["shown"] = "another"
        common.write_json(path, week)
        with mock.patch.object(hub, "call", self.valid("Text.")):
            x.schedule("lanternfish-x", now=LATE)
        self.assertEqual(self.admin.calls, [])


    def sync(self, call):
        with mock.patch.object(hub, "call", call):
            hub.import_approvals(common.account("lanternfish-x"))
        return self.week()["post1"]["status"]

    def test_deposit_writes_the_run_folder(self):
        self.assertEqual(len(json.loads((self.tmp / "p1/drafts.json").read_text())), 2)
        self.assertEqual((self.tmp / "p1/result.md").read_text(), "summary")

    def test_approval_of_an_older_run_is_ignored(self):
        old = self.valid("Old text.")
        self.deposit("p2")
        self.assertEqual(self.sync(old), "pending")

    def test_terminal_decision_is_not_undone(self):
        self.assertEqual(self.sync(self.valid("Text.")), "approved")
        approval.reject(f"lanternfish-x/{WEEK}/post1")
        self.assertEqual(self.sync(self.valid("Text.")), "rejected")

    def test_withdrawn_in_the_hub(self):
        self.sync(self.valid("Text."))
        self.assertEqual(self.sync(lambda *a: "[]"), "pending")

    def test_manual_generate_keeps_the_waiting_draft(self):
        with mock.patch.dict("os.environ", {"DRAFTS_DIR": ""}):
            self.assertEqual(hub.week_drafts(common.account("lanternfish-x"), WEEK.isoformat()), [])
        self.assertEqual(self.week()["post1"]["draft"]["run"], "p1")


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

    def auto(self, value=True, **more):
        if more.get("approval"):
            self.with_hub()
        self.account(replies={"accounts": [{"handle": "other"}], "read_profile": "r", "auto_click": value}, **more)
        p = mock.patch.object(agents.time, "sleep", lambda s: None)
        p.start()
        self.addCleanup(p.stop)

    def approve(self):
        replies.review(self.ref, ask=lambda _: "approve", show=lambda _: None)

    def clicks(self):
        return [c for c in self.admin.calls if c[0] == "click"]

    def test_auto_click_publishes_an_approved_reply_once(self):
        self.auto()
        self.assertEqual(replies.send("lanternfish-x"), ([], []))   # not approved yet
        self.assertEqual(self.admin.calls, [])
        self.approve()
        done, alerts = replies.send("lanternfish-x")
        self.assertIn("replied", done[0])
        self.assertEqual(alerts, [])
        self.assertEqual(len(self.clicks()), 1)
        self.assertEqual(self.clicks()[0][2:4], ("Reply", "--final"))
        order = [c[1] if c[1] == "result" else c[3] for c in self.admin.calls if c[0] == "task" and c[1] != "show"
                 and c[1] != "add"]
        self.assertEqual(order, ["result", "termine"])
        self.assertEqual(replies.load("lanternfish-x")["sends"][self.ref]["state"], "published")
        self.assertEqual(replies.send("lanternfish-x"), ([], []))
        self.assertEqual(len(self.clicks()), 1)

    def test_auto_click_marks_the_hub_draft_published(self):
        self.auto(approval="routines")
        calls = []
        draft = {"ref": self.ref, "text": "A reply.", "status": "approved", "run": "p1", "id": 1}

        def fake(*a):
            calls.append(a)
            return json.dumps([draft]) if "open" in a else ""
        with mock.patch.object(hub, "call", fake):
            replies.send("lanternfish-x")
        self.assertEqual([c[1] for c in calls], ["list", "publish"])

    def test_unconfirmed_click_is_left_to_the_person(self):
        self.auto()
        self.approve()
        self.admin.click_works = False
        done, _ = replies.send("lanternfish-x")
        self.assertIn("click Reply", done[0])
        self.assertEqual(len(self.clicks()), 4)
        self.assertIn("a_valider", self.admin.calls[-2])
        self.assertEqual(replies.load("lanternfish-x")["sends"][self.ref]["state"], "to_click")

    def test_failure_after_the_click_never_types_again(self):
        self.auto()
        self.approve()
        real = self.admin.__call__

        def broken(*args, **kw):
            if args[:2] == ("task", "result"):
                raise RuntimeError("boom")
            return real(*args, **kw)
        with mock.patch.object(agents, "admin", broken):
            _, alerts = replies.send("lanternfish-x")
            replies.send("lanternfish-x")
        self.assertEqual(alerts, [])
        self.assertEqual(sum(c[0] == "type" for c in self.admin.calls), 1)

    def test_auto_click_needs_the_boolean(self):
        self.auto("false")
        self.approve()
        replies.send("lanternfish-x")
        self.assertEqual(self.clicks(), [])

    def test_draft_says_who_clicks(self):
        post = {"id": self.pid, "account": "other", "text": "News."}
        for value, words in ((False, "click \"Reply\" yourself"), (True, "approval is your click")):
            self.auto(value)
            answer = json.dumps({"replies": [{"id": self.pid, "text": "Nice detail.", "why": "w"}]})
            with mock.patch.object(replies, "read_search", return_value={}), \
                    mock.patch.object(replies, "parse_posts", return_value=[post]), \
                    mock.patch.object(replies.generate, "llm", return_value=answer):
                drafts, _ = replies.draft("lanternfish-x", trial=True)
            self.assertIn(words, drafts[0]["context"])

    def test_reply_withdrawn_in_the_hub_is_not_sent(self):
        self.with_hub()
        self.account(approval="routines")
        state = replies.load("lanternfish-x")
        state["drafts"][self.ref].update(status="approved", by="routines")
        common.write_json(replies.state_file("lanternfish-x"), state)
        with mock.patch.object(hub, "call", lambda *a: "[]"):
            self.assertEqual(replies.send("lanternfish-x"), ([], []))
        self.assertEqual(self.admin.calls, [])

    def test_farcaster_checks_keep_the_account_rules(self):
        cfg = {"farcaster": {}, "allowed_numbers": ["18"], "visuals": {"v": {"require_all": ["18+"]}}}
        self.assertEqual(len(farcaster.problems(cfg, "Win 500 today", "v")), 2)

    def test_ambiguous_text_is_dropped(self):
        page = {"links": [{"u": "https://x.com/other/status/1", "t": "2m"}],
                "text": "\nA\n@other\n·\n2m\nfirst\nB\n@other\n·\n2m\nsecond\n"}
        self.assertEqual(replies.parse_posts(page, ["other"]), [])


if __name__ == "__main__":
    unittest.main()

"""The hub contract over a real process, the X API against a fake server, the engine, the config and the common verbs."""
import json, os, stat, subprocess, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from helpers import ROOT, WEEK, Sandbox, approval, buffer, common
from test_agents import BATCH, LATE, Agents
import generate, hub, migrate, x, xapi  # noqa: E402

FAKE_HUB = """import json, sys
from pathlib import Path
state = Path(sys.argv[0]).with_suffix(".state")
data = json.loads(state.read_text())
data.setdefault("calls", []).append(sys.argv[1:])
state.write_text(json.dumps(data))
if data.get("broken"):
    sys.exit("down")
if sys.argv[1] == "tasks":
    print(json.dumps(data.get("paused", [])))
elif sys.argv[2] == "list":
    print(data.get("raw") or json.dumps(data.get("drafts", [])))
"""


class Hub(Sandbox):
    def setUp(self):
        super().setUp()
        script = self.tmp / "hub.py"
        script.write_text(FAKE_HUB)
        self.state = script.with_suffix(".state")
        self.state.write_text("{}")
        p = mock.patch.dict(os.environ, {"SOCIAL_HUB_CMD": f"{sys.executable} -I {script}"})
        p.start()
        self.addCleanup(p.stop)
        path = self.tmp / "accounts/lanternfish/account.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "approval": "hub"}))
        self.draft()
        with mock.patch.dict(os.environ, {"DRAFTS_DIR": str(self.tmp)}):
            hub.week_drafts(common.account("lanternfish"), WEEK.isoformat())

    def answer(self, **values):
        self.state.write_text(json.dumps(values))

    def approved(self, status="approved", run=None):
        return {"ref": self.ref(), "status": status, "text": "From the hub.", "run": run or self.tmp.name, "id": "1"}

    def cfg(self):
        return common.account("lanternfish")

    def test_contract_approval_then_publish(self):
        self.answer(drafts=[self.approved()])
        drafts = hub.import_approvals(self.cfg())
        self.assertEqual(self.post()["text"], "From the hub.")
        hub.published("t", drafts[self.ref()], "https://example.com")
        self.assertEqual(json.loads(self.state.read_text())["calls"][-1],
                         ["drafts", "publish", "t", self.tmp.name, "1", "--url", "https://example.com"])

    def test_only_the_approved_status_approves(self):
        for status, expected in (("whatever", "pending"), ("pending", "pending"), ("approved", "approved")):
            self.answer(drafts=[self.approved(status)])
            hub.import_approvals(self.cfg())
            self.assertEqual(self.post()["status"], expected)

    def test_broken_hub_sends_nothing(self):
        for state in ({"broken": True}, {"raw": "not json"}, {"raw": "{}"}):
            self.answer(**state)
            with self.assertRaises(common.Refused):
                hub.import_approvals(self.cfg())

    def test_hub_approval_is_held_without_the_hub(self):
        self.answer(drafts=[self.approved()])
        hub.import_approvals(self.cfg())
        with mock.patch.dict(os.environ, {"SOCIAL_HUB_CMD": ""}):
            done, alerts = buffer.schedule("lanternfish", dry_run=True)
        self.assertEqual(done, [])
        self.assertIn("not configured", alerts[0])
        self.assertEqual(self.post()["status"], "approved")

    def test_terminal_review_and_scheduling_work_without_a_hub(self):
        with mock.patch.dict(os.environ, {"SOCIAL_HUB_CMD": ""}):
            self.approve()
            done, alerts = buffer.schedule("lanternfish", dry_run=True)
        self.assertEqual((len(done), alerts), (1, []))

    def test_earlier_run_key_is_read_and_migrated_both_ways(self):
        path = common.week_file("lanternfish", WEEK.isoformat())
        with mock.patch.object(common, "account_names", return_value=["lanternfish"]):
            migrate.rename("run", "passage", True)
            self.assertIn("passage", self.post()["draft"])
            self.answer(drafts=[self.approved()])
            hub.import_approvals(self.cfg())
            self.assertEqual(self.post()["status"], "approved")
            before = path.read_text()
            migrate.rename("passage", "run", False)
            self.assertEqual(path.read_text(), before)
            seen = approval.fingerprint(self.cfg(), json.loads(before), "text")
            migrate.rename("passage", "run", True)
            self.assertEqual(self.post()["draft"]["run"], self.tmp.name)
            self.assertEqual(approval.fingerprint(self.cfg(), json.loads(path.read_text()), "text"), seen)
            self.assertTrue(approval.is_approved(self.cfg(), json.loads(path.read_text()), "text"))


class FakeX(BaseHTTPRequestHandler):
    status, body, seen = 201, {"data": {"id": "99"}}, []

    def log_message(self, *a):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        FakeX.seen.append((self.path, dict(self.headers), raw))
        answer = {"access_token": "new", "refresh_token": "r2", "expires_in": 7200} if "token" in self.path else FakeX.body
        self.send_response(200 if "token" in self.path else FakeX.status)
        self.end_headers()
        self.wfile.write(json.dumps(answer).encode())


class XApi(Agents):
    def setUp(self):
        super().setUp()
        FakeX.status, FakeX.body, FakeX.seen = 201, {"data": {"id": "99"}}, []
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeX)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        for p in (mock.patch.object(xapi, "API", base + "/2/tweets"), mock.patch.object(xapi, "TOKEN", base + "/token"),
                  mock.patch.object(common, "HOME", self.tmp), mock.patch.dict(os.environ, {"X_CLIENT_ID": "app"})):
            p.start()
            self.addCleanup(p.stop)
        self.account(x_publisher="api")
        xapi.save_tokens("lanternfish-x", {"access_token": "tok", "refresh_token": "r1"})

    def run_twice(self):
        first = x.schedule("lanternfish-x", now=LATE)
        x.schedule("lanternfish-x", now=LATE)
        return first

    def posts_sent(self):
        return [s for s in FakeX.seen if s[0] == "/2/tweets"]

    def test_only_approved_text_is_sent_once(self):
        self.draft_x(approve=())
        self.run_twice()
        self.assertEqual(FakeX.seen, [])
        self.draft_x()
        done, alerts = x.schedule("lanternfish-x", now=LATE)
        self.assertEqual(alerts, [])
        self.assertIn("through the API", done[0])
        x.schedule("lanternfish-x", now=LATE)
        (_, headers, raw), = self.posts_sent()
        self.assertEqual(json.loads(raw), {"text": "One owner per conversation."})
        self.assertEqual(headers["Authorization"], "Bearer tok")
        self.assertTrue(headers["Idempotency-Key"])
        self.assertEqual(self.week()["post1"]["status"], "published")
        self.assertEqual(self.admin.calls, [])   # no browser at all
        self.assertEqual(stat.S_IMODE(xapi.token_file("lanternfish-x").stat().st_mode), 0o600)

    def test_unknown_outcome_is_never_retried(self):
        for status, body in ((500, {}), (403, {"detail": "duplicate content"}), (201, {})):
            FakeX.status, FakeX.body, FakeX.seen = status, body, []
            self.draft_x()
            _, alerts = self.run_twice()
            self.assertEqual(len(self.posts_sent()), 1, status)
            self.assertEqual(self.week()["post1"]["status"], "sending")
            self.assertIn("Never retried", alerts[0])
            ref = f"lanternfish-x/{WEEK}/post1"
            with self.assertRaises(common.Refused):
                approval.reopen(ref)
            approval.reopen(ref, deleted=True)
            self.assertNotIn("send", self.week()["post1"])
            x.generate_week("lanternfish-x", WEEK, json.loads(json.dumps(BATCH)), regenerate=True)

    def test_posted_by_the_person(self):
        FakeX.status = 500
        self.draft_x()
        x.schedule("lanternfish-x", now=LATE)
        approval.reopen(f"lanternfish-x/{WEEK}/post1", posted=True)
        x.schedule("lanternfish-x", now=LATE)
        self.assertEqual(self.week()["post1"]["status"], "published")
        self.assertEqual(len(self.posts_sent()), 1)

    def test_refusal_is_retried_a_few_times_then_dropped(self):
        FakeX.status = 429
        self.draft_x()
        for _ in range(8):
            x.schedule("lanternfish-x", now=LATE)
        self.assertEqual(len(self.posts_sent()), x.RETRIES + 1)
        self.assertEqual(self.week()["post1"]["status"], "failed")
        ref = f"lanternfish-x/{WEEK}/post1"
        approval.reopen(ref)
        FakeX.status, FakeX.seen = 201, []
        x.schedule("lanternfish-x", now=LATE)
        self.assertEqual(FakeX.seen, [])   # needs a new approval
        self.assertTrue(approval.review(ref, ask=lambda _: "approve", show=lambda _: None))
        self.run_twice()
        self.assertEqual(len(self.posts_sent()), 1)

    def test_unknown_outcome_holds_the_next_post(self):
        FakeX.status = 500
        self.draft_x(approve=(1, 2))
        self.run_twice()
        self.assertEqual(len(self.posts_sent()), 1)
        done, _ = x.schedule("lanternfish-x", now=LATE, dry_run=True)
        self.assertIn("waits", done[0])

    def test_expired_token_is_refreshed_and_stored(self):
        xapi.save_tokens("lanternfish-x", {"access_token": "old", "refresh_token": "r1", "expires_in": 0})
        self.draft_x()
        x.schedule("lanternfish-x", now=LATE)
        self.assertEqual(self.posts_sent()[0][1]["Authorization"], "Bearer new")
        self.assertEqual(json.loads(xapi.token_file("lanternfish-x").read_text())["refresh_token"], "r2")

    def test_browser_approval_does_not_authorise_the_api(self):
        self.account(x_publisher="browser")
        self.draft_x()
        self.account(x_publisher="api")
        _, alerts = x.schedule("lanternfish-x", now=LATE)
        self.assertIn("approved before", alerts[0])
        self.assertEqual(FakeX.seen, [])
        self.assertEqual(self.week()["post1"]["status"], "pending")

    def test_a_visual_is_never_dropped_silently(self):
        self.draft_x()
        path = common.week_file("lanternfish-x", WEEK.isoformat())
        week = json.loads(path.read_text())
        media = common.DATA / "lanternfish-x/media" / week["folder"]
        media.mkdir(parents=True, exist_ok=True)
        (media / "v.png").write_bytes(b"png")
        week["posts"]["post1"].update(files=["v.png"], status="pending")
        common.write_json(path, week)
        self.assertTrue(approval.review(f"lanternfish-x/{WEEK}/post1", ask=lambda _: "approve", show=lambda _: None))
        _, alerts = x.schedule("lanternfish-x", now=LATE)
        self.assertIn("text only", alerts[0])
        self.assertEqual(FakeX.seen, [])

    def test_login_exchanges_the_code(self):
        shown = []

        def paste(_):
            state = shown[0].split("state=")[1].split("&")[0]
            return f"{xapi.redirect_uri()}?state={state}&code=abc"
        xapi.login("lanternfish-x", ask=paste, show=shown.append)
        self.assertIn(b"code_verifier=", FakeX.seen[0][2])
        self.assertEqual(json.loads(xapi.token_file("lanternfish-x").read_text())["access_token"], "new")
        with self.assertRaises(common.Refused):
            xapi.login("lanternfish-x", ask=lambda _: "http://x/?state=wrong&code=1", show=lambda _: None)


class Engine(Sandbox):
    def test_no_default(self):
        with mock.patch.dict(os.environ, {"SOCIAL_LLM_CMD": ""}), mock.patch.object(common, "TOML", {}):
            with self.assertRaisesRegex(common.Refused, "no engine configured"):
                generate.llm("hi")

    def test_command_runs_from_an_empty_folder(self):
        table = {"engine": {"type": "command", "command": [sys.executable, "-c", "import os; print(os.listdir('.'))"]}}
        with mock.patch.dict(os.environ, {"SOCIAL_LLM_CMD": ""}), mock.patch.object(common, "TOML", table):
            self.assertEqual(generate.llm("hi"), "[]")

    def test_openai_endpoint(self):
        FakeX.status, FakeX.body, FakeX.seen = 200, {"choices": [{"message": {"content": "ok"}}]}, []
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeX)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        table = {"engine": {"type": "openai", "base_url": f"http://127.0.0.1:{server.server_port}/v1", "model": "m"}}
        with mock.patch.dict(os.environ, {"SOCIAL_LLM_CMD": ""}), mock.patch.object(common, "TOML", table):
            self.assertEqual(generate.llm("hi"), "ok")


class Verbs(unittest.TestCase):
    """The command in a throwaway HOME, with a fake systemctl."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home = Path(d.name)
        fake = self.home / "bin/systemctl"
        fake.parent.mkdir()
        fake.write_text("#!/bin/sh\nexit 0\n")
        fake.chmod(0o755)
        self.env = {"HOME": d.name, "PATH": f"{fake.parent}{os.pathsep}{os.environ['PATH']}"}

    def run_tool(self, *args, script="social-drafts", **env):
        return subprocess.run([sys.executable, "-I", str(ROOT / script), *args], capture_output=True, text=True,
                              env={**self.env, **env}, timeout=60)

    def test_install_keeps_the_owner_config_and_uninstall_removes_the_unit(self):
        self.assertEqual(self.run_tool("install").returncode, 0)
        config = self.home / ".config/social-drafts/config.toml"
        unit = self.home / ".config/systemd/user/social-drafts.service"
        self.assertIn(' serve', unit.read_text())
        config.write_text('[engine]\ntype = "command"\ncommand = ["true"]\n')
        self.run_tool("install")
        self.assertIn("true", config.read_text())
        self.assertEqual(json.loads(self.run_tool("config").stdout)["engine"]["command"], ["true"])
        self.assertEqual(self.run_tool("doctor", "--json").returncode, 0)
        self.assertEqual(json.loads(self.run_tool("status", "--json").stdout)["tool"], "social-drafts")
        self.assertEqual(self.run_tool("uninstall").returncode, 0)
        self.assertFalse(unit.exists())
        self.assertTrue(config.exists())

    def test_instance_folder_new_and_earlier_variables_and_env_file(self):
        inst = self.home / "inst"
        (inst / "accounts").mkdir(parents=True)
        (inst / "instance.env").write_text("SOCIAL_PUBLIC=$SOCIAL_HOME/media\nSOCIAL_LLM_CMD=$SOCIAL_HOME/llm -q\n")
        for variable in ("SOCIAL_DRAFTS_HOME", "SOCIAL_HOME"):
            for script in ("social-drafts", "social.py"):
                got = json.loads(self.run_tool("config", script=script, **{variable: str(inst)}).stdout)
                self.assertEqual(got["public"], str(inst.resolve() / "media"))
                self.assertEqual(got["engine"]["command"], [f"{inst.resolve()}/llm", "-q"])

    def test_bad_config_exits_2(self):
        (self.home / "c.toml").write_text("nonsense = 1\n")
        r = self.run_tool("list", SOCIAL_DRAFTS_CONFIG=str(self.home / "c.toml"))
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()

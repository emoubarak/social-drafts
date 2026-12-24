import sys, unittest
from unittest import mock

from helpers import ROOT, Sandbox, common
sys.path.insert(0, str(ROOT / "dashboard"))
import server  # noqa: E402


class Status(unittest.TestCase):
    def test_cast_alone_follows_farcaster(self):
        for state, expected in (("published", "published"), ("to_click", "to_click"), ("abandoned", "failed"), ("retry", "approved")):
            self.assertEqual(server.status_x(None, {"send": {"farcaster": {"state": state}}}), expected)

    def test_click_checked_live_and_unknown_never_assumed(self):
        post = {"send": {"x": {"state": "to_click", "task": 1}}}
        self.assertEqual(server.live_send(post, lambda _: "termine")[0]["send"]["x"]["state"], "published")
        self.assertEqual(post["send"]["x"]["state"], "to_click")

        def down(_):
            raise RuntimeError
        self.assertFalse(server.live_send(post, down)[1])


class Collect(Sandbox):
    def test_reads_the_store(self):
        self.draft()
        with mock.patch.object(server.buffer, "call", lambda q, v: {"data": {"channels": [], "posts": {"edges": []}}}), \
                mock.patch.object(common, "HOME", self.tmp):
            d = server.collect()
        self.assertEqual(sorted(p["format"] for p in d["posts"]), ["carousel", "text"])
        self.assertTrue(all(p["cover"] for p in d["posts"]))

    def test_scheduled_linkedin_account_needs_no_hub(self):
        self.draft()
        self.approve()
        self.schedule()
        with mock.patch.object(server.buffer, "call", lambda q, v: {"data": {"channels": [
                {"id": "chan", "name": "l", "displayName": "L", "service": "linkedin"}], "posts": {"edges": []}}}), \
                mock.patch.object(common, "HOME", self.tmp):
            server.collect()   # raised a TypeError: the next date was compared with a week file

    def test_any_task_name_of_the_hub_is_read(self):
        found = [{"task": "weekly-posts", "ref": "a"}, {"task": "someone-else", "ref": "b"}]
        with mock.patch.object(server.hub, "command", return_value=["h"]), \
                mock.patch.object(server.hub, "all_drafts", return_value=found):
            self.assertEqual(list(server.drafts({"weekly-posts"})), ["a"])

    def test_media_path_stays_inside(self):
        self.assertIsNone(server.media_file("../../common.py"))
        self.assertIsNone(server.media_file("a/../x"))


if __name__ == "__main__":
    unittest.main()

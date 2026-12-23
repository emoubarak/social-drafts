import unittest

from helpers import Sandbox, approval, common, example


class NothingLeavesWithoutApproval(Sandbox):
    def setUp(self):
        super().setUp()
        self.draft()

    def assert_not_sent(self):
        self.schedule()
        self.assertEqual(self.buffer.created, [])

    def test_pending(self):
        self.assert_not_sent()

    def test_anything_but_the_word_approve(self):
        for answer in ("", "y", "yes", "APPROVE"):
            self.assertFalse(approval.review(self.ref(), ask=lambda _: answer, show=lambda _: None))
        self.assert_not_sent()

    def test_rejected(self):
        self.approve()
        approval.reject(self.ref())
        self.assert_not_sent()

    def test_edit_cancels(self):
        self.approve()
        approval.edit(self.ref(), "Another text.")
        self.assertEqual(self.post()["status"], "pending")
        self.assert_not_sent()

    def test_text_changed_in_the_file(self):
        self.approve()
        path = common.week_file("lanternfish", "2030-01-07")
        path.write_text(path.read_text().replace("Ask your team", "Buy now, team"))
        _, alerts = self.schedule()
        self.assertIn("changed since approval", alerts[0])
        self.assertEqual(self.post()["status"], "pending")
        self.assertEqual(self.buffer.created, [])

    def test_media_changed(self):
        self.approve()
        next((self.tmp / "data").rglob("image.jpg")).write_bytes(b"other picture")
        self.assert_not_sent()

    def test_channel_changed(self):
        self.approve()
        import os
        os.environ["BUFFER_CHANNEL_LANTERNFISH"] = "someone-else"
        self.assert_not_sent()

    def test_change_during_review(self):
        def ask(_):
            approval.edit(self.ref(), "Swapped while you were reading.")
            return "approve"
        with self.assertRaises(common.Refused):
            approval.review(self.ref(), ask=ask, show=lambda _: None)
        self.assert_not_sent()

    def test_approval_of_one_account_does_not_cover_another(self):
        self.draft("jordan-rivera")
        self.approve()
        self.schedule("jordan-rivera")
        self.assertEqual(self.buffer.created, [])

    def test_regenerate_resets(self):
        self.approve()
        self.draft(regenerate=True)
        self.assertEqual(self.post()["status"], "pending")
        self.assert_not_sent()

    def test_existing_week_is_kept(self):
        self.approve()
        self.draft(batch=None)
        self.assertEqual(self.post()["status"], "approved")

    def test_public_folder_only_holds_approved_media(self):
        self.assertFalse((self.tmp / "public").exists())
        self.approve("text")
        self.schedule()
        self.assertEqual(sorted(p.name for p in (self.tmp / "public").rglob("*.*")), ["image.jpg"])

    def test_review_shows_everything_that_is_published(self):
        shown = approval.describe(self.ref("carousel"))
        self.assertIn("document title: Stop losing support emails", shown)
        self.assertIn("Give it an owner", shown)
        self.assertIn("Who owns your oldest email?", approval.describe(self.ref()))

    def test_document_title_is_checked(self):
        batch = example("lanternfish")
        batch["carousel"]["title"] = "A revolutionary inbox"
        self.draft(batch=batch, regenerate=True)
        self.assertIn('forbidden: "revolutionary"', approval.describe(self.ref("carousel")))

    def test_fewer_slots_than_formats(self):
        path = self.tmp / "accounts/lanternfish/account.json"
        path.write_text(path.read_text().replace(', ["thu", "10:00"]', ""))
        with self.assertRaises(common.Refused):
            common.account("lanternfish")

    def test_bad_names(self):
        for ref in ("../x/2030-01-07/text", "lanternfish/nope/text", "lanternfish/2030-01-07/video"):
            with self.assertRaises(common.Refused):
                approval.locate(ref)

    def test_command_line_approval_needs_a_terminal(self):
        import io, sys
        from unittest import mock
        import social
        with mock.patch.object(sys, "stdin", io.StringIO("approve\n")), mock.patch.object(sys, "stderr", io.StringIO()):
            self.assertEqual(social.main(["review", self.ref()]), 2)
        self.assertEqual(self.post()["status"], "pending")


if __name__ == "__main__":
    unittest.main()

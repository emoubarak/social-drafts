import json, shutil, sys, unittest
from unittest import mock

from helpers import ROOT, WEEK, Sandbox, common, example, generate, render
import checks


def account(name):
    return common.account(name)


class Checks(unittest.TestCase):
    def assert_finding(self, text, word, cfg):
        found = checks.problems(text, cfg)
        self.assertTrue(any(word in f for f in found), f"{text!r} -> {found}")

    def test_an_account_without_rules_has_no_check(self):
        self.assertEqual(checks.problems("We shipped it — really quickly! #a #b #c #d", {}), [])

    def test_forbidden_words_and_regexes(self):
        cfg = account("lanternfish")
        self.assert_finding("This is revolutionary.", "forbidden", cfg)
        self.assert_finding("The email was answered.", "passive", cfg)
        self.assert_finding("It is not just an inbox.", "contrast", cfg)
        self.assert_finding("You answer quickly.", "adverb", cfg)
        self.assertEqual(checks.problems("Reply early to the oldest email.", cfg), [])

    def test_length_sentences_repetitions_hashtags(self):
        cfg = account("lanternfish")
        self.assert_finding("word " * 25 + ".", "sentence over 20", cfg)
        self.assert_finding("A. " * 600, "too long", cfg)
        self.assert_finding("Owner. Owners. Owner. Owners.", "repetition", cfg)
        self.assert_finding("Hi. #support #saas #customersupport #support", "4 hashtags", cfg)
        self.assert_finding("Hi. #growth", "not in the allowed list", cfg)
        self.assert_finding("Hi #x.", "1 hashtags (0 at most)", account("jordan-rivera"))

    def test_links_numbers_required_words(self):
        cfg = account("jordan-rivera")
        self.assert_finding("See https://example.org now.", "link", cfg)
        self.assertTrue(any("number 40" in f for f in checks.problems("We saved 40 hours.", cfg, source_text="3 months")))
        self.assert_finding("A client called.", "required", cfg)
        self.assertEqual(checks.problems("An anonymised client called.", cfg), [])

    def test_own_link_is_not_counted(self):
        cfg = account("lanternfish")
        self.assertEqual(checks.problems("Short post.\n\n" + cfg["links"]["text"], {**cfg, "links_allowed": False}), [])

    def test_tics(self):
        for text in ("It's not a tool, it's a habit.", "Unlock your team.", "✅ Done", "No setup, no cost, no stress."):
            self.assertTrue(checks.tics(text), text)
        self.assertEqual(checks.tics("Write the name next to the message."), [])

    def test_same_opening(self):
        self.assertEqual(sorted(checks.same_openings({"a": "With us you x", "b": "With us they y", "c": "Other"})), ["a", "b"])


class Generate(Sandbox):
    def fake_llm(self, *answers):
        script = self.tmp / "llm.py"
        for i, a in enumerate(answers):
            (self.tmp / f"answer{i}.json").write_text(json.dumps(a))
        script.write_text("import pathlib, sys\nd = pathlib.Path(__file__).parent\nn = d / 'calls'\n"
                          "i = int(n.read_text()) if n.exists() else 0\nn.write_text(str(i + 1))\n"
                          "(d / f'prompt{i}').write_text(sys.stdin.read())\n"
                          f"print((d / f'answer{{min(i, {len(answers) - 1})}}.json').read_text())\n")
        return mock.patch.dict("os.environ", {"SOCIAL_LLM_CMD": f"{sys.executable} -I {script}"})

    def test_one_retry_names_the_findings(self):
        bad = example("jordan-rivera")
        bad["text"]["text"] = "Thrilled to announce my news."
        with self.fake_llm(bad, example("jordan-rivera")), mock.patch.object(render, "media", self.media):
            week = generate.generate("jordan-rivera", WEEK)
        self.assertIn("thrilled to announce", (self.tmp / "prompt1").read_text())
        self.assertIn("dashboard", week["posts"]["text"]["text"])
        self.assertEqual(week["posts"]["text"]["status"], "pending")

    def test_rewrite_changes_one_post(self):
        first = self.draft()
        other = example("lanternfish")
        other["text"]["text"] = "Name an owner for each email."
        other["carousel"]["text"] = "The model also touched this one."
        with self.fake_llm(other), mock.patch.object(render, "media", self.media):
            week = generate.generate("lanternfish", WEEK, rewrite=("text", "too vague"))
        self.assertEqual(week["posts"]["carousel"], first["posts"]["carousel"])
        self.assertTrue(week["posts"]["text"]["text"].startswith("Name an owner"))

    def test_missing_source_and_bad_batch(self):
        with self.assertRaises(common.Refused):
            generate.validate({"text": {}}, common.account("jordan-rivera"))
        (self.tmp / "accounts/jordan-rivera/notes.md").unlink()
        with self.assertRaises(common.Refused):
            common.sources(common.account("jordan-rivera"))

    @property
    def media(self):
        from helpers import fake_media
        return fake_media


@unittest.skipIf(render.missing_tools(), f"missing: {', '.join(render.missing_tools())}")
class Render(Sandbox):
    def test_pdf_and_images(self):
        cfg = common.account("lanternfish")
        files = render.media(cfg, example("lanternfish"), self.tmp / "out")
        self.assertTrue((self.tmp / "out/carousel.pdf").read_bytes().startswith(b"%PDF"))
        for name in files["carousel"][1:] + files["text"]:
            self.assertTrue((self.tmp / "out" / name).read_bytes().startswith(b"\xff\xd8"), name)


if __name__ == "__main__":
    unittest.main()

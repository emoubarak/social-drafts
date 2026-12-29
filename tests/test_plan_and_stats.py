import datetime as dt, json, unittest
from unittest import mock

from helpers import NOW, WEEK, Sandbox, approval, common, generate
import stats

SPEC = {
    "roles": ["core", "product", "wildcard"],
    "kinds": {"core": ["carousel", "image", "text"], "product": ["image", "carousel", "text"],
              "wildcard": ["meme", "meme", "text", "image"]},
    "pillars": {"core": ["terrain", "terrain", "prix"], "product": ["produit"],
                "wildcard": ["humour", "terrain", "produit"]},
    "angles": ["constat", "chiffre", "dialogue", "liste"],
    "max_per_week": {"meme": 1, "produit": 1},
    "cooldown_weeks": 2,
}


def batch_for(plan):
    out = {}
    for kind in plan:
        if kind == "carousel":
            out[kind] = {"title": "A guide", "text": "A plain carousel body. Name one action.",
                         "slides": [{"type": "cover", "title": "A guide"}]}
        elif kind == "text":
            out[kind] = {"text": "A plain text post. Name one action.",
                         "visual": {"kicker": "One", "title": "One idea", "text": "A line."}}
        elif kind == "image":
            out[kind] = {"text": "A plain image post. Name one action.", "image": "shot", "alt": "A contact record"}
        elif kind == "meme":
            out[kind] = {"text": "every rep the day after", "visual": {"kicker": "After", "title": "Trade show", "text": "x"}}
        elif kind == "video":
            out[kind] = {"text": "A plain video post.", "clips": ["clip"], "captions": [["one", "two"]], "end": ["end"]}
    out["topics"] = {k: f"topic {k}" for k in plan}
    return out


class Plan(Sandbox):
    def setUp(self):
        super().setUp()
        self.cfg = {"id": "planner", "plan": SPEC}

    def test_draw_is_deterministic_and_respects_the_rules(self):
        first = generate.draw_plan(self.cfg, WEEK)
        self.assertEqual(first, generate.draw_plan(self.cfg, WEEK))
        self.assertEqual(len(first), 3)
        kinds = list(first)
        self.assertEqual(len(set(kinds)), 3)
        self.assertLessEqual(kinds.count("meme"), 1)
        self.assertLessEqual(sum(1 for v in first.values() if v["pillar"] == "produit"), 1)
        self.assertEqual(len({v["angle"] for v in first.values()}), 3)
        self.assertEqual(sorted(v["role"] for v in first.values()), ["core", "product", "wildcard"])

    def test_weeks_vary_and_do_not_get_stuck(self):
        seen = {tuple(generate.draw_plan(self.cfg, WEEK + dt.timedelta(weeks=i))) for i in range(8)}
        self.assertGreater(len(seen), 3)
        orders = {"".join(generate.draw_plan(self.cfg, WEEK + dt.timedelta(weeks=i)).keys()) for i in range(8)}
        self.assertGreater(len(orders), 2)   # roles do not always land on the same day

    def test_cooldown_avoids_the_previous_weeks_kind_when_it_can(self):
        spec = {"roles": ["wild"], "kinds": {"wild": ["meme", "text"]}, "angles": ["constat", "chiffre"],
                "cooldown_weeks": 1}
        cfg = {"id": "cool", "plan": spec}
        common.write_json(common.week_file("cool", "2030-01-07"), {
            "week": "2030-01-07", "plan": {"meme": {"role": "wild", "pillar": "", "angle": "constat"}},
            "batch": {}, "posts": {}})
        self.assertEqual(list(generate.draw_plan(cfg, dt.date(2030, 1, 14))), ["text"])

    def test_plan_account_and_draw_errors(self):
        folder = self.tmp / "accounts/short"
        folder.mkdir(parents=True)
        cfg = {"name": "Planner", "language": "English", "timezone": "UTC",
               "slots": [["wed", "10:00"], ["thu", "10:00"]], "plan": {"roles": ["a", "b"], "kinds": {"a": ["text"]}},
               "sources": []}
        (folder / "account.json").write_text(json.dumps(cfg))
        with self.assertRaises(common.Refused):
            common.account("short")   # role b has no kind
        cfg["plan"]["kinds"]["b"] = ["nope"]
        (folder / "account.json").write_text(json.dumps(cfg))
        with self.assertRaises(common.Refused):
            common.account("short")


class PlanGenerate(Sandbox):
    def setUp(self):
        super().setUp()
        folder = self.tmp / "accounts/planner"
        folder.mkdir()
        (folder / "account.json").write_text(json.dumps({
            "name": "Planner", "kind": "company page", "language": "English", "timezone": "UTC",
            "slots": [["wed", "10:00"], ["thu", "10:00"], ["fri", "10:00"]], "plan": SPEC,
            "sources": ["facts.md"], "instructions": "instructions.md", "site": "planner.test",
            "links": {"text": "https://planner.test/page", "image": "https://planner.test/demo"},
            "images": {"shot": {"file": "shot.png", "shows": "the contact screen"}},
            "kind_rules": {"meme": {"max_chars": 40, "links_allowed": False}},
            "colors": {"background": "#FFFFFF", "accent": "#111111", "text": "#000000"},
        }))
        (folder / "facts.md").write_text("We make a tool for reps.")
        (folder / "instructions.md").write_text("Write plainly.")
        self.cfg = common.account("planner")

    def render_ok(self, cfg, batch, folder):
        folder.mkdir(parents=True, exist_ok=True)
        files = {}
        for kind in batch:
            if kind == "topics":
                continue
            name = f"{kind}.jpg"
            (folder / name).write_bytes(f"{kind}".encode())
            files[kind] = [name]
        return files

    def test_batch_is_stored_with_tags_links_and_plan(self):
        plan = generate.draw_plan(self.cfg, WEEK)
        batch = batch_for(plan)
        with mock.patch.object(generate.render, "media", self.render_ok):
            week = generate.generate("planner", WEEK, batch)
        self.assertEqual(week["plan"], plan)
        self.assertEqual(list(week["posts"]), list(plan))
        for kind, post in week["posts"].items():
            self.assertEqual(post["kind"], kind)
            self.assertEqual(post["role"], plan[kind]["role"])
            self.assertEqual(post["pillar"], plan[kind]["pillar"])
            self.assertEqual(post["angle"], plan[kind]["angle"])
            self.assertEqual(post["status"], "pending")
            if kind == "text":
                self.assertTrue(post["text"].endswith("https://planner.test/page"))
            if kind == "image":
                self.assertTrue(post["text"].endswith("https://planner.test/demo"))
                self.assertEqual(post["title"], "A contact record")
            if kind == "meme":
                self.assertNotIn("https://", post["text"])
        desc = approval.describe(f"planner/{WEEK}/{next(iter(plan))}")
        self.assertIn("checks:", desc)

    def test_image_key_is_checked_and_kind_rules_change_the_lint(self):
        plan = generate.draw_plan(self.cfg, WEEK)
        batch = batch_for(plan)
        if "image" in batch:
            bad = {**batch, "image": {**batch["image"], "image": "unknown"}}
            with self.assertRaises(common.Refused):
                generate.validate(bad, self.cfg, plan)
        long_meme = {"meme": {"text": "x " * 40, "visual": {"title": "t"}}} if "meme" in plan else None
        if long_meme:
            found = generate.findings(self.cfg, {**batch_for(plan), **long_meme, **(
                {"text": {"text": "x", "visual": {}}} if "text" in plan else {})}, "source")
            self.assertTrue(any("too long" in f for f in found["meme"]))

    def test_structural_findings(self):
        cfg = {**self.cfg, "carousel_slides": [7, 10], "min_chars": 400, "max_chars": 1200}
        batch = {"text": {"text": "Short text without any figure.", "visual": {}},
                 "carousel": {"title": "A 5-step guide", "text": "Short body.",
                              "slides": [{"type": "cover", "title": "A 5-step guide"}, {"type": "point", "title": "One"}]},
                 "image": {"text": "Short body with 3 words.", "image": "shot", "alt": "a"}}
        plan = {"text": {"role": "core", "pillar": "terrain", "angle": "chiffre"},
                "carousel": {"role": "product", "pillar": "produit", "angle": "aveu"},
                "image": {"role": "wildcard", "pillar": "produit", "angle": "avant-apres"}}
        found = generate.findings(cfg, batch, "source 3", plan)
        self.assertTrue(any("angle chiffre" in f for f in found["text"]), found["text"])
        self.assertTrue(any("too short" in f for f in found["text"]), found["text"])
        self.assertTrue(any("2 slides" in f for f in found["carousel"]), found["carousel"])
        self.assertTrue(any("promises 5 steps but has 1" in f for f in found["carousel"]), found["carousel"])
        self.assertFalse(any("angle chiffre" in f for f in found["image"]))

    def test_screenshot_file_has_its_own_name(self):
        import render
        cfg = {"id": "x", "folder": self.tmp / "accounts/planner", "images": {"shot": {"file": "shot.png", "shows": "s"}}}
        (self.tmp / "accounts/planner/shot.png").write_bytes(b"png")
        out = self.tmp / "media"
        out.mkdir()
        self.assertEqual(render.image_file(cfg, {"image": "shot"}, out), "screenshot.png")
        self.assertEqual((out / "screenshot.png").read_bytes(), b"png")

    def test_jpeg_bytes_under_a_png_name_are_named_jpeg(self):
        import render
        cfg = {"id": "x", "folder": self.tmp / "accounts/planner", "images": {"shot": {"file": "shot.png", "shows": "s"}}}
        (self.tmp / "accounts/planner/shot.png").write_bytes(b"\xff\xd8\xff\xe0jpeg-bytes")
        out = self.tmp / "media"
        out.mkdir()
        self.assertEqual(render.image_file(cfg, {"image": "shot"}, out), "screenshot.jpg")
        self.assertEqual((out / "screenshot.jpg").read_bytes(), b"\xff\xd8\xff\xe0jpeg-bytes")
        self.assertTrue(render.bg_data(cfg, "shot").startswith("data:image/jpeg;base64,"))

    def test_photo_slide_html_and_image_keys(self):
        import render
        cfg = {**self.cfg, "images": {"shot": {"file": "shot.png", "shows": "the contact screen"}}}
        (self.tmp / "accounts/planner/shot.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        page = render.html(cfg, [{"type": "cover", "image": "shot", "title": "A title"}], "", "")
        self.assertIn("slide photo", page)
        self.assertIn("data:image/png;base64,", page)
        plan = generate.draw_plan(self.cfg, WEEK)
        batch = batch_for(plan)
        if "carousel" in batch:
            batch["carousel"]["slides"][0]["image"] = "shot"
            generate.validate(batch, cfg, plan)
            batch["carousel"]["slides"][0]["image"] = "nope"
            with self.assertRaises(common.Refused):
                generate.validate(batch, cfg, plan)
        if "text" in batch:
            batch = batch_for(plan)
            batch["text"]["image"] = "shot"
            batch["text"].pop("visual", None)
            generate.validate(batch, cfg, plan)

    def test_two_weeks_are_both_planned(self):
        with mock.patch.object(generate.render, "media", self.render_ok):
            first = generate.generate("planner", WEEK, batch_for(generate.draw_plan(self.cfg, WEEK)))
            second_plan = generate.draw_plan(self.cfg, WEEK + dt.timedelta(weeks=1))
            second = generate.generate("planner", WEEK + dt.timedelta(weeks=1), batch_for(second_plan))
        self.assertNotEqual(first["folder"], second["folder"])
        self.assertIn("plan", second)


class Stats(Sandbox):
    def setUp(self):
        super().setUp()
        due = "2030-01-09T10:00:00+00:00"
        common.write_json(common.week_file("lanternfish", "2030-01-07"), {
            "week": "2030-01-07", "folder": "2030-01-07-abc", "batch": {"topics": {}},
            "posts": {
                "image": {"text": "hi", "title": "", "kind": "image", "role": "core", "pillar": "terrain",
                          "angle": "constat", "files": [], "due": due, "status": "scheduled", "buffer_post": "B1"},
                "meme": {"text": "hi", "title": "", "kind": "meme", "role": "wildcard", "pillar": "humour",
                         "angle": "aveu", "files": [], "due": due, "status": "pending"},
            }})
        self.buffer.posts = [{"id": "B1", "status": "sent", "dueAt": "2030-01-09T10:00:00.000Z",
                              "metrics": [{"type": "impressions", "value": 100}, {"type": "reach", "value": 40},
                                          {"type": "engagementRate", "value": 5.5}, {"type": "reactions", "value": 2},
                                          {"type": "comments", "value": 1}, {"type": "shares", "value": 0}]}]

    def test_snapshots_at_48_hours_and_7_days_once(self):
        day3 = dt.datetime(2030, 1, 11, 10, tzinfo=dt.timezone.utc)
        rows = stats.snapshot("lanternfish", now=day3, dry_run=True)
        self.assertEqual([r["bucket"] for r in rows], ["48h"])
        self.assertEqual(stats.rows("lanternfish"), [])
        rows = stats.snapshot("lanternfish", now=day3)
        self.assertEqual((rows[0]["impressions"], rows[0]["engagement_rate"], rows[0]["kind"]), (100, 5.5, "image"))
        self.assertEqual(stats.snapshot("lanternfish", now=day3), [])
        day9 = dt.datetime(2030, 1, 17, 12, tzinfo=dt.timezone.utc)
        self.assertEqual([r["bucket"] for r in stats.snapshot("lanternfish", now=day9)], ["7d"])
        self.assertEqual(len(stats.rows("lanternfish")), 2)
        report = stats.report("lanternfish")
        self.assertIn("By kind", report)
        self.assertIn("image", report)
        self.assertIn("n<4", report)

    def test_without_metrics_nothing_is_stored(self):
        self.buffer.posts = [{"id": "B1", "status": "draft", "metrics": []}]
        self.assertEqual(stats.snapshot("lanternfish", now=NOW), [])


if __name__ == "__main__":
    unittest.main()

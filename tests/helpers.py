"""A temporary copy of the example accounts, with a fake Buffer: no test reaches the network or a model."""
import datetime as dt, json, os, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# Tests never see the settings of the machine that runs them.
for _name in ("SOCIAL_HOME", "SOCIAL_HUB_CMD", "SOCIAL_ROUTINES", "SOCIAL_LLM_CMD", "SOCIAL_AGENTS_CMD",
              "SOCIAL_CHECK_CMD", "SOCIAL_ENV_FILES", "DRAFTS_DIR",
              "SOCIAL_ACCOUNTS", "SOCIAL_DATA", "SOCIAL_PUBLIC", "SOCIAL_CACHE"):
    os.environ.pop(_name, None)
os.environ["SOCIAL_DRAFTS_HOME"] = str(ROOT)
os.environ["SOCIAL_DRAFTS_CONFIG"] = os.devnull + ".none"
import approval, buffer, common, generate, render  # noqa: E402

WEEK = dt.date(2030, 1, 7)
NOW = dt.datetime(2030, 1, 1, 9, tzinfo=dt.timezone.utc)


def example(name: str) -> dict:
    return json.loads((ROOT / "examples" / f"{name}.json").read_text())


def fake_media(cfg, batch, folder):
    folder.mkdir(parents=True, exist_ok=True)
    names = {"carousel": ["carousel.pdf", "carousel-cover.jpg"], "text": ["image.jpg"]}
    files = {f: names[f] if f == "carousel" or batch[f].get("visual") else [] for f in batch if f in names}
    for group in files.values():
        for name in group:
            (folder / name).write_bytes(f"{name} {json.dumps(batch, sort_keys=True)}".encode())
    return files


class FakeBuffer:
    def __init__(self):
        self.posts, self.created, self.deleted, self.answer = [], [], [], "ok"

    def __call__(self, query, variables):
        if "deletePost" in query:
            self.deleted.append(variables["i"]["id"])
            return {"data": {"deletePost": {"__typename": "DeletePostSuccess"}}}
        if "createPost" in query:
            if self.answer == "crash":
                raise TimeoutError("no answer")
            if self.answer == "refuse":
                return {"data": {"createPost": {"__typename": "InvalidInputError", "message": "nope"}}}
            self.created.append(variables["input"])
            return {"data": {"createPost": {"__typename": "PostActionSuccess", "post": {"id": f"B{len(self.created)}"}}}}
        return {"data": {"posts": {"edges": [{"node": p} for p in self.posts]}}}


class Sandbox(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name)
        shutil.copytree(ROOT / "accounts", self.tmp / "accounts")
        self.buffer = FakeBuffer()
        env = {"BUFFER_API_KEY": "test", "BUFFER_ORGANIZATION_ID": "org", "BUFFER_CHANNEL_LANTERNFISH": "chan",
               "SOCIAL_MEDIA_BASE_URL": "https://media.example.com/", "SOCIAL_MEDIA_PUBLISH_CMD": "",
               "BUFFER_CHANNEL_JORDAN_RIVERA": "chan2"}
        for p in (mock.patch.object(common, "ACCOUNTS", self.tmp / "accounts"),
                  mock.patch.object(common, "DATA", self.tmp / "data"),
                  mock.patch.object(common, "PUBLIC", self.tmp / "public"),
                  mock.patch.object(buffer, "call", self.buffer),
                  mock.patch.dict(os.environ, env)):
            p.start()
            self.addCleanup(p.stop)

    def draft(self, name="lanternfish", **kw):
        with mock.patch.object(render, "media", fake_media):
            return generate.generate(name, WEEK, kw.pop("batch", example(name)), **kw)

    def ref(self, fmt="text", name="lanternfish"):
        return f"{name}/{WEEK}/{fmt}"

    def approve(self, fmt="text", name="lanternfish"):
        self.assertTrue(approval.review(self.ref(fmt, name), ask=lambda _: "approve", show=lambda _: None))

    def post(self, fmt="text", name="lanternfish"):
        return json.loads(common.week_file(name, WEEK.isoformat()).read_text())["posts"][fmt]

    def schedule(self, name="lanternfish", **kw):
        return buffer.schedule(name, now=NOW, **kw)


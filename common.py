"""Paths, account configuration and the local post store."""
import contextlib, datetime as dt, fcntl, json, os, re
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent


def load_env(path: Path) -> None:
    """KEY=value lines, $VAR and ~ expanded. A variable already in the environment wins."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        key, eq, value = line.strip().partition("=")
        if eq and not key.startswith("#"):
            value = value.strip()
            if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            os.environ.setdefault(key.strip(), os.path.expandvars(os.path.expanduser(value)))


# An instance is a folder holding instance.env, accounts/, data/: everything personal stays out of the engine.
HOME = Path(os.environ.get("SOCIAL_HOME") or ROOT).expanduser().resolve()
os.environ.setdefault("SOCIAL_HOME", str(HOME))
load_env(HOME / "instance.env")
for _f in filter(None, os.environ.get("SOCIAL_ENV_FILES", "").split(":")):   # secrets kept in their own files
    load_env(Path(_f))
ACCOUNTS = Path(os.environ.get("SOCIAL_ACCOUNTS") or HOME / "accounts")
DATA = Path(os.environ.get("SOCIAL_DATA") or HOME / "data")      # drafts, approvals, scheduling state
PUBLIC = Path(os.environ.get("SOCIAL_PUBLIC") or HOME / "public")  # media of approved posts, to be hosted

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
FORMATS = ("carousel", "video", "text")        # LinkedIn through Buffer
DEFAULT_FORMATS = ("carousel", "text")


class Refused(Exception):
    """A request the tool declines, with the reason shown to the user."""


def account(name: str) -> dict:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
        raise Refused(f"invalid account name: {name!r}")
    folder = ACCOUNTS / name
    if not (folder / "account.json").is_file():
        raise Refused(f"unknown account: {name} (no {folder / 'account.json'})")
    cfg = json.loads((folder / "account.json").read_text())
    cfg.update(id=name, folder=folder)
    if cfg.get("platform") == "x":   # one text post per slot, post1..postN
        cfg["formats"] = [f"post{i}" for i in range(1, len(cfg.get("slots", [])) + 1)]
        return cfg
    unknown = set(cfg.get("formats", DEFAULT_FORMATS)) - set(FORMATS)
    if unknown:
        raise Refused(f"unknown format in {name}: {', '.join(sorted(unknown))}")
    cfg.setdefault("formats", list(DEFAULT_FORMATS))
    if len(cfg.get("slots", [])) < len(cfg["formats"]):
        raise Refused(f"{name}: at least one slot per format is needed")
    return cfg


def account_names() -> list[str]:
    return sorted(p.parent.name for p in ACCOUNTS.glob("*/account.json"))


def task(cfg: dict, kind: str) -> str:
    """Id of a task in the approval hub ("drafts", "replies"...)."""
    return cfg.get("tasks", {}).get(kind) or f"social-{cfg['id']}-{kind}"


def channel(cfg: dict) -> str:
    """Buffer channel id (or x:handle): environment first, so that account files can be shared without it."""
    if cfg.get("platform") == "x":
        return "x:" + cfg.get("handle", "")
    return os.environ.get("BUFFER_CHANNEL_" + cfg["id"].upper().replace("-", "_")) or cfg.get("buffer_channel", "")


def path_of(cfg: dict, value: str) -> Path:
    """A path written in account.json: absolute, ~ or $VAR, or relative to the account folder."""
    p = Path(os.path.expandvars(os.path.expanduser(value)))
    return p if p.is_absolute() else cfg["folder"] / p


def read(cfg: dict, value: str) -> str:
    p = path_of(cfg, value)
    if not p.is_file():
        raise Refused(f"{cfg['id']}: source file not found: {p}")
    return p.read_text()


def sources(cfg: dict) -> str:
    return "\n\n".join(f"=== {path_of(cfg, s).name} ===\n{read(cfg, s)}" for s in cfg.get("sources", []))


def zone(cfg: dict) -> ZoneInfo:
    return ZoneInfo(cfg.get("timezone", "UTC"))


def week_slots(cfg: dict, monday: dt.date) -> list[dt.datetime]:
    out = []
    for day, hour in cfg["slots"]:
        d = monday + dt.timedelta(days=DAYS.index(day))
        h, m = map(int, hour.split(":"))
        out.append(dt.datetime(d.year, d.month, d.day, h, m, tzinfo=zone(cfg)))
    return out


def next_monday(today: dt.date) -> dt.date:
    return today + dt.timedelta(days=(7 - today.weekday()) % 7 or 7)


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1))
    tmp.replace(path)


def week_file(name: str, monday: str) -> Path:
    return DATA / name / f"{monday}.json"


def weeks(name: str) -> list[Path]:
    return sorted((DATA / name).glob("????-??-??.json"))


@contextlib.contextmanager
def lock(name: str):
    """One writer per account: two overlapping scheduler runs must not send the same post twice."""
    (DATA / name).mkdir(parents=True, exist_ok=True)
    with open(DATA / name / ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield

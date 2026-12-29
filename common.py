"""Paths, account configuration and the local post store."""
import contextlib, datetime as dt, fcntl, json, os, re, shlex, sys, tomllib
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


NAME = "social-drafts"
REAL_ENV = frozenset(os.environ)   # set by the caller, as opposed to read from a file below
# config.toml: (table, key) -> the variable the rest of the code reads
SETTINGS = {
    "paths": {"accounts": "SOCIAL_ACCOUNTS", "data": "SOCIAL_DATA", "public": "SOCIAL_PUBLIC", "cache": "SOCIAL_CACHE"},
    "buffer": {"organization_id": "BUFFER_ORGANIZATION_ID", "media_base_url": "SOCIAL_MEDIA_BASE_URL",
               "media_publish_command": "SOCIAL_MEDIA_PUBLISH_CMD", "scheduled_limit": "SOCIAL_BUFFER_SLOTS"},
    "agents": {"command": "SOCIAL_AGENTS_CMD"},
    "checks": {"command": "SOCIAL_CHECK_CMD", "clean": "SOCIAL_CHECK_CLEAN"},
    "dashboard": {"host": "HOST", "port": "PORT", "hosts": "SOCIAL_HOSTS", "hub_origin": "SOCIAL_HUB_ORIGIN",
                  "review_url": "SOCIAL_REVIEW_URL", "agents_url": "SOCIAL_AGENTS_URL"},
}
TABLES = {"engine": {"type", "command", "base_url", "model", "api_key_env"}}


class Refused(Exception):
    """A request the tool declines, with the reason shown to the user."""


def unreadable(message: str):
    print(f"{NAME}: {message}", file=sys.stderr)
    sys.exit(2)


def expand(value: str) -> str:
    return os.path.expandvars(os.path.expanduser(value))


def default_folder() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or "~/.config").expanduser() / NAME


def read_config(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        cfg = tomllib.loads(path.read_text())
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        unreadable(f"cannot read {path}: {error}")
    known = {**{t: set(k) for t, k in SETTINGS.items()}, **TABLES}
    for key, value in cfg.items():
        if key in ("instance", "hub_command"):
            continue
        if key not in known or not isinstance(value, dict) or set(value) - known[key]:
            unreadable(f"unknown setting in {path}: [{key}] {', '.join(sorted(value)) if isinstance(value, dict) else ''}")
    return cfg


# An instance is a folder holding config.toml (or instance.env), secrets.env, accounts/, data/: everything personal
# stays out of the clone. Without one, the example accounts of the clone are used.
_instance = os.environ.get("SOCIAL_DRAFTS_HOME") or os.environ.get("SOCIAL_HOME")
CONFIG = Path(os.environ.get("SOCIAL_DRAFTS_CONFIG")
              or Path(_instance or default_folder()) / "config.toml").expanduser().absolute()
TOML = read_config(CONFIG)
if not _instance and TOML.get("instance"):
    _instance = CONFIG.parent / expand(str(TOML["instance"]))
if not _instance:
    _instance = next((f for f in (CONFIG.parent, default_folder()) if (f / "accounts").is_dir()), ROOT)
HOME = Path(_instance).expanduser().resolve()
os.environ.setdefault("SOCIAL_HOME", str(HOME))   # instance.env and config.toml may refer to it
# Precedence: the real environment, then config.toml, then instance.env, then the secrets files.
for _table, _keys in SETTINGS.items():
    for _key, _variable in _keys.items():
        _value = TOML.get(_table, {}).get(_key)
        if _value is None:
            continue
        if isinstance(_value, list):
            _value = ",".join(_value) if _key == "hosts" else shlex.join(expand(v) for v in _value)
        os.environ.setdefault(_variable, expand(str(_value)))
load_env(HOME / "instance.env")
for _f in filter(None, os.environ.get("SOCIAL_ENV_FILES", "").split(":")):   # secrets kept in their own files
    load_env(Path(_f))
load_env(HOME / "secrets.env")
load_env(default_folder() / "secrets.env")
ACCOUNTS = Path(os.environ.get("SOCIAL_ACCOUNTS") or HOME / "accounts")
DATA = Path(os.environ.get("SOCIAL_DATA") or HOME / "data")      # drafts, approvals, scheduling state
PUBLIC = Path(os.environ.get("SOCIAL_PUBLIC") or HOME / "public")  # media of approved posts, to be hosted


def command_setting(table: str, *variables: str) -> list[str]:
    """A command from the environment or config.toml, in the precedence above; [] when none is configured."""
    configured = TOML.get(table) if table == "hub_command" else TOML.get(table, {}).get("command")
    for variable in variables:
        value = os.environ.get(variable)
        if value and (variable in REAL_ENV or not configured):
            return shlex.split(value)
    if isinstance(configured, str):
        configured = shlex.split(configured)
    return [expand(part) for part in configured or []]


def engine() -> dict:
    """The [engine] table. SOCIAL_LLM_CMD stands for a command engine. There is no default."""
    command = command_setting("engine", "SOCIAL_LLM_CMD")
    table = TOML.get("engine", {})
    if command and (table.get("type", "command") == "command" or "SOCIAL_LLM_CMD" in REAL_ENV):
        return {"type": "command", "command": command}
    return table


DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
FORMATS = ("carousel", "video", "text", "image", "meme")        # LinkedIn through Buffer
DEFAULT_FORMATS = ("carousel", "text")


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
        publisher(cfg)
        return cfg
    if cfg.get("plan") is not None:   # weekly plan: roles draw their kind, pillar and angle each week
        plan = cfg["plan"]
        if not isinstance(plan, dict) or not isinstance(plan.get("roles"), list) or not isinstance(plan.get("kinds"), dict):
            raise Refused(f"{name}: plan needs roles (a list) and kinds (by role)")
        roles = plan["roles"]
        if not roles or len(roles) != len(set(roles)):
            raise Refused(f"{name}: plan roles must be a non-empty list without repetition")
        kinds = []
        for role in roles:
            choices = plan["kinds"].get(role)
            if not isinstance(choices, list) or not choices:
                raise Refused(f"{name}: plan has no kinds for role {role!r}")
            unknown = set(choices) - set(FORMATS)
            if unknown:
                raise Refused(f"{name}: unknown kind in plan role {role!r}: {', '.join(sorted(unknown))}")
            kinds += choices
        if set(plan.get("pillars", {})) - set(roles):
            raise Refused(f"{name}: plan pillars name an unknown role")
        if len(cfg.get("slots", [])) < len(roles):
            raise Refused(f"{name}: at least one slot per role is needed")
        cfg["formats"] = list(dict.fromkeys(kinds))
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


def publisher(cfg: dict) -> str:
    """How an X account publishes: "browser" (browsie, the default) or "api" (official, paid)."""
    if cfg.get("platform") != "x":
        return "buffer"
    value = cfg.get("x_publisher", "browser")
    if value not in ("browser", "api"):
        raise Refused(f"{cfg['id']}: x_publisher must be \"browser\" or \"api\", not {value!r}")
    return value


def task(cfg: dict, kind: str) -> str:
    """Id of a task in the approval hub ("drafts", "replies"...)."""
    return cfg.get("tasks", {}).get(kind) or f"social-{cfg['id']}-{kind}"


def channel(cfg: dict) -> str:
    """Buffer channel id (or x-account): environment first, so that account files can be shared without it."""
    if cfg.get("platform") == "x":
        return "x-" + cfg["id"]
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

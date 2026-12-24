"""The common verbs: install, uninstall, doctor, config, status, serve (unit handling copied from saddlery's template)."""
import hashlib, json, os, shutil, subprocess, sys

import common, hub, xapi

TEMPLATE = """# social-drafts configuration. Every key is optional; see the README.
# instance = "~/my-social"        # folder holding accounts/, data/, secrets.env
# hub_command = ["routines"]      # optional approval hub
# [engine]                        # no default: generate and replies need one
# type = "command"
# command = ["claude", "-p"]
# [buffer]
# organization_id = ""
# media_base_url = ""
# [agents]
# command = "~/browser-agents/bin/admin"
# [dashboard]
# host = "127.0.0.1"
# port = 8500
"""
SECRETS = ("BUFFER_API_KEY", "X_CLIENT_ID", "X_CLIENT_SECRET")
# systemd user units: name -> (arguments, [Timer] lines)
UNITS = {common.NAME: ("serve", ())}
VARIABLES = ("SOCIAL_DRAFTS_HOME", "SOCIAL_DRAFTS_CONFIG", "SOCIAL_HOME")
MARK = f"# written by `{common.NAME} install`, sha256="


def unit_folder():
    return str(common.default_folder().parent / "systemd" / "user")


def units():
    """File name -> text, stamped with its own digest so that an edit by the owner is noticed."""
    command = common.ROOT / common.NAME
    out = {}
    for unit, (arguments, timer) in UNITS.items():
        service = f"[Unit]\nDescription={unit} dashboard\n\n[Service]\nType={'oneshot' if timer else 'simple'}\n"
        for variable in VARIABLES:
            if variable in common.REAL_ENV and os.environ.get(variable):
                service += f'Environment="{variable}={os.path.abspath(os.environ[variable])}"\n'
        service += f'ExecStart="{command}" {arguments}\nRestart=on-failure\nRestartSec=5\n'
        service += "\n[Install]\nWantedBy=default.target\n"
        out[f"{unit}.service"] = service
    return {name: MARK + hashlib.sha256(text.encode()).hexdigest() + "\n" + text for name, text in out.items()}


def untouched(path):
    if os.path.islink(path):
        return False
    with open(path, encoding="utf-8") as f:
        first, rest = f.readline(), f.read()
    return first.startswith(MARK) and first.strip()[len(MARK):] == hashlib.sha256(rest.encode()).hexdigest()


def systemctl(*arguments):
    """`systemctl --user`, or None without a systemctl or a user manager."""
    if not shutil.which("systemctl"):
        return None
    done = subprocess.run(["systemctl", "--user", *arguments], capture_output=True, text=True)
    return None if "Failed to connect to" in done.stderr else done


def install(enable):
    path = common.CONFIG
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "x", encoding="utf-8") as f:
            f.write(TEMPLATE)
        print(f"config written: {path}")
    except FileExistsError:
        print(f"config kept: {path}")
    for name, text in units().items():
        target = os.path.join(unit_folder(), name)
        if os.path.lexists(target) and not untouched(target):
            print(f"unit kept (edited or not written by {common.NAME}): {target}")
            continue
        os.makedirs(unit_folder(), exist_ok=True)
        with open(target, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"unit written: {target}")
    if systemctl("daemon-reload") is None:
        print("No systemd user manager here: nothing was scheduled.")
        return 1 if enable else 0
    if not enable:
        print(f"Not enabled. To start the dashboard: {common.NAME} install --enable")
        return 0
    done = systemctl("enable", "--now", *units())
    if done is None or done.returncode != 0:
        print(f"enable failed: {done.stderr.strip() if done else 'no answer'}", file=sys.stderr)
        return 1
    return 0


def uninstall(purge):
    ours = [n for n in units() if os.path.isfile(os.path.join(unit_folder(), n)) and untouched(os.path.join(unit_folder(), n))]
    if ours:
        systemctl("disable", "--now", *ours)
    for name in ours:
        os.unlink(os.path.join(unit_folder(), name))
        print(f"unit removed: {name}")
    if ours:
        systemctl("daemon-reload")
    if common.CONFIG.exists():
        if purge:   # the config and the secrets of the default folder; accounts and data are never deleted
            common.CONFIG.unlink()
            (common.default_folder() / "secrets.env").unlink(missing_ok=True)
            print(f"config removed: {common.CONFIG}")
        else:
            print(f"config kept: {common.CONFIG} (--purge removes it)")
    return 0


def effective() -> dict:
    env = os.environ.get
    return {"config": str(common.CONFIG), "instance": str(common.HOME), "accounts": str(common.ACCOUNTS),
            "data": str(common.DATA), "public": str(common.PUBLIC), "engine": common.engine(), "hub": hub.command(),
            "agents": env("SOCIAL_AGENTS_CMD", ""), "buffer_organization_id": env("BUFFER_ORGANIZATION_ID", ""),
            "media_base_url": env("SOCIAL_MEDIA_BASE_URL", ""),
            "dashboard": {"host": env("HOST", "127.0.0.1"), "port": int(env("PORT", "8500")),
                          "hosts": env("SOCIAL_HOSTS", ""), "review_url": env("SOCIAL_REVIEW_URL", "")},
            "secrets_set": [n for n in SECRETS if env(n)]}


def checks() -> list[tuple[str, str, str]]:
    """(status, name, detail) with status ok, warning or failure. No call to Buffer, X or a model."""
    version = sys.version_info
    out = [("ok" if version >= (3, 11) else "failure", "python", f"{version.major}.{version.minor}"),
           ("ok", "config", str(common.CONFIG) if common.CONFIG.exists() else "defaults (no file)")]
    accounts = []
    for name in common.account_names():
        try:
            accounts.append(common.account(name))
        except (common.Refused, ValueError) as error:
            out.append(("failure", "account", str(error)))
    out.append(("ok" if accounts else "warning", "accounts", f"{len(accounts)} in {common.ACCOUNTS}"))
    kind = common.engine().get("type")
    out.append(("ok", "engine", kind) if kind else ("warning", "engine", "none: generate and replies will refuse"))
    if any(hub.wants(c) for c in accounts):
        if not hub.command():
            out.append(("warning", "hub", "an account asks for it and none is configured: review at the terminal"))
        else:
            try:
                out.append(("ok", "hub", f"{len(hub.paused())} task(s) paused"))
            except common.Refused as error:
                out.append(("failure", "hub", str(error)))
    x = [c for c in accounts if c.get("platform") == "x"]
    agents = os.environ.get("SOCIAL_AGENTS_CMD")
    if any(common.publisher(c) == "browser" or c.get("farcaster") or c.get("replies") for c in x):
        ready = bool(agents) and os.access(common.expand(agents), os.X_OK)
        out.append(("ok" if ready else "warning", "browser-agents", agents or "SOCIAL_AGENTS_CMD not set"))
    for c in x:
        if common.publisher(c) == "api":
            ready = bool(os.environ.get("X_CLIENT_ID")) and xapi.token_file(c["id"]).is_file()
            out.append(("ok" if ready else "failure", f"x api {c['id']}",
                        "connected" if ready else f"set X_CLIENT_ID and run {common.NAME} x-login {c['id']}"))
    if len(x) < len(accounts) and not (os.environ.get("BUFFER_API_KEY") and os.environ.get("BUFFER_ORGANIZATION_ID")):
        out.append(("warning", "buffer", "BUFFER_API_KEY or BUFFER_ORGANIZATION_ID not set: LinkedIn cannot be sent"))
    return out


def doctor(as_json):
    try:
        results = checks()
    except Exception as error:  # a crashing check is a failure, never a traceback
        results = [("failure", "checks", f"{type(error).__name__}: {error}")]
    if as_json:
        print(json.dumps([{"status": s, "name": n, "detail": d} for s, n, d in results]))
    else:
        for status, name, detail in results:
            print(f"[{status}] {name}: {detail}")
    return 1 if any(s == "failure" for s, _, _ in results) else 0


def status(as_json):
    rows = []
    for unit in units():
        active, enabled = systemctl("is-active", unit), systemctl("is-enabled", unit)
        rows.append({"unit": unit, "enabled": enabled.stdout.strip() if enabled else "unknown",
                     "active": active.stdout.strip() if active else "unknown"})
    data = {"tool": common.NAME, "config": str(common.CONFIG), "units": rows}
    if as_json:
        print(json.dumps(data))
    else:
        print(f"config: {data['config']}")
        for row in rows:
            print(f"{row['unit']}: {row['enabled']}, {row['active']}")
    return 0


def serve():
    sys.path.insert(0, str(common.ROOT / "dashboard"))
    import server
    server.main()
    return 0


def add_verbs(sub):
    p = sub.add_parser("install", help="write the config (never over yours) and the dashboard's systemd user unit")
    p.add_argument("--enable", action="store_true", help="also enable and start the unit")
    p = sub.add_parser("uninstall", help="disable and remove the unit written by install")
    p.add_argument("--purge", action="store_true", help="also delete the config and secrets files")
    p = sub.add_parser("doctor", help="check the installation; exit 1 only on a failure")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("config", help="show the effective configuration (secret names only)")
    p.add_argument("--path", action="store_true", help="print the file's path only")
    p = sub.add_parser("status", help="config file and unit")
    p.add_argument("--json", action="store_true")
    sub.add_parser("serve", help="run the dashboard (127.0.0.1:8500 unless configured)")


def run(a):
    """Exit status of a common verb, or None when the verb is the tool's own."""
    if a.command == "install":
        return install(a.enable)
    if a.command == "uninstall":
        return uninstall(a.purge)
    if a.command == "doctor":
        return doctor(a.json)
    if a.command == "status":
        return status(a.json)
    if a.command == "serve":
        return serve()
    if a.command == "config":
        print(common.CONFIG if a.path else json.dumps(effective(), indent=2))
        return 0
    return None

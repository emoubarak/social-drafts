"""Ask whichever model the owner configured. Copied from saddlery helpers/engine.py, plus a working folder.

`engine` is the [engine] table of the config. There is no default.
"""

import json
import os
import subprocess
import urllib.request


class EngineError(Exception):
    pass


def ask(engine: dict, prompt: str, timeout: float = 600, cwd: str | None = None) -> str:
    kind = engine.get("type")
    if kind == "command":
        return _command(engine, prompt, timeout, cwd)
    if kind == "openai":
        return _openai(engine, prompt, timeout)
    raise EngineError('no engine configured: set [engine] type = "command" or "openai" in config.toml')


def _command(engine: dict, prompt: str, timeout: float, cwd: str | None) -> str:
    argv = list(engine.get("command") or [])
    if not argv:
        raise EngineError("[engine] command is empty")
    inline = "{prompt}" in argv
    argv = [prompt if part == "{prompt}" else part for part in argv]
    try:
        done = subprocess.run(argv, input="" if inline else prompt, capture_output=True, text=True, timeout=timeout,
                              cwd=cwd)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise EngineError(f"{argv[0]} did not run: {type(error).__name__}") from error
    if done.returncode != 0:
        raise EngineError(f"{argv[0]} failed ({done.returncode}): {(done.stderr or done.stdout).strip()[-300:]}")
    return done.stdout.strip()


def _openai(engine: dict, prompt: str, timeout: float) -> str:
    base, model = engine.get("base_url"), engine.get("model")
    if not base or not model:
        raise EngineError("[engine] needs base_url and model")
    headers = {"Content-Type": "application/json"}
    variable = engine.get("api_key_env")
    if variable:
        if not os.environ.get(variable):
            raise EngineError(f"the variable {variable} is not set")
        headers["Authorization"] = f"Bearer {os.environ[variable]}"
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}]}).encode()
    request = urllib.request.Request(base.rstrip("/") + "/chat/completions", data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            return json.load(answer)["choices"][0]["message"]["content"].strip()
    except (OSError, ValueError, KeyError, IndexError, AttributeError) as error:
        raise EngineError(f"{base}: {type(error).__name__}: {str(error)[:200]}") from error

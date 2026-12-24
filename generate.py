"""Writes the drafts of one week with a language model, renders their media and stores them as pending."""
import datetime as dt, json, os, re, secrets, shlex, subprocess, tempfile

import checks, common, render

# Any command that reads the prompt on stdin and prints the answer. The default disables every tool and user setting.
LLM_DEFAULT = 'claude -p --tools "" --setting-sources ""'

SHAPES = {
    "carousel": '"carousel": {"title": "document title", "text": "post body", "slides": ['
                '{"type": "cover", "kicker": "...", "title": "..."}, {"type": "point", "number": "1", "total": "5", '
                '"title": "...", "text": "..."}, {"type": "end", "kicker": "...", "title": "...", "text": "..."}]}',
    "text": '"text": {"text": "post body", "visual": {"kicker": "...", "title": "...", "text": "..."}}',
    "video": '"video": {"text": "post body", "clips": ["clip-name"], "captions": [["line 1", "line 2"]], '
             '"end": ["line 1", "line 2"]}',
}


def llm(prompt: str) -> str:
    cmd = shlex.split(os.environ.get("SOCIAL_LLM_CMD") or LLM_DEFAULT)
    with tempfile.TemporaryDirectory() as neutral:   # no project instructions from the current folder
        try:
            p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=600, cwd=neutral)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise common.Refused(f"model command did not run: {e}") from None
    if p.returncode:
        raise common.Refused(f"{cmd[0]} failed: {(p.stderr or p.stdout)[-300:].strip() or p.returncode}")
    return p.stdout


def parse(answer: str, cfg: dict) -> dict:
    found = re.search(r"\{.*\}", answer, re.S)
    if not found:
        raise common.Refused("no JSON object in the model's answer")
    try:
        batch = json.loads(found.group(0))
    except ValueError as e:
        raise common.Refused(f"the model's answer is not valid JSON: {e}") from None
    return validate(batch, cfg)


def validate(batch: dict, cfg: dict) -> dict:
    for fmt in cfg["formats"]:
        part = batch.get(fmt)
        if not isinstance(part, dict) or not isinstance(part.get("text"), str):
            raise common.Refused(f"the batch has no usable \"{fmt}\" post")
        if fmt == "carousel" and not (part.get("slides") and all(s.get("title") for s in part["slides"])):
            raise common.Refused("the carousel needs slides, each with a title")
        if fmt == "video":
            clips = part.get("clips")
            if not clips or any(c not in cfg.get("clips", {}) for c in clips):
                raise common.Refused(f"the video needs clips among: {', '.join(cfg.get('clips', {})) or '(none declared)'}")
            if len(part.get("captions") or []) != len(clips):
                raise common.Refused("the video needs one caption per clip")
    batch.setdefault("topics", {})
    return batch


def media_text(batch: dict, fmt: str) -> str:
    """The words printed inside the media of a post."""
    part = batch[fmt]
    items = part.get("slides", []) if fmt == "carousel" else [part.get("visual") or {}]
    words = [" ".join(str(s.get(k, "")) for k in ("kicker", "title", "text")).strip() for s in items]
    words += [" ".join(map(str, c)) for c in part.get("captions", [])] + [str(x) for x in part.get("end", [])]
    return "\n".join([str(part.get("title", "")), *words]).strip()


def findings(cfg: dict, batch: dict, source_text: str) -> dict:
    out = {f: checks.problems(batch[f]["text"], cfg, source_text=source_text) for f in cfg["formats"]}
    for f in cfg["formats"]:
        out[f] += checks.problems(media_text(batch, f), cfg, body=False)
    for f, more in checks.same_openings({f: batch[f]["text"] for f in cfg["formats"]}, cfg.get("brand", "")).items():
        out[f] += more
    return out


def past_topics(name: str) -> list[str]:
    out = []
    for f in common.weeks(name):
        out += json.loads(f.read_text())["batch"].get("topics", {}).values()
    return out[-30:]


def pull_sources(cfg: dict) -> None:
    """With "pull_sources", source files living in other git checkouts are updated first (fast-forward only)."""
    if cfg.get("pull_sources"):
        for folder in {common.path_of(cfg, s).parent for s in cfg.get("sources", [])}:
            if folder != cfg["folder"]:
                subprocess.run(["git", "-C", str(folder), "pull", "-q", "--ff-only"], capture_output=True, timeout=60)


def write(cfg: dict, rewrite: tuple[str, dict, str] | None = None) -> dict:
    """rewrite = (format, current batch, reason): only that post is replaced."""
    pull_sources(cfg)
    source_text = common.sources(cfg)
    if cfg.get("clips"):
        source_text += "\n\n=== Available clips ===\n" + "\n".join(f"- {k}: {v['shows']}" for k, v in cfg["clips"].items())
    shape = ", ".join(SHAPES[f] for f in cfg["formats"])
    prompt = (f"Write this week's posts for the LinkedIn {cfg.get('kind', 'page')} \"{cfg['name']}\", in "
              f"{cfg.get('language', 'English')}. Answer with one JSON object and nothing around it:\n"
              f"{{{shape}, \"topics\": {{\"<format>\": \"topic of that post\"}}}}\n\n"
              f"Use only facts from the documents. Do not write any link: it is added afterwards.\n"
              f"{common.read(cfg, cfg['instructions']).strip() if cfg.get('instructions') else ''}\n"
              f"Topics already covered, do not reuse them: {'; '.join(past_topics(cfg['id'])) or '(none)'}.\n\n"
              f"Documents:\n{source_text}")
    if rewrite:
        fmt, current, reason = rewrite
        prompt += (f"\n\nHere is the current batch. Rewrite only \"{fmt}\" ({reason}) and return the whole object:\n"
                   f"{json.dumps(current, ensure_ascii=False)}")
    batch = parse(llm(prompt), cfg)
    bad = {f: v for f, v in findings(cfg, batch, source_text).items() if v and (not rewrite or f == rewrite[0])}
    if bad:   # one retry, with the findings spelled out
        listed = "\n".join(f"- {f}: {'; '.join(v)}" for f, v in bad.items())
        batch = parse(llm(f"{prompt}\n\nYour first version had these problems, fix them:\n{listed}\n"
                          f"First version:\n{json.dumps(batch, ensure_ascii=False)}"), cfg)
    if rewrite:   # the other posts stay exactly as they were, whatever the model returned
        fmt, current, _ = rewrite
        topics = {**current.get("topics", {}), fmt: batch["topics"].get(fmt, "")}
        batch = {**current, fmt: batch[fmt], "topics": topics}
    return batch


def post_record(cfg: dict, batch: dict, fmt: str, due: dt.datetime, files: list[str]) -> dict:
    text = batch[fmt]["text"].strip()
    link = cfg.get("links", {}).get(fmt)
    return {"text": f"{text}\n\n{link}" if link else text, "title": str(batch[fmt].get("title", ""))[:100],
            "files": files, "due": due.isoformat(), "status": "pending"}


def generate(name: str, monday: dt.date, batch: dict | None = None, regenerate: bool = False,
             rewrite: tuple[str, str] | None = None) -> dict:
    """Drafts for one week. An existing week is kept as it is unless regenerate or rewrite is asked."""
    cfg = common.account(name)
    path = common.week_file(name, monday.isoformat())
    with common.lock(name):
        week = json.loads(path.read_text()) if path.exists() else None
        if week and not (regenerate or rewrite):
            return week
        if rewrite:
            if not week:
                raise common.Refused(f"no draft for {name} in the week of {monday}")
            if rewrite[0] not in cfg["formats"]:
                raise common.Refused(f"unknown format: {rewrite[0]}")
        targets = [rewrite[0]] if rewrite else cfg["formats"]
        for fmt in targets:
            old = week["posts"].get(fmt, {}) if week else {}
            if old.get("status") in ("sending", "scheduled"):
                raise common.Refused(f"{name}/{monday}/{fmt} is linked to a Buffer post: use \"reopen\" and \"edit\"")
        if rewrite:
            batch = write(cfg, (rewrite[0], week["batch"], rewrite[1]))
        elif batch is None:
            batch = write(cfg)
        else:
            batch = validate(batch, cfg)
        batch = {k: v for k, v in batch.items() if k in cfg["formats"] or k == "topics"}
        # A new unguessable folder each time: the media end up on a public URL, and an old approval cannot match.
        folder = week["folder"] if rewrite else f"{monday.isoformat()}-{secrets.token_hex(6)}"
        to_render = {f: batch[f] for f in targets}
        files = render.media(cfg, to_render, common.DATA / name / "media" / folder)
        posts = dict(week["posts"]) if rewrite else {}
        for fmt, due in zip(cfg["formats"], common.week_slots(cfg, monday)):
            if fmt in targets:
                replaces = posts.get(fmt, {}).get("replaces")   # its old Buffer draft is deleted once the new one is in
                posts[fmt] = post_record(cfg, batch, fmt, due, files[fmt])
                if replaces:
                    posts[fmt]["replaces"] = replaces
        week = {"week": monday.isoformat(), "folder": folder, "batch": batch, "posts": posts}
        common.write_json(path, week)
        return week

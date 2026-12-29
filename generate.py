"""Writes the drafts of one week with a language model, renders their media and stores them as pending."""
import datetime as dt, json, random, re, secrets, subprocess, tempfile

import checks, common, engine, render

SHAPES = {
    "carousel": '"carousel": {"title": "document title", "text": "post body", "slides": ['
                '{"type": "cover", "kicker": "...", "title": "..."}, {"type": "point", "number": "1", "total": "5", '
                '"title": "...", "text": "..."}, {"type": "end", "kicker": "...", "title": "...", "text": "..."}]}',
    "text": '"text": {"text": "post body", "visual": {"kicker": "...", "title": "...", "text": "..."}}',
    "video": '"video": {"text": "post body", "clips": ["clip-name"], "captions": [["line 1", "line 2"]], '
             '"end": ["line 1", "line 2"]}',
    "image": '"image": {"text": "post body", "image": "image-key-from-the-list", "alt": "one line describing the image"}',
    "meme": '"meme": {"text": "one-line caption", "visual": {"kicker": "...", "title": "...", "text": "..."}}',
}


def llm(prompt: str) -> str:
    """Asks the configured engine, from an empty folder: no project instructions from the current one."""
    with tempfile.TemporaryDirectory() as neutral:
        try:
            return engine.ask(common.engine(), prompt, timeout=600, cwd=neutral)
        except engine.EngineError as error:
            raise common.Refused(f"model: {error}") from None


def parse(answer: str, cfg: dict, plan: dict) -> dict:
    found = re.search(r"\{.*\}", answer, re.S)
    if not found:
        raise common.Refused("no JSON object in the model's answer")
    try:
        batch = json.loads(found.group(0))
    except ValueError as e:
        raise common.Refused(f"the model's answer is not valid JSON: {e}") from None
    return validate(batch, cfg, plan)


def validate(batch: dict, cfg: dict, plan: dict | None = None) -> dict:
    for kind in (plan if plan is not None else cfg["formats"]):
        part = batch.get(kind)
        if not isinstance(part, dict) or not isinstance(part.get("text"), str):
            raise common.Refused(f"the batch has no usable \"{kind}\" post")
        if kind == "carousel":
            if not (part.get("slides") and all(s.get("title") for s in part["slides"])):
                raise common.Refused("the carousel needs slides, each with a title")
            unknown = [s.get("image") for s in part["slides"] if s.get("image") and s["image"] not in cfg.get("images", {})]
            if unknown:
                raise common.Refused(f"slide image not among: {', '.join(cfg.get('images', {})) or '(none declared)'}")
        if kind == "video":
            clips = part.get("clips")
            if not clips or any(c not in cfg.get("clips", {}) for c in clips):
                raise common.Refused(f"the video needs clips among: {', '.join(cfg.get('clips', {})) or '(none declared)'}")
            if len(part.get("captions") or []) != len(clips):
                raise common.Refused("the video needs one caption per clip")
        if kind in ("image", "text", "meme") and part.get("image") and part["image"] not in cfg.get("images", {}):
            raise common.Refused(f"the {kind} post needs an image among: {', '.join(cfg.get('images', {})) or '(none declared)'}")
        if kind == "image" and part.get("image") not in cfg.get("images", {}):
            raise common.Refused(f"the image post needs an image among: {', '.join(cfg.get('images', {})) or '(none declared)'}")
        if kind == "meme":
            visual = part.get("visual")
            if not isinstance(visual, dict) or not visual.get("title"):
                raise common.Refused("the meme needs a visual with a title")
    batch.setdefault("topics", {})
    return batch


def media_text(batch: dict, kind: str) -> str:
    """The words printed inside the media of a post."""
    part = batch[kind]
    if kind == "carousel":
        items = part.get("slides", [])
    elif kind in ("text", "meme"):
        items = [part.get("visual") or {}]
    else:
        items = []
    words = ["\n".join(str(s.get(k, "")) for k in ("kicker", "title", "text") if s.get(k)) for s in items]
    words += [" ".join(map(str, c)) for c in part.get("captions", [])] + [str(x) for x in part.get("end", [])]
    return "\n".join([str(part.get("title", "")), *words]).strip()


def kind_rules(cfg: dict, kind: str) -> dict:
    """Account rules with the kind's overrides (`kind_rules`), merged over the account's own."""
    return {**cfg, **cfg.get("kind_rules", {}).get(kind, {})}


def findings(cfg: dict, batch: dict, source_text: str, plan: dict | None = None) -> dict:
    kinds = [k for k in batch if k != "topics"]
    out = {k: checks.problems(batch[k]["text"], kind_rules(cfg, k), source_text=source_text) for k in kinds}
    for k in kinds:
        out[k] += checks.problems(media_text(batch, k), kind_rules(cfg, k), body=False)
        if plan and plan.get(k, {}).get("angle") == "chiffre" and not re.search(r"\d", batch[k]["text"]):
            out[k].append("angle chiffre: the post text has no number")
        if k == "carousel":
            slides = batch[k].get("slides", [])
            wanted = cfg.get("carousel_slides")
            if wanted and not (wanted[0] <= len(slides) <= wanted[1]):
                out[k].append(f"carousel has {len(slides)} slides ({wanted[0]} to {wanted[1]} expected)")
            points = [s for s in slides if s.get("type") == "point"]
            titles = " ".join(str(s.get("title", "")) for s in slides if s.get("type") in ("cover", None))
            promised = [int(n) for n in re.findall(r"\d+", titles)]
            if points and promised and promised[0] != len(points):
                out[k].append(f"carousel cover promises {promised[0]} steps but has {len(points)} point slides")
    for k, more in checks.same_openings({k: batch[k]["text"] for k in kinds}, cfg.get("brand", "")).items():
        out[k] += more
    return out


def past_topics(name: str) -> list[str]:
    out = []
    for f in common.weeks(name):
        out += json.loads(f.read_text())["batch"].get("topics", {}).values()
    return out[-30:]


def legacy_plan(cfg: dict) -> dict:
    """One fixed post per format, the accounts without a plan."""
    return {fmt: {"role": fmt, "pillar": "", "angle": ""} for fmt in cfg["formats"]}


def _past_plans(cfg: dict, monday: dt.date, weeks: int) -> list[dict]:
    out = []
    if weeks <= 0:
        return out
    for path in common.weeks(cfg["id"]):
        try:
            day = dt.date.fromisoformat(path.stem)
        except ValueError:
            continue
        if day >= monday or (monday - day).days > 7 * weeks:
            continue
        try:
            plan = json.loads(path.read_text()).get("plan")
        except (OSError, ValueError):
            continue
        if isinstance(plan, dict):
            out.append(plan)
    return out


def draw_plan(cfg: dict, monday: dt.date) -> dict:
    """The week's posts from `plan`: each role draws a kind, a pillar and an angle, seeded by the Monday date.

    Hard rules: two posts never share a kind or an angle in the week, and `max_per_week` caps any label.
    Soft rule: a role avoids the kinds, pillars and angles of the last `cooldown_weeks` weeks when it can.
    Lists may repeat an entry to give it more weight. The draw is deterministic for a given Monday and history.
    """
    spec = cfg["plan"]
    rng = random.Random(f"{monday.isoformat()}:{cfg['id']}")
    cooldown = int(spec.get("cooldown_weeks", 0))
    recent_kinds, recent_pillars, recent_angles = {}, {}, set()
    for past in _past_plans(cfg, monday, cooldown):
        for kind, info in past.items():
            role = info.get("role", "") if isinstance(info, dict) else ""
            recent_kinds.setdefault(role, set()).add(kind)
            if isinstance(info, dict) and info.get("pillar"):
                recent_pillars.setdefault(role, set()).add(info["pillar"])
            if isinstance(info, dict) and info.get("angle"):
                recent_angles.add(info["angle"])
    limits = spec.get("max_per_week", {})
    counts, used_kinds, used_angles = {}, set(), set()

    def choose(dimension: str, choices: list, role: str) -> str:
        choices = [str(c) for c in (choices or []) if c]
        if not choices:
            return ""
        if dimension == "kind":
            pool = [c for c in choices if c not in used_kinds]
            cooling = recent_kinds.get(role, set())
        elif dimension == "pillar":
            pool = list(choices)
            cooling = recent_pillars.get(role, set())
        else:
            pool = [c for c in choices if c not in used_angles]
            cooling = recent_angles
        pool = [c for c in pool if not (c in limits and counts.get(c, 0) >= limits[c])]
        fresh = [c for c in pool if c not in cooling]
        pool = fresh or pool
        if not pool:
            raise common.Refused(f"{cfg['id']}: no {dimension} left for role {role!r} (check plan limits)")
        pick = rng.choice(pool)
        counts[pick] = counts.get(pick, 0) + 1
        if dimension == "kind":
            used_kinds.add(pick)
        elif dimension == "angle":
            used_angles.add(pick)
        return pick

    out = {}
    for role in spec["roles"]:
        kind = choose("kind", spec["kinds"][role], role)
        if kind in out:
            raise common.Refused(f"{cfg['id']}: role {role!r} drew the kind {kind!r} twice")
        pillars = spec.get("kind_pillars", {}).get(kind) or spec.get("pillars", {}).get(role)
        angles = spec.get("kind_angles", {}).get(kind) or spec.get("angles")
        pillar = choose("pillar", pillars, role)
        angle = choose("angle", angles, role)
        out[kind] = {"role": role, "pillar": pillar, "angle": angle}
    order = list(out)
    rng.shuffle(order)   # which role lands on which slot (day) changes from week to week
    return {kind: out[kind] for kind in order}


def week_plan(cfg: dict, monday: dt.date, week: dict | None = None) -> dict:
    if week and isinstance(week.get("plan"), dict):
        return week["plan"]
    if cfg.get("plan"):
        return draw_plan(cfg, monday)
    return legacy_plan(cfg)


def pull_sources(cfg: dict) -> None:
    """With "pull_sources", source files living in other git checkouts are updated first (fast-forward only)."""
    if cfg.get("pull_sources"):
        for folder in {common.path_of(cfg, s).parent for s in cfg.get("sources", [])}:
            if folder != cfg["folder"]:
                subprocess.run(["git", "-C", str(folder), "pull", "-q", "--ff-only"], capture_output=True, timeout=60)


def write(cfg: dict, monday: dt.date, plan: dict, rewrite: tuple[str, dict, str] | None = None) -> dict:
    """rewrite = (format, current batch, reason): only that post is replaced."""
    pull_sources(cfg)
    source_text = common.sources(cfg)
    if cfg.get("clips"):
        source_text += "\n\n=== Available clips ===\n" + "\n".join(f"- {k}: {v['shows']}" for k, v in cfg["clips"].items())
    if cfg.get("images"):
        source_text += "\n\n=== Available images ===\n" + "\n".join(f"- {k}: {v['shows']}" for k, v in cfg["images"].items())
    shape = ", ".join(SHAPES[kind] for kind in plan)
    labels = "\n".join(f"- {kind}: role {info.get('role', '')}, pillar {info.get('pillar') or '-'}, "
                       f"angle {info.get('angle') or '-'}" for kind, info in plan.items())
    prompt = (f"Write this week's posts for the LinkedIn {cfg.get('kind', 'page')} \"{cfg['name']}\", in "
              f"{cfg.get('language', 'English')}. Answer with one JSON object and nothing around it:\n"
              f"{{{shape}, \"topics\": {{\"<kind>\": \"topic of that post\"}}}}\n\n"
              f"Each key is the kind of one post. The plan of the week (role, pillar, angle) for each:\n{labels}\n"
              f"The instructions below define the roles, pillars, angles and kinds.\n"
              f"Use only facts from the documents. Do not write any link: it is added afterwards.\n"
              f"{common.read(cfg, cfg['instructions']).strip() if cfg.get('instructions') else ''}\n"
              f"Topics already covered, do not reuse them: {'; '.join(past_topics(cfg['id'])) or '(none)'}.\n\n"
              f"Documents:\n{source_text}")
    if rewrite:
        kind, current, reason = rewrite
        prompt += (f"\n\nHere is the current batch. Rewrite only \"{kind}\" ({reason}) and return the whole object:\n"
                   f"{json.dumps(current, ensure_ascii=False)}")
    batch = parse(llm(prompt), cfg, plan)
    bad = {f: v for f, v in findings(cfg, batch, source_text, plan).items() if v and (not rewrite or f == rewrite[0])}
    if bad:   # one retry, with the findings spelled out
        listed = "\n".join(f"- {f}: {'; '.join(v)}" for f, v in bad.items())
        batch = parse(llm(f"{prompt}\n\nYour first version had these problems, fix them:\n{listed}\n"
                          f"First version:\n{json.dumps(batch, ensure_ascii=False)}"), cfg, plan)
    if rewrite:   # the other posts stay exactly as they were, whatever the model returned
        kind, current, _ = rewrite
        topics = {**current.get("topics", {}), kind: batch["topics"].get(kind, "")}
        batch = {**current, kind: batch[kind], "topics": topics}
    return batch


def post_record(cfg: dict, plan: dict, batch: dict, kind: str, due: dt.datetime, files: list[str]) -> dict:
    part = batch[kind]
    text = part["text"].strip()
    link = cfg.get("links", {}).get(kind)
    info = plan.get(kind, {})
    title = str(part.get("title") or "")
    if kind == "meme":
        title = str((part.get("visual") or {}).get("title") or title)
    if kind == "image":
        title = str(part.get("alt") or title)
    return {"text": f"{text}\n\n{link}" if link else text, "title": title[:100], "kind": kind,
            "role": info.get("role", ""), "pillar": info.get("pillar", ""), "angle": info.get("angle", ""),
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
            plan = week_plan(cfg, monday, week)
            if rewrite[0] not in plan:
                raise common.Refused(f"unknown format: {rewrite[0]}")
        elif cfg.get("plan"):
            plan = draw_plan(cfg, monday)
        else:
            plan = legacy_plan(cfg)
        targets = [rewrite[0]] if rewrite else list(plan)
        for kind in targets:
            old = week["posts"].get(kind, {}) if week else {}
            if old.get("status") in ("sending", "scheduled"):
                raise common.Refused(f"{name}/{monday}/{kind} is linked to a Buffer post: use \"reopen\" and \"edit\"")
        if rewrite:
            batch = write(cfg, monday, plan, (rewrite[0], week["batch"], rewrite[1]))
        elif batch is None:
            batch = write(cfg, monday, plan)
        else:
            batch = validate(batch, cfg, plan)
        batch = {k: v for k, v in batch.items() if k in plan or k == "topics"}
        # A new unguessable folder each time: the media end up on a public URL, and an old approval cannot match.
        folder = week["folder"] if rewrite else f"{monday.isoformat()}-{secrets.token_hex(6)}"
        to_render = {f: batch[f] for f in targets}
        files = render.media(cfg, to_render, common.DATA / name / "media" / folder)
        posts = dict(week["posts"]) if rewrite else {}
        for kind, due in zip(plan, common.week_slots(cfg, monday)):
            if kind in targets:
                replaces = posts.get(kind, {}).get("replaces")   # its old Buffer draft is deleted once the new one is in
                posts[kind] = post_record(cfg, plan, batch, kind, due, files[kind])
                if replaces:
                    posts[kind]["replaces"] = replaces
        week = {"week": monday.isoformat(), "folder": folder,
                **({"plan": plan} if cfg.get("plan") else {}), "batch": batch, "posts": posts}
        common.write_json(path, week)
        return week

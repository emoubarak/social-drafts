"""Text checks. Every rule comes from account.json: an account that declares nothing gets no check.

The checks only report. The person approving a post decides what to do with the findings.
"""
import os, re, shlex, subprocess, tempfile

NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
URL = re.compile(r"https?://\S+")

# Generic signs of machine-written marketing copy, enabled with "ai_tics": true.
# Some patterns follow the list of AI tells in marketingskills (MIT, see THIRD_PARTY_NOTICES).
TICS = [
    (r"—", "em dash"),
    (r"\b(it['’]s not|this isn['’]t)\b[^.!?\n]{1,80}[,;:.]\s*(it['’]s|this is)\b", "\"it's not X, it's Y\""),
    (r"\bnot because\b[^.!?\n]{1,80}\.\s*because\b", "\"not because X. Because Y\""),
    (r"\bno\s+\w+,\s*no\s+\w+,\s*no\s+\w+", "list of negations"),
    (r"(^|[.!?]\s+)(the result|the answer|the secret|the best part)\s*[?:]", "question or colon that answers itself"),
    (r"\b(in today['’]s|in a world where)\b", "stock opening"),
    (r"\b(unlock\w*|say goodbye to|next level|here['’]s the thing|let that sink in|read that again|seamless\w*|"
     r"elevate|supercharge|delve|game[- ]changer)\b", "empty phrase"),
    (r"^\s*(agree|thoughts)\s*\?\s*$", "comment bait"),
    (r"^\s*[\U0001F300-\U0001FAFF✅✨⭐➡]\s", "emoji used as a bullet"),
]


def tics(text: str) -> list[str]:
    out = [f"{label}: \"{line.strip()[:100]}\""
           for line in text.splitlines() for rx, label in TICS if re.search(rx, line, re.I)]
    run = longest = 0
    for line in (x.strip() for x in text.splitlines() if x.strip()):
        short = len(line) < 70 and line.count(".") <= 1 and not line.startswith(("-", "*", "|", "#"))
        run = run + 1 if short else 0
        longest = max(longest, run)
    if longest > 5:
        out.append("one short sentence per line throughout: write paragraphs")
    return out


def repetitions(text: str, cfg: dict) -> list[str]:
    """The same word (a final "s" ignored, then matched on 7 letters) more than `max_word_repeats` times."""
    limit = cfg.get("max_word_repeats")
    if not limit:
        return []
    ignored = {w.lower() for w in cfg.get("stopwords", [])}
    seen = {}
    for word in re.findall(r"\w+", URL.sub("", text)):
        if len(word) >= 5 and word.lower() not in ignored and not word.startswith("#"):
            seen.setdefault(word.lower().removesuffix("s")[:7], []).append(word)
    return [f"repetition: \"{'/'.join(sorted(set(v)))}\" {len(v)} times ({limit} at most)"
            for v in seen.values() if len(v) > limit]


def external(text: str) -> list[str]:
    """SOCIAL_CHECK_CMD receives a file ({file}) and prints one finding per line; SOCIAL_CHECK_CLEAN marks "nothing"."""
    command = os.environ.get("SOCIAL_CHECK_CMD")
    if not command:
        return []
    with tempfile.NamedTemporaryFile("w", suffix=".md") as f:
        f.write(text)
        f.flush()
        try:
            out = subprocess.run([a.replace("{file}", f.name) for a in shlex.split(command)],
                                 capture_output=True, text=True, timeout=120).stdout
        except (OSError, subprocess.TimeoutExpired) as e:
            return [f"external check did not run: {e}"]
    clean = os.environ.get("SOCIAL_CHECK_CLEAN")
    if clean and clean in out:
        return []
    return [line.strip() for line in out.splitlines() if line.strip()][:6]


def style(text: str, cfg: dict) -> list[str]:
    """Sentence-level rules: `forbidden_patterns`, `adverb_suffix`, `max_words_per_sentence`."""
    out = []
    patterns = [(re.compile(rx, re.I), why) for rx, why in cfg.get("forbidden_patterns", [])]
    suffix, allowed = cfg.get("adverb_suffix"), {w.lower() for w in cfg.get("adverb_exceptions", [])}
    most = cfg.get("max_words_per_sentence")
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
        sentence = sentence.strip()
        if not sentence or sentence.startswith("http"):
            continue
        out += [f"{why}: \"{sentence[:100]}\"" for rx, why in patterns if rx.search(sentence)]
        if suffix:
            found = [w for w in re.findall(rf"\b\w+{re.escape(suffix)}\b", sentence, re.I) if w.lower() not in allowed]
            if found:
                out.append(f"adverb ({', '.join(found)}): \"{sentence[:100]}\"")
        if most and len(re.findall(r"\w+(?:['’]\w+)?", sentence)) > most:
            out.append(f"sentence over {most} words: \"{sentence[:100]}\"")
    return out


def problems(text: str, cfg: dict, body: bool = True, source_text: str = "") -> list[str]:
    """All findings for one text. `body=False` for text printed inside media: no length or repetition rule."""
    # The links the account itself appends are not part of what is checked.
    for link in cfg.get("links", {}).values():
        text = text.replace(link, "")
    text = text.strip()
    low = text.lower()
    out = [f"forbidden: \"{w}\"" for w in cfg.get("forbidden", []) if w.lower() in low]
    out += style(text, cfg)
    if cfg.get("ai_tics"):
        out += tics(text)
    for rule in cfg.get("required", []):   # {"if": regex, "all": [words], "any": [words]}
        if re.search(rule["if"], text, re.I):
            out += [f"\"{w}\" required when the text matches /{rule['if']}/"
                    for w in rule.get("all", []) if w.lower() not in low]
            if rule.get("any") and not any(w.lower() in low for w in rule["any"]):
                out.append(f"one of {rule['any']} required when the text matches /{rule['if']}/")
    if re.search(r"<[^>]*>|\bTODO\b", text):
        out.append("placeholder left in the text")
    if not cfg.get("links_allowed", True) and URL.search(text):
        out.append("contains a link")
    numbers = sorted(set(NUMBER.findall(URL.sub("", text))))
    if cfg.get("numbers_from_sources") and body:
        known = set(NUMBER.findall(source_text))
        out += [f"number {n} not found in the source documents" for n in numbers if n not in known]
    if not body:
        return out
    out += repetitions(text, cfg)
    if cfg.get("external_check"):
        out += external(text)
    if cfg.get("max_chars") and len(text) > cfg["max_chars"]:
        out.append(f"too long ({len(text)} characters, {cfg['max_chars']} at most)")
    if cfg.get("min_chars") and len(text) < cfg["min_chars"]:
        out.append(f"too short ({len(text)} characters, {cfg['min_chars']} at least)")
    tags = re.findall(r"#\w+", URL.sub("", text))
    if cfg.get("max_hashtags") is not None and len(tags) > cfg["max_hashtags"]:
        out.append(f"{len(tags)} hashtags ({cfg['max_hashtags']} at most)")
    if cfg.get("allowed_hashtags"):
        ok = {t.lower() for t in cfg["allowed_hashtags"]}
        out += [f"hashtag {t} not in the allowed list" for t in tags if t.lower() not in ok]
    return out


def same_openings(texts: dict, brand: str = "") -> dict:
    """Posts of one week that start with the same two words, or (with `brand`) whose paragraph naming it does."""
    out = {}

    def naming(value):
        paragraphs = value.strip().split("\n\n")
        return next((p for p in reversed(paragraphs) if brand in p), paragraphs[-1])

    for what, take in [("opening", str.strip)] + ([(f"sentence about {brand}", naming)] if brand else []):
        starts = {}
        for key, value in texts.items():
            starts.setdefault(" ".join(re.findall(r"\w+", take(value))[:2]).lower(), []).append(key)
        for start, keys in starts.items():
            if len(keys) > 1:
                for key in keys:
                    out.setdefault(key, []).append(
                        f"same {what} as {', '.join(k for k in keys if k != key)} (\"{start}\")")
    return out

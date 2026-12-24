"""Farcaster, a second platform of an X account: the same approved post typed into farcaster.xyz. The click "Cast"
stays with the person. An account enables it with "farcaster": {"handle", "bytes", "link"}."""
import re
from pathlib import Path

import agents, checks

TARGET = {"name": "Farcaster", "compose": "https://farcaster.xyz/~/compose", "field": None, "button": "Cast",
          "fixed_wait": True, "wait": "Wait until the cast text box is visible, then stop"}


def default_text(cfg: dict, x_text: str) -> str:
    link, text = cfg["farcaster"].get("link", ""), x_text.strip()
    return text if not link or text.endswith(link) else f"{text}\n\n{link}"


def problems(cfg: dict, text: str) -> list[str]:
    f = cfg["farcaster"]
    out = checks.problems(text, {**cfg, "max_chars": None, "max_hashtags": 0, "allowed_hashtags": None, "links": {}})
    size = len(text.encode())
    if size > f.get("bytes", 1024):
        out.append(f"too long ({size} bytes, {f.get('bytes', 1024)} at most)")
    link = f.get("link")
    if link and (text.count(link) != 1 or not text.strip().endswith(link)):
        out.append(f"must contain {link} exactly once, as the last line")
    return out


def prepare(cfg: dict, ref: str, text: str, media: Path | None = None, channel: str | None = None) -> int:
    if channel and not re.fullmatch(r"[a-z0-9-]{1,32}", channel):
        raise agents.BeforeClick(f"bad Farcaster channel key: {channel!r}")
    if len(text.encode()) > cfg["farcaster"].get("bytes", 1024):
        raise agents.BeforeClick("Farcaster text too long")
    if media and media.suffix.lower() in (".mp4", ".mov", ".webm", ".m4v"):   # many accounts cannot upload video
        image = media.with_suffix(".png")
        media = image if image.is_file() else None
    target = dict(TARGET, compose=f"{TARGET['compose']}?channelKey={channel}", name=f"Farcaster /{channel}") \
        if channel else TARGET
    return agents.prepare(cfg["browser_profile"], f"[social] {target['name']} cast {ref}", text, media, target)

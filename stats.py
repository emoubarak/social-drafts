"""Per-post performance from Buffer: stored snapshots at 48 hours and 7 days, and a monthly recap."""
import datetime as dt, json, statistics

import buffer, common

# (bucket, minimum age in hours, maximum age in hours); Buffer refreshes a post's metrics for 30 days.
BUCKETS = (("48h", 36, 144), ("7d", 144, 24 * 30))
FIELDS = {"impressions": "impressions", "reach": "reach", "engagementRate": "engagement_rate", "reactions": "reactions",
          "comments": "comments", "shares": "shares", "views": "views", "viewers": "viewers",
          "totalTimeWatched": "total_time_watched"}


def stats_file(name: str):
    return common.DATA / name / "stats.jsonl"


def rows(name: str) -> list[dict]:
    path = stats_file(name)
    if not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        if line.strip():
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict) and value.get("ref"):
                out.append(value)
    return out


def snapshot(name: str, dry_run: bool = False, now: dt.datetime | None = None) -> list[dict]:
    """Reads this account's Buffer posts and stores what is not captured yet: one row at 48h, one at 7 days."""
    cfg = common.account(name)
    if cfg.get("platform") == "x":
        raise common.Refused("stats read Buffer metrics: X accounts are not supported")
    channel = common.channel(cfg)
    if not channel:
        raise common.Refused(f"no Buffer channel for {name}")
    now = now or dt.datetime.now(dt.timezone.utc)
    with common.lock(name):
        known = rows(name)
        seen = {(r["ref"], r["bucket"]) for r in known}
        try:
            nodes = {p["id"]: p for p in buffer.channel_posts(channel)}
        except (OSError, ValueError) as e:
            raise common.Refused(f"could not read Buffer: {e}") from None
        fresh = []
        for path in common.weeks(name):
            week = json.loads(path.read_text())
            for kind, post in week["posts"].items():
                pid = post.get("buffer_post")
                node = nodes.get(pid) if pid else None
                if not node or node.get("status") != "sent" or not post.get("due") or not node.get("metrics"):
                    continue
                due = dt.datetime.fromisoformat(post["due"]).astimezone(dt.timezone.utc)
                hours = (now - due).total_seconds() / 3600
                ref = f"{name}/{week['week']}/{kind}"
                for bucket, lo, hi in BUCKETS:
                    if hours < lo or hours >= hi or (ref, bucket) in seen:
                        continue
                    values = {}
                    for metric, key in FIELDS.items():
                        found = next((m.get("value") for m in node["metrics"] if m.get("type") == metric), None)
                        values[key] = round(found, 2) if isinstance(found, float) else found
                    if all(v is None for v in values.values()):
                        continue
                    fresh.append({
                        "ref": ref, "buffer_post": pid, "bucket": bucket, "captured_at": now.isoformat(timespec="seconds"),
                        "age_hours": round(hours, 1), "kind": post.get("kind") or kind, "role": post.get("role", ""),
                        "pillar": post.get("pillar", ""), "angle": post.get("angle", ""), "due": post.get("due"),
                        **values,
                    })
                    seen.add((ref, bucket))
        if fresh and not dry_run:
            path = stats_file(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a") as f:
                for row in fresh:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return fresh


def latest(name: str) -> list[dict]:
    """One row per post: its 7-day snapshot when it has one, else 48 hours."""
    chosen = {}
    for row in rows(name):
        chosen[row["ref"]] = row
    return sorted(chosen.values(), key=lambda r: r.get("due") or r["ref"])


def median(values):
    values = [v for v in values if isinstance(v, (int, float))]
    return round(statistics.median(values), 1) if values else None


def _table(rows_: list[dict], dimension: str) -> list[str]:
    groups = {}
    for r in rows_:
        groups.setdefault(r.get(dimension) or "-", []).append(r)
    lines = [f"## By {dimension}", "", "| value | n | impressions | reach | engagement % | comments |",
             "|---|---:|---:|---:|---:|---:|"]
    for value, group in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        comment = " (n<4: direction only)" if len(group) < 4 else ""
        lines.append(f"| {value}{comment} | {len(group)} | {median(r.get('impressions') for r in group)} | "
                     f"{median(r.get('reach') for r in group)} | {median(r.get('engagement_rate') for r in group)} | "
                     f"{sum(r.get('comments') or 0 for r in group)} |")
    return lines + [""]


def report(name: str) -> str:
    """A Markdown sum-up of the account's stored metrics; medians, never a verdict on under 4 posts."""
    cfg = common.account(name)
    rows_ = latest(name)
    if not rows_:
        return f"{cfg['name']}: no metrics yet (run stats after posts are sent)."
    lines = [f"# {cfg['name']}: LinkedIn performance", "", f"{len(rows_)} posts with metrics (7d snapshot, else 48h).", ""]
    for dimension in ("kind", "role", "pillar", "angle"):
        lines += _table(rows_, dimension)
    scored = sorted((r for r in rows_ if isinstance(r.get("engagement_rate"), (int, float))),
                    key=lambda r: r["engagement_rate"])
    if scored:
        lines += ["## Top 3 by engagement rate", ""]
        lines += [f"- {r['ref']} ({r.get('kind')}, {r.get('pillar') or '-'}/{r.get('angle') or '-'}): "
                  f"{r['engagement_rate']}%, {r.get('impressions')} impressions" for r in scored[-3:][::-1]]
        lines += ["", "## Bottom 3", ""]
        lines += [f"- {r['ref']} ({r.get('kind')}, {r.get('pillar') or '-'}/{r.get('angle') or '-'}): "
                  f"{r['engagement_rate']}%, {r.get('impressions')} impressions" for r in scored[:3]]
    lines += ["", "Read medians, not single posts; under 4 posts per value it is a direction, not a signal."]
    return "\n".join(lines)

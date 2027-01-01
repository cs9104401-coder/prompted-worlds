"""Persistent state, merge rules and static HTML refresh for the auto-updater."""
from __future__ import annotations

import copy
import json
import os
import re
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from .common import clean_text, iso_now, normalize_url, slugify

ROOT = Path(__file__).resolve().parent.parent
STATE_DIR = ROOT / "updater" / "state"
THUMBS_DIR = ROOT / "thumbs"
PENDING_MD = ROOT / "updater" / "PENDING.md"

AUTO_GAMES = STATE_DIR / "auto_games.json"
PENDING = STATE_DIR / "pending.json"
SEEN = STATE_DIR / "seen.json"
DEPLOY_PENDING = STATE_DIR / "deploy_pending.json"
LAST_RUN = STATE_DIR / "last_run.json"

RETRY_DAYS = 14
MAX_ATTEMPTS = 3

PERMANENT_PREFIXES = (
    "not-a-game-link",
    "sign-in:",
    "unsafe-url",
    "invalid-url",
    "not-https",
    "unrecognised-model",
    "no-model-credit",
    "http-status:404",
    "http-status:410",
)

DEFAULT_CHAPTER_ORDER = ["driving", "cities", "scenes", "flight", "water", "shooters", "sports", "othermodels", "stylised"]
DEFAULT_TOPIC_ORDER = ["driving", "cities", "scenes", "flight", "water", "shooters", "sports"]


# ------------------------------------------------------------------ JSON helpers
def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return copy.deepcopy(default)
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, value: Any, indent: int | None = 1) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, ensure_ascii=False, indent=indent) + "\n"
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def load_state(root: Path = ROOT) -> dict[str, Any]:
    state_dir = root / "updater" / "state"
    return {
        "auto": load_json(state_dir / "auto_games.json", {"updatedAt": None, "items": []}),
        "pending": load_json(state_dir / "pending.json", {"updatedAt": None, "items": {}}),
        "seen": load_json(state_dir / "seen.json", {"agentplugins": {}}),
        "deploy_pending": load_json(state_dir / "deploy_pending.json", {"pending": False, "since": None, "added": 0}),
    }


def save_state(root: Path, *, auto: dict | None = None, pending: dict | None = None, seen: dict | None = None,
               deploy_pending: dict | None = None) -> None:
    state_dir = root / "updater" / "state"
    if auto is not None:
        save_json(state_dir / "auto_games.json", auto)
    if pending is not None:
        save_json(state_dir / "pending.json", pending)
    if seen is not None:
        save_json(state_dir / "seen.json", seen)
    if deploy_pending is not None:
        save_json(state_dir / "deploy_pending.json", deploy_pending)


def load_site(root: Path = ROOT) -> dict[str, Any]:
    return json.loads((root / "data" / "site.json").read_text(encoding="utf-8"))


def write_site_files(site: dict[str, Any], root: Path = ROOT) -> None:
    data_dir = root / "data"
    (data_dir / "site.json").write_text(json.dumps(site, ensure_ascii=False, indent=1), encoding="utf-8")
    (data_dir / "site.js").write_text(
        "window.PROMPTED_DATA = " + json.dumps(site, ensure_ascii=False) + ";\n", encoding="utf-8"
    )


# ------------------------------------------------------------------ ids and pending policy
def make_unique_id(title: str, existing_ids: set[str], fallback: str = "") -> str:
    base = slugify(title)
    if base == "game" and fallback:
        base = slugify(fallback)
    candidate = base
    n = 2
    while candidate in existing_ids:
        suffix = f"-{n}"
        candidate = base[: 58 - len(suffix)].rstrip("-") + suffix
        n += 1
    return candidate


def pending_key(url: str) -> str:
    return normalize_url(url)


def catalogue_url_keys(site: dict[str, Any], auto_items: list[dict[str, Any]] | None = None) -> set[str]:
    """Normalized URLs already listed: play URLs plus each auto entry's source-listed URL."""
    keys: set[str] = set()
    for item in list(site.get("games") or []) + list(auto_items or []):
        for field in ("url", "listedUrl"):
            raw = str(item.get(field) or "").strip()
            if raw:
                key = normalize_url(raw)
                if key:
                    keys.add(key)
    return keys


def should_skip_pending(record: dict[str, Any], today: date) -> bool:
    reason = str(record.get("reason") or "")
    if any(reason.startswith(p) for p in PERMANENT_PREFIXES):
        return True
    attempts = int(record.get("attempts") or 1)
    if attempts >= MAX_ATTEMPTS:
        return True
    last = str(record.get("lastTried") or "")[:10]
    if last:
        try:
            last_date = date.fromisoformat(last)
            if (today - last_date).days < RETRY_DAYS:
                return True
        except ValueError:
            pass
    return False


def record_pending(pending: dict[str, Any], cand, reason: str, *, today_iso: str, models: list[str] | None = None) -> dict[str, Any]:
    """Insert or update one pending item; returns the stored record."""
    items = pending.setdefault("items", {})
    key = pending_key(cand.url)
    now = iso_now()
    prev = items.get(key)
    rec = {
        "url": str(cand.url)[:500],
        "title": clean_text(cand.title, 140),
        "model": " + ".join(models or []) or clean_text(getattr(cand, "model_label", "") or "", 64),
        "source": getattr(cand, "source", ""),
        "sourceId": getattr(cand, "source_id", ""),
        "listing": getattr(cand, "listing", None),
        "reason": reason[:160],
        "added": getattr(cand, "added", None),
        "firstSeen": (prev or {}).get("firstSeen") or now,
        "lastTried": now,
        "attempts": int((prev or {}).get("attempts") or 0) + 1,
    }
    items[key] = rec
    return rec


def prune_seen(seen: dict[str, Any], today: date, days: int = 150) -> dict[str, Any]:
    ap = seen.setdefault("agentplugins", {})
    cutoff = today.toordinal() - days
    for key in list(ap.keys()):
        try:
            if date.fromisoformat(str(ap[key])[:10]).toordinal() < cutoff:
                del ap[key]
        except ValueError:
            del ap[key]
    return seen


# ------------------------------------------------------------------ merge into site data
def _preview_kinds_all(site: dict[str, Any]) -> dict[str, int]:
    counts = {"capture": 0, "social": 0, "gallery": 0, "listing": 0, "post": 0, "official": 0}
    for item in list(site.get("games") or []) + list(site.get("watch") or []) + list(site.get("downloads") or []):
        prev = item.get("preview") or {}
        kind = prev.get("kind")
        if kind in counts:
            counts[kind] += 1
    return counts


def merge_auto_games(site: dict[str, Any], auto_items: list[dict[str, Any]], *, updated_label: str, updated_iso: str) -> dict[str, Any]:
    """Return a new site object = base catalogue + every auto-added game (idempotent)."""
    out = copy.deepcopy(site)
    base_games = [g for g in out.get("games", []) if not g.get("autoAdded")]
    seen_urls = {normalize_url(g.get("url", "")) for g in base_games}
    seen_ids = {g.get("id") for g in base_games}
    games = list(base_games)
    for item in auto_items:
        g = copy.deepcopy(item)
        gid = g.get("id")
        url_key = normalize_url(g.get("url", ""))
        if not gid or gid in seen_ids or not url_key or url_key in seen_urls:
            continue
        gid = ensure_preview_file(g)
        seen_ids.add(gid)
        seen_urls.add(url_key)
        games.append(g)
    out["games"] = games

    meta = out.setdefault("meta", {})
    chapter_order = meta.get("chapterOrder") or list(DEFAULT_CHAPTER_ORDER)
    topic_order = meta.get("topicOrder") or list(DEFAULT_TOPIC_ORDER)
    meta["chapterOrder"] = chapter_order
    meta["topicOrder"] = topic_order
    meta["checkedOn"] = meta.get("checkedOn") or updated_label
    meta["updatedOn"] = updated_label
    meta["updatedOnIso"] = updated_iso
    meta["autoAddedCount"] = sum(1 for g in games if g.get("autoAdded"))
    meta["modelCounts"] = [
        {"name": name, "count": count}
        for name, count in Counter(g.get("modelFamily") or g.get("model") or "Unknown" for g in games).most_common()
    ]
    meta["topicCounts"] = [
        {"name": topic, "count": sum(1 for g in games if g.get("topic") == topic)} for topic in topic_order
    ]
    watch = out.get("watch") or []
    downloads = out.get("downloads") or []
    galleries = out.get("galleries") or []
    failed = out.get("failed") or []
    stats = {
        "playable": len(games),
        "realistic": sum(1 for g in games if not g.get("stylised")),
        "stylised": sum(1 for g in games if g.get("stylised")),
        "watch": len(watch),
        "downloads": len(downloads),
        "galleries": len(galleries),
        "failed": len(failed),
        "models": len(meta["modelCounts"]),
        "signIn": sum(1 for g in games if g.get("auth")),
        "browserHeaders": sum(1 for g in games if g.get("needsBrowserHeaders")),
        "withLikes": sum(1 for g in games if g.get("likes") is not None),
        "withCreator": sum(1 for g in games if g.get("creator")),
        "featured": sum(1 for g in games if g.get("featuredRank")),
        "previews": sum(1 for g in games if g.get("preview"))
        + sum(1 for w in watch if w.get("preview"))
        + sum(1 for d in downloads if d.get("preview")),
    }
    meta["stats"] = stats
    counts = dict(meta.get("counts") or {})
    counts.update(
        {
            "playable": stats["playable"],
            "realistic": stats["realistic"],
            "stylised": stats["stylised"],
            "watchOnly": stats["watch"],
            "downloads": stats["downloads"],
            "featured": stats["featured"],
        }
    )
    meta["counts"] = counts
    meta["previewKinds"] = dict(Counter(g["preview"]["kind"] for g in games if g.get("preview")))
    return out


def ensure_preview_file(game: dict[str, Any]) -> str:
    """Normalise the preview file path on an auto-added game and return its id."""
    gid = str(game.get("id") or "").strip()
    prev = game.setdefault("preview", {"kind": "capture"})
    prev["kind"] = prev.get("kind") or "capture"
    prev["file"] = f"thumbs/{gid}.webp"
    prev.setdefault("source", game.get("url"))
    prev.setdefault("label", "Live screenshot captured by the updater")
    return gid


# ------------------------------------------------------------------ index.html refresh
_STAT_RE = re.compile(r'(data-(?:stat|count)="([A-Za-z0-9]+)"[^>]*>)(\d[\d,]*)(<)')
_PREV_RE = re.compile(r'(data-prev="([A-Za-z0-9]+)"[^>]*>)(\d[\d,]*)(<)')
_TIME_RE = re.compile(r"<time([^>]*\bdata-updated\b[^>]*)>([^<]*)</time>", re.I)


def _replace_time(match: re.Match, label: str, iso: str) -> str:
    attrs = match.group(1)
    if re.search(r"\bdatetime=\"[^\"]*\"", attrs):
        attrs = re.sub(r"\bdatetime=\"[^\"]*\"", f'datetime="{iso}"', attrs)
    else:
        attrs = f' datetime="{iso}"' + attrs
    return f"<time{attrs}>{label}</time>"


def refresh_index_html(html: str, site: dict[str, Any]) -> str:
    """Sync hard-coded visible counts, meta counts and 'updated' timestamps in index.html."""
    meta = site.get("meta") or {}
    stats = dict(meta.get("stats") or {})
    stats["startPicks"] = len(site.get("startPicks") or [])
    kinds = _preview_kinds_all(site)
    label = meta.get("updatedOn") or ""
    iso = meta.get("updatedOnIso") or ""

    def rep_stat(m: re.Match) -> str:
        key = m.group(2)
        if key in stats and stats[key] is not None:
            return f"{m.group(1)}{stats[key]}{m.group(4)}"
        return m.group(0)

    def rep_prev(m: re.Match) -> str:
        key = m.group(2)
        if key in kinds:
            return f"{m.group(1)}{kinds[key]}{m.group(4)}"
        return m.group(0)

    out = _STAT_RE.sub(rep_stat, html)
    out = _PREV_RE.sub(rep_prev, out)
    playable = int(stats.get("playable") or 0)
    realistic = int(stats.get("realistic") or 0)
    out = re.sub(r"(field guide to )\d[\d,]*( playable browser worlds)", lambda m: f"{m.group(1)}{playable}{m.group(2)}", out)
    out = re.sub(r'(content=")\d[\d,]*( playable AI-built)', lambda m: f"{m.group(1)}{playable}{m.group(2)}", out)
    out = re.sub(r"(not counted among the )\d[\d,]*( realistic worlds)", lambda m: f"{m.group(1)}{realistic}{m.group(2)}", out)
    if label and iso:
        out = _TIME_RE.sub(lambda m: _replace_time(m, label, iso), out)
    return out


def refresh_index_file(site: dict[str, Any], root: Path = ROOT) -> bool:
    path = root / "index.html"
    old = path.read_text(encoding="utf-8")
    new = refresh_index_html(old, site)
    if new != old:
        path.write_text(new, encoding="utf-8")
        return True
    return False


# ------------------------------------------------------------------ pending markdown
def render_pending_markdown(pending: dict[str, Any], *, limit: int = 80) -> str:
    items = list((pending.get("items") or {}).values())
    items.sort(key=lambda r: (str(r.get("lastTried") or ""), str(r.get("title") or "")), reverse=True)
    reasons = Counter(str(r.get("reason") or "unknown").split(":")[0] for r in items)
    lines = [
        "# Pending finds",
        "",
        "_Auto-generated by `python -m updater.run`. Do not edit by hand._",
        "",
        "Finds that did not pass the strict publish checks, kept for review. They are **not** on the live site.",
        "",
        f"- Total pending: **{len(items)}**",
        f"- Updated: {pending.get('updatedAt') or 'never'}",
        "- Reasons: " + (", ".join(f"`{k}` × {v}" for k, v in reasons.most_common()) or "none"),
        "",
    ]
    if items:
        lines += ["| Title | Model | Source | Why not published | Link | Added |", "|---|---|---|---|---|---|"]
        for r in items[:limit]:
            def cell(value: Any, cap: int = 110) -> str:
                text = clean_text(value, cap).replace("\\", "\\\\").replace("|", "\\|").replace("[", "\\[").replace("]", "\\]")
                return text or "—"

            url = str(r.get("url") or "")
            safe_url = url.replace(" ", "%20").replace("(", "%28").replace(")", "%29")
            link = f"[open]({safe_url})" if safe_url else "—"
            lines.append(
                f"| {cell(r.get('title'))} | {cell(r.get('model') or '—', 40)} | {cell(r.get('source') or '—', 24)} | "
                f"{cell(r.get('reason') or '—', 60)} | {link} | {str(r.get('lastTried') or '')[:10] or '—'} |"
            )
        if len(items) > limit:
            lines += ["", f"_…and {len(items) - limit} more in `updater/state/pending.json`._"]
    lines.append("")
    return "\n".join(lines)


def write_pending_markdown(pending: dict[str, Any], root: Path = ROOT) -> None:
    (root / "updater" / "PENDING.md").write_text(render_pending_markdown(pending), encoding="utf-8")


def utc_today() -> date:
    return datetime.now(timezone.utc).date()

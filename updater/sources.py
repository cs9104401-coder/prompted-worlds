"""Discovery collectors for galleries that explicitly credit an AI model.

Each collector returns Candidates plus non-fatal source errors. Nothing here
touches the live site: candidates still have to pass verification in verify.py.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from html import unescape
from typing import Any
from urllib.parse import urljoin, urlsplit

from .common import (
    UA,
    clean_text,
    extract_model,
    normalize_model_label,
    normalize_title,
    normalize_url,
    parse_int,
    parse_likes,
    slugify,
    strip_html,
)

BEATAPI_URL = "https://raw.githubusercontent.com/BeatAPI/awesome-ai-games/main/data/games.json"
AWESOME_OPUS_BASE = "https://raw.githubusercontent.com/fengyiqicoder/awesome-opus-5.6/main/"
AWESOME_OPUS_PATHS = ("all/games.md", "all/3d-worlds.md")
AGENTPLUGINS_OVERVIEW = "https://agentplugins.pro/ai-games/"
AGENTPLUGINS_ORIGIN = "https://agentplugins.pro"
AGENTPLUGINS_FALLBACK_SLUGS = ("claude-opus-5-6", "gpt-6-3-astra")

MAX_SOURCE_BYTES = 4_000_000


@dataclass
class Candidate:
    source: str
    source_id: str
    title: str
    url: str
    desc: str = ""
    models: list[str] = field(default_factory=list)
    model_label: str = ""
    creator: str | None = None
    likes: int | None = None
    added: str | None = None
    tags: list[str] = field(default_factory=list)
    listing: str | None = None
    category: str | None = None
    attribution: str = ""

    def dedupe_key(self) -> str:
        return normalize_url(self.url)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "sourceId": self.source_id,
            "title": self.title,
            "url": self.url,
            "desc": self.desc,
            "models": list(self.models),
            "model": self.model_label,
            "creator": self.creator,
            "likes": self.likes,
            "added": self.added,
            "tags": list(self.tags),
            "listing": self.listing,
            "category": self.category,
            "attribution": self.attribution,
        }


@dataclass
class CollectResult:
    candidates: list[Candidate] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)
    seen_updates: dict[str, str] = field(default_factory=dict)


class FetchError(RuntimeError):
    pass


def make_session():
    import requests

    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": UA,
            "Accept": "text/html,application/json,text/markdown;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
    )
    return session


def _get(session, url: str, timeout: float = 30.0):
    try:
        resp = session.get(url, timeout=timeout)
    except Exception as exc:  # network errors are reported per source, never fatal
        raise FetchError(f"{type(exc).__name__}: {str(exc)[:160]}") from exc
    status = getattr(resp, "status_code", 0)
    if status != 200:
        raise FetchError(f"HTTP {status} for {url}")
    content = getattr(resp, "content", b"") or b""
    if len(content) > MAX_SOURCE_BYTES:
        raise FetchError(f"response too large ({len(content)} bytes) for {url}")
    return resp


def _first(data: dict, *keys):
    for key in keys:
        value = data.get(key)
        if value not in (None, "", [], {}):
            return value
    return None


def _split_models(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        parts = [str(v) for v in value]
    else:
        parts = re.split(r"\s*(?:,|;|\+|\||/|\band\b)\s*", str(value))
    out: list[str] = []
    for part in parts:
        label = normalize_model_label(part)
        if label and label not in out:
            out.append(label)
    return out


# ------------------------------------------------------------------ BeatAPI
def parse_beatapi(data) -> list[Candidate]:
    """Parse BeatAPI/awesome-ai-games data/games.json."""
    items = data if isinstance(data, list) else (data or {}).get("games") or []
    out: list[Candidate] = []
    for item in items:
        if not isinstance(item, dict) or item.get("playable") is not True:
            continue
        url = str(_first(item, "liveUrl", "gameUrl", "url") or "").strip()
        title = clean_text(_first(item, "title", "name") or "")
        if not url or not title:
            continue
        model_label = clean_text(_first(item, "modelLabel", "model", "modelId") or "")
        models = _split_models(model_label)
        creator = clean_text(_first(item, "author", "creator", "submittedBy") or "") or None
        likes = parse_int(item.get("likes"))
        if likes is not None and likes <= 0:
            likes = None
        tags = []
        genre = _first(item, "genre", "category")
        if genre:
            tags.append(clean_text(genre))
        stack = item.get("stack")
        if isinstance(stack, list):
            tags.extend(clean_text(s) for s in stack[:4] if isinstance(s, str))
        desc = clean_text(_first(item, "summary", "description", "desc") or "", 240)
        source_id = clean_text(_first(item, "id", "slug") or url)
        out.append(
            Candidate(
                source="beatapi",
                source_id=source_id,
                title=title[:120],
                url=url,
                desc=desc,
                models=models,
                model_label=" + ".join(models),
                creator=creator,
                likes=likes,
                added=str(_first(item, "addedAt", "added", "date") or "")[:10] or None,
                tags=tags,
                listing="https://github.com/BeatAPI/awesome-ai-games",
                category=clean_text(genre) if genre else None,
                attribution="BeatAPI awesome-ai-games listing (modelLabel field)",
            )
        )
    return out


def collect_beatapi(session) -> CollectResult:
    res = CollectResult()
    try:
        resp = _get(session, BEATAPI_URL)
        data = resp.json()
    except (FetchError, ValueError) as exc:
        res.errors.append(f"beatapi: {exc}")
        return res
    res.candidates = parse_beatapi(data)
    res.stats["beatapi"] = {"playable": len(res.candidates)}
    return res


# ------------------------------------------------------------------ awesome-opus-5.6
_TD_RE = re.compile(r"<td\b[^>]*>(.*?)</td>", re.I | re.S)
_BOLD_LINK_RE = re.compile(
    r"<b>\s*<a\b[^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>\s*</b>", re.I | re.S
)
_SUB_RE = re.compile(r"<sub\b[^>]*>(.*?)</sub>", re.I | re.S)
_CREATOR_RE = re.compile(
    r"<a\b[^>]*href=\"https?://(?:www\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{2,30})\"[^>]*>\s*@?([^<]+?)\s*</a>",
    re.I,
)


def parse_awesome_opus_card(card_html: str, *, path: str, default_model: str = "Claude Opus 5.6") -> Candidate | None:
    """Parse one table-cell card from awesome-opus-5.6 all/*.md."""
    link = _BOLD_LINK_RE.search(card_html)
    if not link:
        return None
    url = unescape(link.group(1)).strip()
    title = strip_html(link.group(2), 140)
    if not url or not title:
        return None
    subs = _SUB_RE.findall(card_html)
    meta_html = subs[0] if subs else card_html
    creator = None
    for handle, text in _CREATOR_RE.findall(meta_html):
        # The first X link in the meta row is the creator; later ones are "Video" links.
        if text.strip().lower() in {"video", "watch", "trailer", "demo"}:
            continue
        creator = "@" + handle
        break
    likes = None
    m = re.search(r"(?:♥|♡|\blikes?\b)\s*([0-9][0-9.,]*\s*[kKmM]?)", meta_html)
    if m:
        likes = parse_likes(m.group(1))
    desc = ""
    for sub in subs[1:]:
        text = strip_html(sub, 260)
        if text and not re.match(r"^(?:video|watch|trailer)\b", text, re.I):
            desc = text
            break
    if not desc:
        # Some cards keep the blurb directly after the meta <sub>.
        tail = re.sub(r"<sub\b[^>]*>.*?</sub>", " ", card_html, flags=re.I | re.S)
        desc = strip_html(tail, 260)
    category = "3d-worlds" if "3d-worlds" in path else "games"
    return Candidate(
        source="awesome-opus",
        source_id=f"{path}:{slugify(title)}",
        title=title,
        url=url,
        desc=desc,
        models=[default_model],
        model_label=default_model,
        creator=creator,
        likes=likes,
        # The list moves recently added cards to the front; keep no stale date.
        added=None,
        tags=[category],
        listing="https://github.com/fengyiqicoder/awesome-opus-5.6",
        category=category,
        attribution="awesome-opus-5.6 list ('Things people built with Claude Opus 5.6')",
    )


def parse_awesome_opus(text: str, path: str) -> list[Candidate]:
    out: list[Candidate] = []
    seen: set[str] = set()
    for card in _TD_RE.findall(text):
        cand = parse_awesome_opus_card(card, path=path)
        if not cand:
            continue
        key = cand.dedupe_key()
        if key in seen:
            continue
        seen.add(key)
        out.append(cand)
    return out


def collect_awesome_opus(session) -> CollectResult:
    res = CollectResult()
    total = 0
    for path in AWESOME_OPUS_PATHS:
        url = AWESOME_OPUS_BASE + path
        try:
            resp = _get(session, url)
            text = resp.text
        except FetchError as exc:
            res.errors.append(f"awesome-opus {path}: {exc}")
            continue
        cards = parse_awesome_opus(text, path)
        total += len(cards)
        res.candidates.extend(cards)
    res.stats["awesome-opus"] = {"cards": total}
    return res


# ------------------------------------------------------------------ AgentPlugins
_CARD_RE = re.compile(r"<a\b[^>]*class=\"card gallery-card\"[^>]*>.*?</a>", re.I | re.S)
_ATTR_RE = re.compile(r"([a-zA-Z0-9_-]+)(?:=\"([^\"]*)\")?")


def _tag_attrs(tag: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for name, value in _ATTR_RE.findall(tag):
        attrs[name.lower()] = unescape(value or "")
    return attrs


def _model_slugs(overview_html: str) -> list[str]:
    slugs = re.findall(r"data-overview=\"/ai-games/([a-z0-9-]+)/\"", overview_html, re.I)
    unique = list(dict.fromkeys(slugs))
    return unique or list(AGENTPLUGINS_FALLBACK_SLUGS)


def parse_agentplugins_gallery(html: str, slug: str) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    for match in _CARD_RE.finditer(html):
        raw = match.group(0)
        open_tag = raw[: raw.find(">") + 1]
        attrs = _tag_attrs(open_tag)
        href = attrs.get("href", "")
        if not href.startswith("/ai-games/"):
            continue
        name_m = re.search(r"class=\"card-name\"[^>]*>(.*?)</span>", raw, re.I | re.S)
        agents_m = re.search(r"class=\"card-agents\"[^>]*>(.*?)</span>", raw, re.I | re.S)
        title = strip_html(name_m.group(1), 140) if name_m else ""
        card = {
            "href": href,
            "entry": attrs.get("data-entry", ""),
            "title": title,
            "creator": strip_html(agents_m.group(1), 60) if agents_m else "",
            "likes": parse_int(attrs.get("data-likes")),
            "added": attrs.get("data-added") or None,
            "published": attrs.get("data-published") or None,
            "category": attrs.get("data-category") or None,
            "tools": [t for t in attrs.get("data-tools", "").split() if t],
            "has_play": "data-has-play" in open_tag,
            "slug": slug,
        }
        cards.append(card)
    return cards


def _creator_from_agentplugins(detail_html: str) -> str | None:
    m = re.search(r"<dt>\s*Made by\s*</dt>\s*<dd[^>]*>(.*?)</dd>", detail_html, re.I | re.S)
    if not m:
        return None
    block = m.group(1)
    handle = re.search(r"class=\"handle\"[^>]*>(.*?)</span>", block, re.I | re.S)
    if handle:
        text = strip_html(handle.group(1), 40)
        if text:
            return text if text.startswith("@") else "@" + text.lstrip("@")
    name = re.search(r"<a\b[^>]*>(.*?)</a>", block, re.I | re.S)
    return strip_html(name.group(1), 60) if name else strip_html(block, 60) or None


def _made_with_chips_from_agentplugins(detail_html: str) -> list[str]:
    """Raw 'Made with' chips: they mix the AI model with tech tags like Three.js."""
    m = re.search(r"<dt>\s*Made with\s*</dt>\s*<dd[^>]*>(.*?)</dd>", detail_html, re.I | re.S)
    if not m:
        return []
    chips = re.findall(r"class=\"chip\"[^>]*>(.*?)</span>", m.group(1), re.I | re.S)
    if not chips:
        chips = [strip_html(m.group(1), 120)]
    out: list[str] = []
    for chip in chips:
        text = strip_html(chip, 60)
        if text and text not in out:
            out.append(text)
    return out


def parse_agentplugins_detail(html: str, card: dict[str, Any]) -> dict[str, Any]:
    """Extract the external play URL and explicit model credit from an entry page."""
    play_url = None
    for tag_m in re.finditer(r"<a\b[^>]*>", html, re.I):
        tag = tag_m.group(0)
        attrs = _tag_attrs(tag)
        if "data-play" not in attrs:
            continue
        href = attrs.get("href", "").strip()
        if href.startswith(("http://", "https://")):
            play_url = unescape(href)
            break
    h1_m = re.search(r"<h1\b[^>]*>(.*?)</h1>", html, re.I | re.S)
    title = strip_html(h1_m.group(1), 160) if h1_m else (card.get("title") or "")
    title = re.sub(r"\s+made with\s+.+$", "", title, flags=re.I).strip() or (card.get("title") or "")
    meta_m = re.search(r"<meta\b[^>]*name=\"description\"[^>]*content=\"([^\"]*)\"", html, re.I)
    if not meta_m:
        meta_m = re.search(r"<meta\b[^>]*content=\"([^\"]*)\"[^>]*name=\"description\"", html, re.I)
    desc = strip_html(meta_m.group(1), 260) if meta_m else ""
    # Drop trailing "By <creator>." sentences often appended to the meta blurb.
    desc = re.sub(r"\s+By\s+[A-Z][^.]{1,40}(?:\s+@[A-Za-z0-9_]+)?\.?\s*$", "", desc).strip()
    models: list[str] = []
    tech: list[str] = []
    for chip in _made_with_chips_from_agentplugins(html):
        found = extract_model(chip)
        if found:
            label = normalize_model_label(found)
            if label not in models:
                models.append(label)
        else:
            tech.append(chip)
    creator = _creator_from_agentplugins(detail_html=html)
    return {
        "play_url": play_url,
        "title": title,
        "desc": desc,
        "models": models,
        "tech": tech,
        "creator": creator,
    }


def collect_agentplugins(session, seen: dict[str, str], today_iso: str, max_detail_fetches: int = 80) -> CollectResult:
    """Scan AgentPlugins galleries for new playable entries, then their play links.

    Detail pages are fetched at most once per entry (tracked in `seen`), keeping
    daily runs to a handful of requests.
    """
    res = CollectResult()
    overview_url = AGENTPLUGINS_OVERVIEW
    try:
        overview = _get(session, overview_url).text
    except FetchError as exc:
        res.errors.append(f"agentplugins overview: {exc}")
        return res
    slugs = _model_slugs(overview)
    detail_fetches = 0
    scanned = 0
    new_seen = 0
    for slug in slugs:
        gallery_url = f"{AGENTPLUGINS_ORIGIN}/ai-games/{slug}/"
        try:
            gallery = _get(session, gallery_url).text
        except FetchError as exc:
            res.errors.append(f"agentplugins {slug}: {exc}")
            continue
        cards = parse_agentplugins_gallery(gallery, slug)
        for card in cards:
            if not card["has_play"]:
                continue
            scanned += 1
            key = card["href"]
            if key in seen:
                continue
            if detail_fetches >= max_detail_fetches:
                continue
            detail_fetches += 1
            detail_url = urljoin(AGENTPLUGINS_ORIGIN, card["href"])
            try:
                detail = _get(session, detail_url).text
            except FetchError as exc:
                res.errors.append(f"agentplugins detail {card['href']}: {exc}")
                continue
            parsed = parse_agentplugins_detail(detail, card)
            res.seen_updates[key] = today_iso
            new_seen += 1
            if not parsed["play_url"]:
                continue
            models = parsed["models"]
            title = parsed["title"] or card["title"] or card["entry"]
            res.candidates.append(
                Candidate(
                    source="agentplugins",
                    source_id=card["href"].strip("/").replace("/", ":"),
                    title=title[:120],
                    url=parsed["play_url"],
                    desc=clean_text(parsed["desc"], 240),
                    models=models,
                    model_label=" + ".join(models),
                    creator=parsed["creator"] or clean_text(card.get("creator") or "") or None,
                    likes=card.get("likes") if (card.get("likes") or 0) > 0 else None,
                    added=card.get("added"),
                    tags=[t for t in ([card.get("category")] + list(card.get("tools") or []) + list(parsed.get("tech") or [])) if t],
                    listing=detail_url,
                    category=card.get("category"),
                    attribution="AgentPlugins entry page ('Made with' credit)",
                )
            )
    res.stats["agentplugins"] = {
        "models": len(slugs),
        "playableCards": scanned,
        "detailFetches": detail_fetches,
        "newlySeen": new_seen,
    }
    return res


# ------------------------------------------------------------------ registry
COLLECTORS = {
    "beatapi": collect_beatapi,
    "awesome-opus": collect_awesome_opus,
    "agentplugins": collect_agentplugins,
}
DEFAULT_SOURCES = ("beatapi", "awesome-opus", "agentplugins")


def collect_all(session, sources, seen: dict[str, str], today_iso: str, agentplugins_cap: int = 80):
    candidates: list[Candidate] = []
    errors: list[str] = []
    stats: dict[str, Any] = {}
    seen_updates: dict[str, str] = {}
    for name in sources:
        if name == "beatapi":
            res = collect_beatapi(session)
        elif name == "awesome-opus":
            res = collect_awesome_opus(session)
        elif name == "agentplugins":
            res = collect_agentplugins(session, seen, today_iso, max_detail_fetches=agentplugins_cap)
        else:
            raise ValueError(f"unknown source: {name}")
        candidates.extend(res.candidates)
        errors.extend(res.errors)
        stats.update(res.stats)
        seen_updates.update(res.seen_updates)
    return CollectResult(candidates=candidates, errors=errors, stats=stats, seen_updates=seen_updates)

"""Pure helpers shared by the discovery, verification and storage code."""
from __future__ import annotations

import html
import ipaddress
import re
import socket
import unicodedata
from datetime import date, datetime, timezone
from functools import lru_cache
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

TAG_RE = re.compile(r"<[^>]+>")
SCRIPT_STYLE_RE = re.compile(r"<(script|style|noscript)\b[^>]*>.*?</\1\s*>", re.I | re.S)
WS_RE = re.compile(r"\s+")


def clean_text(value, limit: int | None = None) -> str:
    """Plain text: decode entities, collapse whitespace, drop control characters."""
    text = html.unescape(str(value or ""))
    text = text.replace("\u00a0", " ")
    text = "".join(ch for ch in text if ch == "\n" or ch == "\t" or ord(ch) >= 32)
    text = WS_RE.sub(" ", text).strip()
    if limit and len(text) > limit:
        cut = text[: max(0, limit - 1)].rstrip()
        if " " in cut:
            cut = cut.rsplit(" ", 1)[0]
        text = cut + "\u2026"
    return text


def strip_html(value, limit: int | None = None) -> str:
    text = SCRIPT_STYLE_RE.sub(" ", str(value or ""))
    text = TAG_RE.sub(" ", text)
    return clean_text(text, limit)


def parse_int(value) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    text = clean_text(value).replace(",", "")
    m = re.search(r"-?\d+(?:\.\d+)?", text)
    if not m:
        return None
    try:
        return int(float(m.group(0)))
    except ValueError:
        return None


def parse_likes(text) -> int | None:
    """Parse '4.0k', '22.0k', '♥ 488', '1,234 likes' into an int."""
    s = clean_text(text).lower().replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(k|m)?", s)
    if not m:
        return None
    n = float(m.group(1))
    if m.group(2) == "k":
        n *= 1000
    elif m.group(2) == "m":
        n *= 1_000_000
    return int(round(n))


def normalize_url(url) -> str:
    """Canonical form for duplicate checks. Keeps meaningful query params only."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
    except ValueError:
        return raw
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower().rstrip(".")
    port = parts.port
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"
    else:
        netloc = host
    path = parts.path or "/"
    if path != "/":
        path = path.rstrip("/")
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid", "mc_cid", "mc_eid"}
    ]
    return urlunsplit((scheme, netloc, path, urlencode(sorted(query)), ""))


def normalize_title(title) -> str:
    t = clean_text(title).lower()
    t = re.sub(r"^show hn\s*:\s*", "", t)
    t = unicodedata.normalize("NFKD", t)
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return WS_RE.sub(" ", t).strip()


def slugify(title, max_len: int = 58) -> str:
    text = normalize_title(title)
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    if not text:
        text = "game"
    if len(text) > max_len:
        cut = text[: max_len + 1]
        if "-" in cut:
            cut = cut.rsplit("-", 1)[0]
        text = cut.strip("-") or text[:max_len].strip("-")
    return text


def is_ip_public(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr.split("%", 1)[0])
    except ValueError:
        return False
    return bool(ip.is_global)


@lru_cache(maxsize=512)
def _resolve_host(host: str) -> tuple[str, ...]:
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return ()
    out = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and sockaddr[0] not in out:
            out.append(sockaddr[0])
    return tuple(out)


def is_public_http_url(url) -> bool:
    """True only for http(s) URLs on public internet hosts and standard web ports.

    This runs before the updater or headless browser fetches a source-supplied URL,
    so untrusted listings cannot point the runner at localhost, private networks or
    cloud metadata endpoints.
    """
    raw = str(url or "").strip()
    if not raw or any(ch.isspace() for ch in raw):
        return False
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        return False
    if parts.scheme.lower() not in {"http", "https"}:
        return False
    if parts.username or parts.password:
        return False
    host = (parts.hostname or "").lower().rstrip(".")
    if not host or len(host) > 253:
        return False
    if port is not None and port not in {80, 443}:
        return False
    if host in {"localhost", "localhost.localdomain", "ip6-localhost"}:
        return False
    if host.endswith((".local", ".localhost", ".internal", ".home.arpa", ".lan", ".test", ".invalid")):
        return False
    try:
        ipaddress.ip_address(host)
        return is_ip_public(host)
    except ValueError:
        pass
    if "." not in host:
        return False
    addresses = _resolve_host(host)
    if not addresses:
        return False
    return all(is_ip_public(addr) for addr in addresses)


# ------------------------------------------------------------------ model credits
_MODEL_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Anthropic
    (re.compile(r"\bClaude\s+(Fable|Opus|Sonnet|Haiku|Mythos)\s+(\d+(?:\.\d+)?)\b", re.I), "claude_named"),
    (re.compile(r"\bClaude\s+(\d+(?:\.\d+)?)\b", re.I), "claude_number"),
    (re.compile(r"\bFable\s+(\d+\.\d+)\b", re.I), "fable"),
    # OpenAI
    (re.compile(r"\bGPT[-\s](\d+(?:\.\d+)?)\s+(Astra|Pro|Mini|Nano|Turbo)\b", re.I), "gpt_suffix"),
    (re.compile(r"\bGPT[-\s](Ada)\b", re.I), "gpt_ada"),
    (re.compile(r"\bGPT[-\s](\d+(?:\.\d+)?)\b", re.I), "gpt_number"),
    # Google
    (re.compile(r"\bGemini\s+(\d+(?:\.\d+)?)\s+([A-Za-z][A-Za-z0-9-]*)\b", re.I), "gemini_named"),
    (re.compile(r"\bGemini\s+(Neon|Pro|Flash|Ultra|Nano)\b", re.I), "gemini_word"),
    # Other labs
    (re.compile(r"\bGrok\s+(\d+(?:\.\d+)?)\b", re.I), "grok"),
    (re.compile(r"\bKimi\s+K(\d+(?:\.\d+)?)\b", re.I), "kimi"),
    (re.compile(r"\bGLM[-\s]?(\d+(?:\.\d+)?)\b", re.I), "glm"),
    (re.compile(r"\bMiniMax\s+M(\d+(?:\.\d+)?)\b", re.I), "minimax"),
    (re.compile(r"\bStepFun\s+Step\s+(\d+(?:\.\d+)?)\b", re.I), "stepfun"),
    (re.compile(r"\bDeepSeek[-\s]?(V|R)(\d+(?:\.\d+)?)\b", re.I), "deepseek"),
    (re.compile(r"\bQwen\s*(\d+(?:\.\d+)?)\b", re.I), "qwen"),
    (re.compile(r"\bLlama\s*(\d+(?:\.\d+)?)\b", re.I), "llama"),
]

_CUE_BEFORE = re.compile(
    r"(?:made|built|created|written|coded|generated|programmed|vibe[- ]?coded|one[- ]?shot|powered)"
    r"\s+(?:with|by|using|in|on)\s*[:\-]?\s*$",
    re.I,
)
_CUE_AFTER = re.compile(
    r"^\s*(?:built|made|created|coded|generated)\s+(?:this|it|the)\b",
    re.I,
)


def _format_model(kind: str, groups: tuple[str | None, ...]) -> str:
    g = [x for x in groups if x is not None]
    if kind == "claude_named":
        return f"Claude {g[0].title()} {g[1]}"
    if kind == "claude_number":
        return f"Claude {g[0]}"
    if kind == "fable":
        return f"Claude Fable {g[0]}"
    if kind == "gpt_suffix":
        return f"GPT-{g[0]} {g[1].title()}"
    if kind == "gpt_ada":
        return "GPT-Ada"
    if kind == "gpt_number":
        return f"GPT-{g[0]}"
    if kind == "gemini_named":
        return f"Gemini {g[0]} {g[1].title()}"
    if kind == "gemini_word":
        return f"Gemini {g[0].title()}"
    if kind == "grok":
        return f"Grok {g[0]}"
    if kind == "kimi":
        return f"Kimi K{g[0]}"
    if kind == "glm":
        return f"GLM-{g[0]}"
    if kind == "minimax":
        return f"MiniMax M{g[0]}"
    if kind == "stepfun":
        return f"StepFun Step {g[0]}"
    if kind == "deepseek":
        return f"DeepSeek {g[0].upper()}{g[1]}"
    if kind == "qwen":
        return f"Qwen {g[0]}"
    if kind == "llama":
        return f"Llama {g[0]}"
    return " ".join(g)


def normalize_model_label(label) -> str:
    text = clean_text(label)
    if not text:
        return ""
    text = re.sub(r"\s*/\s*", " / ", text)
    text = re.sub(r"\s+", " ", text).strip(" ,;:-")
    if re.match(r"^Fable\s+\d", text, re.I):
        text = "Claude " + text
    m = re.match(r"^GPT\s+(\d.*)$", text, re.I)
    if m:
        text = "GPT-" + m.group(1)
    return text[:64]


def _model_matches(text: str) -> list[tuple[int, int, str]]:
    found: list[tuple[int, int, str]] = []
    taken: list[tuple[int, int]] = []
    for pattern, kind in _MODEL_PATTERNS:
        for m in pattern.finditer(text):
            start, end = m.span()
            if any(not (end <= a or start >= b) for a, b in taken):
                continue
            label = _format_model(kind, m.groups())
            found.append((start, end, label))
            taken.append((start, end))
    found.sort(key=lambda x: x[0])
    return found


def extract_model(text, require_cue: bool = False) -> str | None:
    """Find the first clearly attributed AI model name in free text.

    With require_cue=True the model must sit next to wording such as
    'built with' or 'made with', which keeps stray nav/footer mentions out.
    """
    cleaned = clean_text(text)
    if not cleaned:
        return None
    for start, end, label in _model_matches(cleaned):
        if not require_cue:
            return normalize_model_label(label)
        before = cleaned[max(0, start - 64) : start]
        after = cleaned[end : end + 48]
        if _CUE_BEFORE.search(before) or _CUE_AFTER.search(after):
            return normalize_model_label(label)
    return None


# ------------------------------------------------------------------ classification
TOPIC_KEYWORDS: dict[str, list[str]] = {
    "driving": [
        r"\brace\b", r"\bracing\b", r"\bracer\b", r"\brally\b", r"\bdrift(?:ing)?\b", r"\bdriving\b",
        r"\bdrive\b", r"\bcars?\b", r"\btruck(?:s|ing)?\b", r"\bmotorbikes?\b", r"\bmotorcycles?\b",
        r"\bbikes?\b", r"\bbicycles?\b", r"\bcycling\b", r"\bkarts?\b", r"\bkarting\b", r"\bformula\b",
        r"\bf1\b", r"\bhighway\b", r"\btraffic\b", r"\bparking\b", r"\btaxi\b", r"\bmtb\b", r"\bbmx\b",
        r"\bdownhill\b",
    ],
    "flight": [
        r"\bflight\b", r"\bfly(?:ing)?\b", r"\bpilot(?:ing)?\b", r"\bplanes?\b", r"\bjets?\b",
        r"\baircraft\b", r"\bspace\b", r"\bspacecraft\b", r"\bstarships?\b", r"\brockets?\b", r"\borbit(?:al)?\b",
        r"\bastronauts?\b", r"\bsatellites?\b", r"\bdrones?\b", r"\bgliders?\b", r"\bhelicopters?\b",
        r"\bwarp\b", r"\btunnel\b", r"\bsky\b", r"\blaunch\b",
    ],
    "water": [
        r"\bboats?\b", r"\bsail(?:ing|boat)?\b", r"\bsubmarines?\b", r"\bships?\b", r"\bocean\b",
        r"\bsea\b", r"\bunderwater\b", r"\bdive\b", r"\bdiving\b", r"\bjets?\s*ski\b", r"\bjet\s*ski\b",
        r"\bfishing\b", r"\bharbou?r\b", r"\breef\b", r"\bmarina\b", r"\byacht\b", r"\braft\b",
        r"\briver\b", r"\bwater\b", r"\bdeep\b",
    ],
    "shooters": [
        r"\bshooters?\b", r"\bshooting\b", r"\bfps\b", r"\bguns?\b", r"\bzombies?\b", r"\bsurvival\b",
        r"\bhorror\b", r"\bcombat\b", r"\bbattles?\b", r"\bwar\b", r"\bdeathmatch\b", r"\bfirefight\b",
        r"\bsoldiers?\b", r"\barmy\b", r"\bmilitary\b", r"\binvasion\b", r"\bdefen[cs]e\b",
        r"\broguelike\b", r"\broguelite\b", r"\bdungeon\b", r"\baction\b", r"\bfight(?:ing)?\b",
        r"\braid\b", r"\bmonsters?\b", r"\bdemons?\b", r"\bknights?\b",
    ],
    "sports": [
        r"\bsports?\b", r"\bsnow(?:boarding)?\b", r"\bski(?:ing)?\b", r"\bskate(?:boarding|ting)?\b",
        r"\bsurf(?:ing)?\b", r"\bfootball\b", r"\bsoccer\b", r"\btennis\b", r"\bbasketball\b",
        r"\bbaseball\b", r"\bgolf\b", r"\bboxing\b", r"\bbowling\b", r"\bhockey\b", r"\bcricket\b",
        r"\brugby\b", r"\bclimbing\b", r"\bparkour\b", r"\bsnowboard\b", r"\bskate\b", r"\bstunts?\b",
        r"\bmatch\b", r"\btournament\b",
    ],
    "cities": [
        r"\bcity\b", r"\bcities\b", r"\bcityscape\b", r"\bmetropolis\b", r"\bdowntown\b", r"\bstreets?\b",
        r"\burban\b", r"\bvillage\b", r"\btown\b", r"\bmap\b", r"\bopen[- ]world\b", r"\bgta\b",
        r"\bmanhattan\b", r"\bnew york\b", r"\btokyo\b", r"\blondon\b", r"\bparis\b", r"\bdubai\b",
        r"\blisbon\b", r"\bshibuya\b", r"\bneighbou?rhood\b", r"\bcampus\b",
    ],
    "scenes": [
        r"\bscenes?\b", r"\bworlds?\b", r"\bsandbox\b", r"\bsim(?:ulator|ulation)?\b", r"\bwalk(?:ing)?\b",
        r"\bexplor(?:e|ation|ing)\b", r"\brooms?\b", r"\binteriors?\b", r"\barchitecture\b",
        r"\bbuildings?\b", r"\bgallery\b", r"\bmuseum\b", r"\bterrarium\b", r"\bdiorama\b",
        r"\bplanets?\b", r"\bislands?\b", r"\bgardens?\b", r"\bmeadow\b", r"\bforest\b", r"\bmountains?\b",
        r"\bvalleys?\b", r"\bcastles?\b", r"\bphysics\b", r"\buniverse\b", r"\bsolar system\b",
        r"\bdesk\b", r"\bmachine\b", r"\bfactory\b", r"\btrain\b",
    ],
}
_TOPIC_RES = {k: [re.compile(p, re.I) for p in pats] for k, pats in TOPIC_KEYWORDS.items()}
_TOPIC_ORDER = ["driving", "flight", "water", "shooters", "sports", "cities", "scenes"]


def classify_topic(title, desc="", tags=()) -> str:
    title_s = clean_text(title).lower()
    desc_s = clean_text(desc).lower()
    tags_s = " ".join(clean_text(t).lower() for t in (tags or ()))
    scores: dict[str, int] = {}
    for topic in _TOPIC_ORDER:
        score = 0
        for rx in _TOPIC_RES[topic]:
            if rx.search(title_s):
                score += 3
            if rx.search(desc_s):
                score += 1
            if rx.search(tags_s):
                score += 2
        scores[topic] = score
    best = max(_TOPIC_ORDER, key=lambda t: scores[t])  # ties keep priority order
    return best if scores[best] > 0 else "scenes"


_STYLISED_RE = re.compile(
    r"\b(?:pixel(?:[- ]art)?|8[- ]bit|16[- ]bit|2d|2[- ]d|side[- ]?scroll\w*|hand[- ]drawn|"
    r"hand[- ]painted|painted|painterly|oil paint\w*|watercolou?r|colou?red pencil|ink|calligraph\w*|"
    r"sketch\w*|cartoon|anime|cel[- ]?shad\w*|voxel|lego|blocky|synthwave|retro|arcade|pinball|snake|"
    r"breakout|arkanoid|tetris|brick|rhythm|platformer|roguelike|roguelite|dungeon crawler|card game|"
    r"deckbuilder|board game|quiz|trivia|word game|puzzle|slingshot|mini[- ]?golf|jelly|bubble|maze|"
    r"text[- ]based|ascii|typing|top[- ]down|isometric|point[- ]and[- ]click|visual novel|tower defen[cs]e|"
    r"miniature|cat game|cat driving|cozy|whimsical|surreal|low[- ]?poly|stylised|stylized|toy)\b",
    re.I,
)


def looks_stylised(title, desc="", tags=()) -> bool:
    """Conservative heuristic: only strong visual/genre cues mark a build as stylised."""
    text = " ".join([clean_text(title), clean_text(desc), " ".join(clean_text(t) for t in (tags or ()))])
    return bool(_STYLISED_RE.search(text))


def date_label(d: date) -> str:
    return f"{d.day} {d.strftime('%b')} {d.year}"


def today_utc() -> date:
    return datetime.now(timezone.utc).date()


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

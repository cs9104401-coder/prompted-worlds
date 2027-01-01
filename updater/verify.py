"""Strict live verification and preview capture for auto-added games.

A candidate is published only when ALL of these hold:
  * the source gives an explicit AI-model credit we recognise;
  * the play URL is a public HTTPS page (not a sign-in wall or repository);
  * a real headless browser loads it with HTTP 2xx and stays on a public HTTPS URL;
  * the page shows a visible, reasonably sized <canvas> and mentions the game title;
  * the captured screenshot is a non-blank 800x500 WebP image.

Anything else becomes a pending entry with the reason it failed.
"""
from __future__ import annotations

import io
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from .common import (
    UA,
    classify_topic,
    clean_text,
    extract_model,
    is_public_http_url,
    iso_now,
    looks_stylised,
    normalize_model_label,
    normalize_title,
    normalize_url,
)

SCREENSHOT_SIZE = (800, 500)
VIEWPORT = (1280, 800)
MIN_CANVAS_W = 320
MIN_CANVAS_H = 180

GATED_HOSTS = {
    "claude.ai": "claude",
    "aistudio.google.com": "google",
    "makers.google.com": "google",
    "accounts.google.com": "google",
    "gemini.google.com": "google",
    "chatgpt.com": "openai",
    "roblox.com": "roblox",
}
NON_GAME_HOSTS = {
    "github.com": "links to a repository, not a playable page",
    "x.com": "links to an X post, not a playable page",
    "twitter.com": "links to an X post, not a playable page",
    "youtube.com": "links to a video, not a playable page",
    "youtu.be": "links to a video, not a playable page",
    "medium.com": "links to an article, not a playable page",
    "reddit.com": "links to a discussion, not a playable page",
    "discord.gg": "links to a chat invite, not a playable page",
}

SOURCE_LABELS = {
    "beatapi": "BeatAPI / awesome-ai-games",
    "awesome-opus": "awesome-opus-5.6",
    "agentplugins": "AgentPlugins",
}

_WALL_PATTERNS = [
    (re.compile(r"\b(?:sign|log)\s*in\b[^.\n]{0,40}\bto\s+(?:continue|play|view|access|open)\b", re.I), "sign-in-wall"),
    (re.compile(r"\byou\s+(?:must|need\s+to)\s+(?:be\s+)?(?:signed|logged)\s+in\b", re.I), "sign-in-wall"),
    (re.compile(r"\b(?:please\s+)?(?:sign|log)\s+in\s+to\s+continue\b", re.I), "sign-in-wall"),
    (re.compile(r"\benable\s+javascript\b", re.I), "requires-javascript"),
    (re.compile(r"\bverify\s+you\s+are\s+human\b|\bcaptcha\b|\bchecking\s+your\s+browser\b|\bjust\s+a\s+moment\b", re.I), "bot-challenge"),
    (re.compile(r"\baccess\s+denied\b|\b404\s+not\s+found\b|\bpage\s+not\s+found\b", re.I), "error-page"),
    (re.compile(r"\berror\s+creating\s+webgl\s+context\b|\byour\s+browser\s+does\s+not\s+support\s+webgl\b|\bwebgl\s+(?:is\s+)?not\s+supported\b", re.I), "webgl-error-page"),
]

_TITLE_STOP = {
    "the", "a", "an", "of", "in", "to", "and", "with", "for", "my", "you", "your", "is", "on",
    "at", "by", "or", "it", "this", "that", "game", "games", "world", "worlds", "3d", "play",
    "online", "free", "webgl", "html", "html5", "demo", "ai", "made", "build", "built",
}


# ------------------------------------------------------------------ URL / model gates
def host_gate(url: str) -> tuple[str, str] | None:
    """Return (auth, reason) for URLs that are known sign-in gates or non-game pages."""
    try:
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return None
    for domain, auth in GATED_HOSTS.items():
        if host == domain or host.endswith("." + domain):
            return auth, f"sign-in:{auth}"
    for domain, why in NON_GAME_HOSTS.items():
        if host == domain or host.endswith("." + domain):
            return "", f"not-a-game-link: {why}"
    return None


def is_chatgpt_site(url: str) -> bool:
    try:
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return host == "chatgpt.site" or host.endswith(".chatgpt.site")


def canonical_play_url(url: str) -> str:
    """Drop fragments and tracking params but keep path, query and trailing-slash style."""
    parts = urlsplit(str(url or "").strip())
    query = "&".join(
        pair for pair in parts.query.split("&")
        if pair and not pair.lower().split("=", 1)[0].startswith("utm_")
    )
    try:
        netloc = parts.hostname.lower() if parts.hostname else parts.netloc.lower()
        if parts.port is not None:
            netloc = f"{netloc}:{parts.port}"
    except ValueError:
        netloc = parts.netloc.lower()
    return urlunsplit((parts.scheme.lower(), netloc, parts.path or "/", query, ""))


def resolve_models(raw_models, raw_label: str = "") -> tuple[list[str], str | None]:
    """Validate that every source-credited model is a recognised named AI model."""
    tokens: list[str] = []
    for item in list(raw_models or []) + ([raw_label] if raw_label else []):
        for piece in re.split(r"\s*(?:\+|,|;|\||/|\band\b)\s*", clean_text(str(item or ""))):
            piece = piece.strip()
            if piece and piece not in tokens:
                tokens.append(piece)
    if not tokens:
        return [], "no-model-credit"
    models: list[str] = []
    for token in tokens:
        found = extract_model(token)
        if not found:
            return [], f"unrecognised-model:{token[:40]}"
        label = normalize_model_label(found)
        if label not in models:
            models.append(label)
    return models, None


def primary_family(model_label: str) -> bool:
    """Models shown in topic chapters rather than 'Built by other models'."""
    m = str(model_label or "").strip()
    if m.startswith("Claude "):
        return True
    if m.startswith("GPT-") and m != "GPT-Ada":
        return True
    if re.match(r"^Gemini\s+\d", m):
        return True
    return False


@dataclass
class PageObservation:
    requested_url: str
    final_url: str
    status: int | None
    title: str = ""
    h1: str = ""
    meta_description: str = ""
    text: str = ""
    canvases: list[dict[str, Any]] = field(default_factory=list)
    iframe_count: int = 0
    button_count: int = 0
    input_count: int = 0
    viewport: tuple[int, int] = VIEWPORT


@dataclass
class VerificationResult:
    ok: bool
    reason: str
    final_url: str = ""
    status: int | None = None
    title: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)
    screenshot: bytes | None = None
    needs_browser_headers: bool = False
    observation: PageObservation | None = None


def qualifying_canvas(obs: PageObservation) -> dict[str, Any] | None:
    vw, vh = obs.viewport
    best = None
    best_area = 0.0
    for box in obs.canvases or []:
        if not box.get("visible"):
            continue
        w = float(box.get("w") or 0)
        h = float(box.get("h") or 0)
        x = float(box.get("x") or 0)
        y = float(box.get("y") or 0)
        if w < MIN_CANVAS_W or h < MIN_CANVAS_H:
            continue
        if x >= vw or y >= vh or x + w <= 0 or y + h <= 0:
            continue
        area = w * h
        if area > best_area:
            best_area = area
            best = box
    return best


def title_matches(cand_title: str, obs: PageObservation) -> bool:
    tokens = [t for t in normalize_title(cand_title).split() if len(t) >= 2 and t not in _TITLE_STOP]
    if not tokens:
        return True  # non-Latin or symbol-only titles: no reliable token check
    haystack = " ".join(
        [obs.title or "", obs.h1 or "", obs.meta_description or "", (obs.text or "")[:4000]]
    )
    hay_words = set(normalize_title(haystack).split())
    joined = normalize_title(haystack)
    return any(tok in hay_words or (len(tok) >= 4 and tok in joined) for tok in tokens)


def evaluate_observation(obs: PageObservation, cand_title: str, *, check_public: bool = True) -> tuple[bool, str]:
    """Pure policy check over one rendered page observation."""
    if obs.status is None or not (200 <= int(obs.status) < 300):
        return False, f"http-status:{obs.status}"
    try:
        parts = urlsplit(obs.final_url or "")
        host = (parts.hostname or "").lower()
    except ValueError:
        return False, "bad-final-url"
    gate = host_gate(obs.final_url)
    if gate:
        auth, reason = gate
        if auth or "sign-in" not in reason:
            return False, reason
    if parts.scheme.lower() != "https":
        return False, "not-https"
    if check_public and not is_public_http_url(obs.final_url):
        return False, "final-url-not-public"

    head = (obs.title or "") + "\n" + (obs.text or "")[:3500]
    for pattern, reason in _WALL_PATTERNS:
        if pattern.search(head):
            return False, reason

    if qualifying_canvas(obs) is None:
        return False, "no-playable-canvas"
    if not title_matches(cand_title, obs):
        return False, "title-mismatch"
    return True, "ok"


# ------------------------------------------------------------------ screenshot quality
def image_metrics(image) -> dict[str, float]:
    """Colour/brightness stats used to reject blank or single-colour screenshots."""
    from PIL import Image

    rgb = image.convert("RGB")
    small = rgb.resize((160, 100), Image.Resampling.BILINEAR)
    gray = small.convert("L")
    hist = gray.histogram()
    total = sum(hist) or 1
    mean = sum(i * n for i, n in enumerate(hist)) / total
    var = sum(n * (i - mean) ** 2 for i, n in enumerate(hist)) / total
    std = var ** 0.5
    quant = {}
    pixels = small.get_flattened_data() if hasattr(small, "get_flattened_data") else small.getdata()
    for r, g, b in pixels:
        key = (r >> 5, g >> 5, b >> 5)
        quant[key] = quant.get(key, 0) + 1
    dominant = max(quant.values()) / total if quant else 1.0
    return {
        "mean": round(mean, 2),
        "std": round(std, 2),
        "colors": len(quant),
        "dominant": round(dominant, 3),
    }


def is_meaningful_image(image) -> tuple[bool, dict[str, float]]:
    """Reject blank/near-single-colour frames without rejecting dark night scenes.

    Calibrated on the 125 original live captures: legitimate dark scenes reach
    std ~2.5-5 and a dominant-colour share up to ~0.999, while blank frames sit
    at std ~0, 1 colour and dominant 1.0.
    """
    m = image_metrics(image)
    ok = (
        0.5 <= m["mean"] <= 254.5
        and m["std"] >= 1.8
        and m["colors"] >= 4
        and m["dominant"] <= 0.9995
    )
    return ok, m


def frame_to_webp(image) -> bytes:
    """Centre-crop any screenshot to the catalogue's 800x500 WebP preview size."""
    from PIL import Image, ImageOps

    rgb = image.convert("RGB")
    fitted = ImageOps.fit(rgb, SCREENSHOT_SIZE, method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
    buf = io.BytesIO()
    fitted.save(buf, "WEBP", quality=82, method=4)
    return buf.getvalue()


# ------------------------------------------------------------------ browser capture
_OBS_JS = r"""
() => {
  const canvases = Array.from(document.querySelectorAll('canvas')).map((c) => {
    const r = c.getBoundingClientRect();
    const cs = window.getComputedStyle(c);
    const opacity = parseFloat(cs.opacity || '1');
    return {
      w: r.width, h: r.height, x: r.x, y: r.y,
      visible: cs.display !== 'none' && cs.visibility !== 'hidden' && opacity > 0.05 && r.width > 0 && r.height > 0
    };
  });
  const h1 = document.querySelector('h1');
  const meta = document.querySelector('meta[name="description"]');
  return {
    title: document.title || '',
    h1: h1 ? (h1.innerText || '').slice(0, 300) : '',
    metaDescription: meta ? (meta.content || '').slice(0, 500) : '',
    text: document.body ? (document.body.innerText || '').slice(0, 5000) : '',
    canvases: canvases,
    iframeCount: document.querySelectorAll('iframe').length,
    buttonCount: document.querySelectorAll('button, [role="button"], input[type="button"], input[type="submit"], a.btn').length,
    inputCount: document.querySelectorAll('input, select, textarea').length,
    viewport: { w: window.innerWidth, h: window.innerHeight }
  };
}
"""


def observation_from_raw(raw: dict[str, Any], requested_url: str, final_url: str, status: int | None) -> PageObservation:
    vp = raw.get("viewport") or {}
    return PageObservation(
        requested_url=requested_url,
        final_url=final_url,
        status=status,
        title=str(raw.get("title") or ""),
        h1=str(raw.get("h1") or ""),
        meta_description=str(raw.get("metaDescription") or ""),
        text=str(raw.get("text") or ""),
        canvases=list(raw.get("canvases") or []),
        iframe_count=int(raw.get("iframeCount") or 0),
        button_count=int(raw.get("buttonCount") or 0),
        input_count=int(raw.get("inputCount") or 0),
        viewport=(int(vp.get("w") or VIEWPORT[0]), int(vp.get("h") or VIEWPORT[1])),
    )


def _short_error(exc: Exception) -> str:
    text = re.sub(r"\s+", " ", str(exc)).strip()
    return text[:120]


def verify_live(page, cand, *, nav_timeout: int = 30000, settle_ms: int = 3200) -> VerificationResult:
    """Load a candidate in a Playwright page, check it, and capture its preview."""
    from PIL import Image

    url = cand.url if hasattr(cand, "url") else cand["url"]
    title = cand.title if hasattr(cand, "title") else cand["title"]
    try:
        response = page.goto(url, wait_until="domcontentloaded", timeout=nav_timeout)
    except Exception as exc:
        msg = _short_error(exc)
        reason = "timeout" if "Timeout" in msg else "navigation-error"
        return VerificationResult(False, f"{reason}: {msg[:80]}" if reason == "navigation-error" else reason)
    status = response.status if response is not None else None

    # Give canvas-based builds a chance to mount, then let assets settle.
    deadline = time.time() + 5.0
    has_canvas = False
    while time.time() < deadline:
        try:
            has_canvas = page.evaluate("() => document.querySelectorAll('canvas').length > 0")
        except Exception:
            has_canvas = False
        if has_canvas:
            break
        page.wait_for_timeout(300)
    page.wait_for_timeout(settle_ms if has_canvas else 700)

    try:
        final_url = page.url
        raw = page.evaluate(_OBS_JS)
    except Exception as exc:
        return VerificationResult(False, f"page-read-error: {_short_error(exc)[:80]}", final_url=page.url, status=status)
    obs = observation_from_raw(raw, url, final_url, status)
    ok, reason = evaluate_observation(obs, title)
    base_evidence = {
        "title": obs.title[:160],
        "finalUrl": obs.final_url,
        "status": obs.status,
        "canvas": qualifying_canvas(obs),
        "canvasCount": len(obs.canvases),
        "textChars": len(obs.text),
    }
    if not ok:
        return VerificationResult(False, reason, final_url=final_url, status=status, title=obs.title, evidence=base_evidence, observation=obs)

    # Try to start the game (overlay click + a key press) before taking the preview.
    box = qualifying_canvas(obs)
    vw, vh = obs.viewport
    if box:
        try:
            cx = min(max(float(box.get("x", 0)) + float(box.get("w", 0)) / 2.0, 2.0), vw - 3.0)
            cy = min(max(float(box.get("y", 0)) + float(box.get("h", 0)) / 2.0, 2.0), vh - 3.0)
            page.mouse.click(cx, cy)
            page.wait_for_timeout(500)
            page.keyboard.press("ArrowUp")
            page.wait_for_timeout(1300)
        except Exception:
            pass

    jpeg = None
    for _ in range(2):
        try:
            jpeg = page.screenshot(type="jpeg", quality=86, timeout=20000)
            break
        except Exception:
            page.wait_for_timeout(500)
    if not jpeg:
        return VerificationResult(False, "screenshot-failed", final_url=page.url, status=status, title=obs.title, evidence=base_evidence, observation=obs)

    try:
        shot = Image.open(io.BytesIO(jpeg)).convert("RGB")
    except Exception:
        return VerificationResult(False, "screenshot-decode-failed", final_url=page.url, status=status, title=obs.title, evidence=base_evidence, observation=obs)
    meaningful, metrics = is_meaningful_image(shot)
    base_evidence["image"] = metrics
    base_evidence["screenshotSize"] = list(shot.size)
    if not meaningful:
        return VerificationResult(False, "blank-screenshot", final_url=page.url, status=status, title=obs.title, evidence=base_evidence, observation=obs)

    webp = frame_to_webp(shot)
    final_url = page.url
    needs_headers = is_chatgpt_site(final_url)
    return VerificationResult(
        True,
        "ok",
        final_url=final_url,
        status=status,
        title=obs.title,
        evidence=base_evidence,
        screenshot=webp,
        needs_browser_headers=needs_headers,
        observation=obs,
    )


def launch_browser(playwright):
    """Launch headless Chromium: bundled in CI, system Chrome locally, with fallbacks."""
    args = ["--disable-dev-shm-usage", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]
    forced = os.environ.get("PROMPTED_BROWSER_CHANNEL", "").strip()
    if forced:
        attempts: list[dict[str, Any]] = [{"channel": forced}]
    elif os.environ.get("CI"):
        attempts = [{}, {"channel": "chrome"}]
    else:
        attempts = [{"channel": "chrome"}, {}]
    last_error: Exception | None = None
    for kwargs in attempts:
        try:
            return playwright.chromium.launch(headless=True, args=args, **kwargs)
        except Exception as exc:
            last_error = exc
    raise RuntimeError(f"Could not launch Chromium: {_short_error(last_error or Exception('unknown'))}")


class Verifier:
    """Context manager owning one headless browser for a run."""

    def __init__(self) -> None:
        self._pw = None
        self._browser = None

    def __enter__(self) -> "Verifier":
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        try:
            self._browser = launch_browser(self._pw)
        except Exception:
            self._pw.stop()
            self._pw = None
            raise
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            if self._browser is not None:
                self._browser.close()
        finally:
            if self._pw is not None:
                self._pw.stop()
            self._browser = None
            self._pw = None

    def verify(self, cand, *, nav_timeout: int = 30000, settle_ms: int = 3200) -> VerificationResult:
        context = self._browser.new_context(
            viewport={"width": VIEWPORT[0], "height": VIEWPORT[1]},
            device_scale_factor=1,
            locale="en-US",
            user_agent=UA,
            extra_http_headers={"Accept-Language": "en-US,en;q=0.9"},
        )
        page = context.new_page()
        try:
            return verify_live(page, cand, nav_timeout=nav_timeout, settle_ms=settle_ms)
        finally:
            try:
                page.close()
            except Exception:
                pass
            try:
                context.close()
            except Exception:
                pass


# ------------------------------------------------------------------ catalogue entry
def build_game_entry(cand, gid: str, models: list[str], *, today_label: str, today_iso: str, url: str | None = None) -> dict[str, Any]:
    """Turn a verified candidate into a site-ready game object (preview.file points at thumbs/<id>.webp)."""
    play_url = canonical_play_url(url or cand.url)
    title = clean_text(cand.title, 120)
    desc = clean_text(cand.desc, 240)
    if not desc:
        desc = f"Browser build credited to {', '.join(models)}."
    model_label = " + ".join(models)
    stylised = looks_stylised(title, desc, cand.tags)
    topic = classify_topic(title, desc, cand.tags)
    if stylised:
        chapter = "stylised"
    elif all(primary_family(m) for m in models):
        chapter = topic
    else:
        chapter = "othermodels"
    likes = cand.likes if isinstance(cand.likes, int) and cand.likes > 0 else None
    creator = clean_text(cand.creator, 60) or None
    listed_url = str(getattr(cand, "url", "") or "").strip()
    entry = {
        "id": gid,
        "title": title,
        "desc": desc,
        "model": model_label,
        "modelFamily": model_label,
        "models": list(models),
        "creator": creator,
        "likes": likes,
        "url": play_url,
        "status": "200",
        "needsBrowserHeaders": is_chatgpt_site(play_url),
        "auth": None,
        "chapter": chapter,
        "topic": topic,
        "stylised": stylised,
        "source": f"Auto-added from {SOURCE_LABELS.get(cand.source, cand.source)}",
        "autoAdded": True,
        "addedOn": today_iso,
        "addedLabel": today_label,
        "discoveredVia": cand.source,
        "sourceListing": cand.listing,
        "modelEvidence": cand.attribution,
        "sourceAdded": cand.added,
        "verifiedAt": iso_now(),
        "preview": {
            "kind": "capture",
            "label": f"Live screenshot captured {today_label}",
            "source": play_url,
            "file": f"thumbs/{gid}.webp",
        },
    }
    if listed_url and normalize_url(listed_url) != normalize_url(play_url):
        # The source-listed URL redirected or upgraded to a different play URL; keep it so
        # later runs recognise the same source candidate as already listed.
        entry["listedUrl"] = listed_url[:500]
    return entry

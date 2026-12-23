"""Deploy the public Prompted site files to Netlify through the REST API (no CLI install needed).

- Stages only what the public site needs (no _build, QA shots, raw data or source JSON).
- Token: NETLIFY_AUTH_TOKEN env var (used in GitHub Actions), or the local Netlify CLI token file.
- Site: NETLIFY_SITE_ID env var, or the site recorded in _build/deploy_state.json
  (prompted-worlds.netlify.app). A brand-new site is created only with --allow-new-site.
- Publishes a zip deploy and waits until Netlify reports it as ready.

Usage: python _build/deploy_netlify.py [--name suggested-name] [--allow-new-site] [--dry-run]
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "_build"
STATE = BUILD / "deploy_state.json"
API = "https://api.netlify.com/api/v1"

PUBLIC_FILES = ["index.html", "styles.css", "app.js", "report.html", "_headers"]
PUBLIC_DIRS = ["thumbs", "assets"]
DATA_FILES = ["site.js"]  # inside data/

NAME_CANDIDATES = ["prompted-worlds", "prompted-ai-worlds", "prompted-field-guide", "prompted-games", "prompted-worlds-2026"]


def load_token() -> str:
    env_token = (os.environ.get("NETLIFY_AUTH_TOKEN") or os.environ.get("NETLIFY_API_TOKEN") or "").strip()
    if env_token:
        return env_token
    if os.environ.get("CI"):
        raise SystemExit(
            "NETLIFY_AUTH_TOKEN is not set. Add it as a repository Actions secret (Settings > Secrets and variables > Actions)."
        )
    appdata = os.environ.get("APPDATA")
    candidates = []
    if appdata:
        candidates.append(Path(appdata) / "netlify" / "Config" / "config.json")
    candidates.append(Path.home() / ".config" / "netlify" / "config.json")
    candidates.append(Path.home() / "Library" / "Preferences" / "netlify" / "config.json")
    for path in candidates:
        if path.exists():
            cfg = json.loads(path.read_text(encoding="utf-8"))
            for user in cfg.get("users", {}).values():
                token = (user.get("auth") or {}).get("token")
                if token:
                    return token
    raise SystemExit("No Netlify token found. Set NETLIFY_AUTH_TOKEN or run `netlify login` first.")


def stage(dest: Path) -> list[tuple[Path, str]]:
    dest.mkdir(parents=True, exist_ok=True)
    items: list[tuple[Path, str]] = []
    for name in PUBLIC_FILES:
        src = ROOT / name
        if not src.exists():
            raise SystemExit(f"Missing public file: {src}")
        shutil.copy2(src, dest / name)
        items.append((src, name))
    for name in DATA_FILES:
        src = ROOT / "data" / name
        if not src.exists():
            raise SystemExit(f"Missing data file: {src}")
        (dest / "data").mkdir(exist_ok=True)
        shutil.copy2(src, dest / "data" / name)
        items.append((src, f"data/{name}"))
    for d in PUBLIC_DIRS:
        for src in sorted((ROOT / d).rglob("*")):
            if src.is_file():
                rel = src.relative_to(ROOT).as_posix()
                out = dest / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, out)
                items.append((src, rel))
    return items


def make_zip(staging: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=7) as zf:
        for f in sorted(staging.rglob("*")):
            if f.is_file():
                rel = f.relative_to(staging).as_posix()
                zi = zipfile.ZipInfo(rel, date_time=(2026, 12, 23, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = 0o644 << 16
                zf.writestr(zi, f.read_bytes())
    return buf.getvalue()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default=None, help="suggested Netlify subdomain for a new site")
    ap.add_argument("--allow-new-site", action="store_true", help="create a new Netlify site if none is usable")
    ap.add_argument("--dry-run", action="store_true", help="stage and zip only; do not contact Netlify")
    args = ap.parse_args()

    with tempfile.TemporaryDirectory(prefix="prompted-deploy-") as tmp:
        staging = Path(tmp) / "site"
        items = stage(staging)
        total = sum(s.stat().st_size for s, _ in items)
        # sanity: index.html must sit at the zip root
        assert (staging / "index.html").exists()
        zip_bytes = make_zip(staging)
        print(f"staged {len(items)} files, {total / 1e6:.2f} MB raw -> {len(zip_bytes) / 1e6:.2f} MB zip")
        if args.dry_run:
            return

    token = load_token()
    h = {"Authorization": f"Bearer {token}"}
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    site_id = (os.environ.get("NETLIFY_SITE_ID") or "").strip() or state.get("siteId")
    site = None
    if site_id:
        r = requests.get(f"{API}/sites/{site_id}", headers=h, timeout=30)
        if r.ok:
            site = r.json()
        else:
            detail = ""
            try:
                detail = str(r.json().get("message") or "")[:120]
            except Exception:
                detail = r.text[:120]
            if not args.allow_new_site:
                raise SystemExit(
                    f"Netlify site {site_id} is not accessible with this token ({r.status_code} {detail}). "
                    "Check NETLIFY_SITE_ID / NETLIFY_AUTH_TOKEN, or pass --allow-new-site to create a new site."
                )
            print("previous site id not usable:", r.status_code, "- creating a new site (--allow-new-site)")
            site_id = None

    if not site:
        if not args.allow_new_site and not site_id:
            raise SystemExit("No Netlify site configured. Pass --allow-new-site or set NETLIFY_SITE_ID.")
        candidates = ([args.name] if args.name else []) + [n for n in NAME_CANDIDATES if n != args.name]
        last = None
        for name in candidates:
            r = requests.post(f"{API}/sites", headers=h, json={"name": name}, timeout=30)
            if r.status_code in (200, 201):
                site = r.json()
                break
            last = (name, r.status_code, r.text[:200])
            print(f"name '{name}' not available: {r.status_code} {r.text[:120]}")
            if r.status_code not in (409, 422):
                raise SystemExit(f"Netlify site creation failed: {r.status_code} {r.text[:300]}")
        if not site:
            raise SystemExit(f"Could not create a Netlify site. Last attempt: {last}")

    site_id = site["id"]
    # New sites on this team inherit SSO protection on every context, including production.
    # Keep preview/branch deploys private but make the production site publicly readable.
    if site.get("sso_login") and site.get("sso_login_context") == "all":
        fix = requests.patch(f"{API}/sites/{site_id}", headers=h, json={"sso_login_context": "non_production"}, timeout=30)
        if not fix.ok:
            raise SystemExit(f"Could not open production access: {fix.status_code} {fix.text[:200]}")
        print("access: sso_login_context changed from 'all' to 'non_production' so anyone can open production")
    print(f"site: {site['name']} -> {site.get('ssl_url') or site.get('url')} (id {site_id})")

    r = requests.post(
        f"{API}/sites/{site_id}/deploys",
        headers={**h, "Content-Type": "application/zip"},
        data=zip_bytes,
        timeout=180,
    )
    if r.status_code not in (200, 201):
        raise SystemExit(f"Deploy upload failed: {r.status_code} {r.text[:400]}")
    deploy = r.json()
    deploy_id = deploy["id"]
    print("deploy queued:", deploy_id, "state:", deploy.get("state"))

    deadline = time.time() + 300
    while time.time() < deadline:
        d = requests.get(f"{API}/deploys/{deploy_id}", headers=h, timeout=30).json()
        st = d.get("state")
        print("  state:", st, "| summary:", (d.get("summary") or {}).get("status"))
        if st == "ready":
            break
        if st == "error":
            raise SystemExit(f"Deploy failed: {d.get('error_message')}")
        time.sleep(3)
    else:
        raise SystemExit("Timed out waiting for Netlify deploy to become ready.")

    # Point the site's primary URL at this deploy (normally automatic for production deploys).
    pub = requests.get(f"{API}/sites/{site_id}", headers=h, timeout=30).json()
    state = {
        "siteId": site_id,
        "name": pub.get("name"),
        "url": pub.get("ssl_url") or pub.get("url"),
        "customDomain": pub.get("custom_domain"),
        "deployId": deploy_id,
        "deployPublishedAt": pub.get("published_deploy", {}).get("published_at") if pub.get("published_deploy", {}).get("id") == deploy_id else None,
        "ssoLoginContext": pub.get("sso_login_context"),
        "deployedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fileCount": len(items),
        "zipBytes": len(zip_bytes),
        "sha256": hashlib.sha256(zip_bytes).hexdigest(),
    }
    STATE.write_text(json.dumps(state, indent=1), encoding="utf-8")
    print("LIVE:", state["url"])
    print("published at:", state["deployPublishedAt"], "| files:", len(items), "| zip:", round(len(zip_bytes) / 1e6, 2), "MB")


if __name__ == "__main__":
    main()

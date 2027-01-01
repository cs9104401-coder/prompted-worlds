"""Discover, verify, merge and (optionally) deploy new AI-made browser games.

Usage:
  python -m updater.run                     # update local catalogue files, no deploy
  python -m updater.run --deploy            # legacy: also deploy to Netlify when something new passed
  python -m updater.run --dry-run --max 5   # verify a few candidates, write nothing
  python -m updater.run --sources beatapi,awesome-opus --max 10

In GitHub Actions the workflow's deploy job publishes the merged catalogue to
GitHub Pages after this command; it sets PROMPTED_PAGES_DEPLOY=1 so no Netlify
deploy is attempted and deploy_pending is left alone.

Exit codes: 0 success; 1 deploy failed; 2 fatal (all sources failed / browser unavailable).
"""
from __future__ import annotations

import argparse
import copy
import os
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from . import store
from .common import (
    date_label,
    is_public_http_url,
    iso_now,
    today_utc,
)
from .sources import DEFAULT_SOURCES, collect_all, make_session
from .verify import (
    Verifier,
    build_game_entry,
    host_gate,
    resolve_models,
)

ROOT = Path(__file__).resolve().parent.parent
DEPLOY_SCRIPT = ROOT / "_build" / "deploy_netlify.py"


def log(message: str = "") -> None:
    print(str(message), flush=True)


GENERIC_HOST_SUFFIXES = (
    "pages.dev", "vercel.app", "github.io", "netlify.app", "workers.dev", "chatgpt.site",
    "web.app", "firebaseapp.com", "onrender.com", "railway.app", "fly.dev",
)


def slug_hint(cand) -> str:
    """Fallback id hint for non-Latin titles, taken from the play URL itself."""
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(cand.url)
    except ValueError:
        parts = None
    if parts is not None:
        host = (parts.hostname or "").lower().removeprefix("www.")
        segments = [s for s in parts.path.split("/") if s and s not in ("index.html", "index.htm")]
        if any(host == suf or host.endswith("." + suf) for suf in GENERIC_HOST_SUFFIXES):
            if segments:
                return segments[-1]
        if host:
            return host.split(".")[0]
    source_id = str(getattr(cand, "source_id", "") or "")
    return source_id.rsplit(":", 1)[-1].strip("/").rsplit("/", 1)[-1]


def reason_group(reason: str) -> str:
    return str(reason or "unknown").split(":", 1)[0].strip() or "unknown"


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Prompted auto-updater")
    ap.add_argument("--deploy", action="store_true", help="legacy: deploy to Netlify when new entries passed verification (CI deploys to GitHub Pages separately)")
    ap.add_argument("--dry-run", action="store_true", help="verify candidates but do not write files, state or deploy")
    ap.add_argument("--max", type=int, default=int(os.environ.get("PROMPTED_MAX_VERIFY", "36") or 36),
                    help="maximum new candidates to verify in this run (default 36 or PROMPTED_MAX_VERIFY)")
    ap.add_argument("--sources", default=",".join(DEFAULT_SOURCES),
                    help="comma-separated sources: " + ", ".join(DEFAULT_SOURCES))
    ap.add_argument("--date", default=None, help="override UTC date (YYYY-MM-DD), useful for tests")
    ap.add_argument("--agentplugins-cap", type=int, default=int(os.environ.get("PROMPTED_AP_CAP", "70") or 70),
                    help="max AgentPlugins detail pages to fetch in this run")
    ap.add_argument("--settle-ms", type=int, default=int(os.environ.get("PROMPTED_SETTLE_MS", "3200") or 3200))
    return ap.parse_args(argv)


def deploy_site(root: Path, env: dict[str, str]) -> tuple[bool, str]:
    """Run the existing Netlify REST deploy script; returns (ok, last output line)."""
    script = root / "_build" / "deploy_netlify.py"
    if not script.exists():
        return False, f"deploy script missing: {script}"
    try:
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", str(script)],
            cwd=str(root),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=540,
        )
    except subprocess.TimeoutExpired:
        return False, "deploy timed out"
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if out:
        for line in out.splitlines()[-12:]:
            log("  deploy| " + line)
    if proc.returncode != 0:
        tail = (err or out).splitlines()[-3:]
        return False, " / ".join(tail)[:300] or f"exit {proc.returncode}"
    last = out.splitlines()[-1] if out else "deployed"
    return True, last[:200]


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    args = parse_args(argv)
    sources = [s.strip().lower() for s in str(args.sources).split(",") if s.strip()]
    unknown = [s for s in sources if s not in DEFAULT_SOURCES]
    if unknown:
        log(f"FATAL: unknown source(s): {', '.join(unknown)}")
        return 2
    today = date.fromisoformat(args.date) if args.date else today_utc()
    today_iso = today.isoformat()
    today_label = date_label(today)
    started = time.time()
    started_iso = iso_now()
    max_verify = max(0, int(args.max))

    root = ROOT
    site = store.load_site(root)
    state = store.load_state(root)
    auto_work = copy.deepcopy(state["auto"])
    pending_work = copy.deepcopy(state["pending"])
    seen_work = copy.deepcopy(state["seen"])
    deploy_state = copy.deepcopy(state["deploy_pending"])

    existing_ids = {g.get("id") for g in site.get("games", []) if g.get("id")}
    catalogue_keys = store.catalogue_url_keys(site, auto_work.get("items"))
    pending_items = pending_work.setdefault("items", {})
    seen_ap = seen_work.setdefault("agentplugins", {})

    log(f"Prompted updater | {today_iso} | sources={','.join(sources)} | max={max_verify}" + (" | DRY RUN" if args.dry_run else ""))

    # ---------------------------------------------------------------- discovery
    session = make_session()
    collected = collect_all(session, sources, seen_ap, today_iso, agentplugins_cap=max(0, args.agentplugins_cap))
    log(f"discovered: {len(collected.candidates)} candidate(s) | stats={collected.stats}")
    for err in collected.errors:
        log(f"  source warning: {err}")
    if len(collected.errors) >= max(1, len(sources)) and not collected.candidates:
        log("FATAL: every discovery source failed; nothing to do.")
        return 2
    seen_work["agentplugins"].update(collected.seen_updates)

    # ---------------------------------------------------------------- queue
    queue = []
    queued_keys: set[str] = set()
    skipped_dup = 0
    skipped_pending = 0
    for cand in collected.candidates:
        key = store.pending_key(cand.url)
        if not key or key in queued_keys:
            continue
        queued_keys.add(key)
        if key in catalogue_keys:
            skipped_dup += 1
            continue
        prev = pending_items.get(key)
        if prev and store.should_skip_pending(prev, today):
            skipped_pending += 1
            continue
        queue.append(cand)
    log(f"queue: {len(queue)} new to verify | already-listed={skipped_dup} | skipped-pending={skipped_pending}")

    new_entries: list[dict[str, Any]] = []
    planned: list[str] = []
    processed = 0
    remaining: list[str] = []
    verifier: Verifier | None = None
    deploy_ok: bool | None = None
    deploy_msg = ""
    fatal_reason = ""

    try:
        for cand in queue:
            if processed >= max_verify:
                remaining.append(cand.title)
                continue
            key = store.pending_key(cand.url)
            if key in catalogue_keys:
                log(f"skip {cand.title[:60]} ({cand.source}): already listed")
                continue
            processed += 1
            label = f"[{processed}/{min(len(queue), max_verify)}] {cand.title[:60]} ({cand.source})"
            models, model_error = resolve_models(cand.models, cand.model_label)
            gate = host_gate(cand.url)
            reason = None
            if gate:
                reason = gate[1]
            elif model_error:
                reason = model_error
            elif not cand.url or not re.match(r"^https?://", cand.url, re.I):
                reason = "invalid-url"
            elif not is_public_http_url(cand.url):
                reason = "url-unresolved-or-private"
            if reason:
                rec = store.record_pending(pending_work, cand, reason, today_iso=today_iso, models=models)
                log(f"{label} -> pending ({rec['reason']})")
                continue

            if verifier is None:
                verifier = Verifier()
                verifier.__enter__()
            result = verifier.verify(cand, settle_ms=max(200, int(args.settle_ms)))
            if not result.ok:
                rec = store.record_pending(pending_work, cand, result.reason, today_iso=today_iso, models=models)
                log(f"{label} -> pending ({rec['reason']})")
                continue

            # Passed every check -> build a catalogue entry.
            gid = store.make_unique_id(cand.title, existing_ids, slug_hint(cand))
            existing_ids.add(gid)
            entry = build_game_entry(
                cand,
                gid,
                models,
                today_label=today_label,
                today_iso=today_iso,
                url=result.final_url or cand.url,
            )
            entry["verification"] = {
                "checkedAt": entry["verifiedAt"],
                "status": result.status,
                "canvas": result.evidence.get("canvas"),
                "image": result.evidence.get("image"),
            }
            if args.dry_run:
                planned.append(f"{gid} | {entry['title']} | {entry['model']} | {entry['url']}")
                log(f"{label} -> WOULD ADD as '{gid}' ({entry['model']}, chapter={entry['chapter']})")
                continue
            if not result.screenshot:
                rec = store.record_pending(pending_work, cand, "screenshot-missing", today_iso=today_iso, models=models)
                log(f"{label} -> pending (screenshot-missing)")
                continue
            thumbs = root / "thumbs"
            thumbs.mkdir(parents=True, exist_ok=True)
            tmp = thumbs / f"{gid}.webp.tmp"
            tmp.write_bytes(result.screenshot)
            os.replace(tmp, thumbs / f"{gid}.webp")
            auto_work.setdefault("items", []).insert(0, entry)
            auto_work["updatedAt"] = iso_now()
            catalogue_keys.add(key)
            catalogue_keys.update(store.catalogue_url_keys({}, [entry]))
            new_entries.append(
                {
                    "id": gid,
                    "title": entry["title"],
                    "url": entry["url"],
                    "model": entry["model"],
                    "chapter": entry["chapter"],
                    "stylised": entry["stylised"],
                    "source": cand.source,
                    "listing": cand.listing,
                }
            )
            log(f"{label} -> ADDED as '{gid}' ({entry['model']}, chapter={entry['chapter']})")
        # end candidates
    except Exception as exc:  # browser launch failure or unexpected verifier error
        fatal_reason = f"{type(exc).__name__}: {str(exc)[:200]}"
        log(f"FATAL: {fatal_reason}")
    finally:
        if verifier is not None:
            try:
                verifier.__exit__(None, None, None)
            except Exception:
                pass

    if fatal_reason:
        return 2

    pending_work["updatedAt"] = iso_now()

    # ---------------------------------------------------------------- persist + merge + deploy
    pending_reasons = Counter(reason_group(r.get("reason")) for r in pending_items.values())
    summary: dict[str, Any] = {
        "startedAt": started_iso,
        "finishedAt": None,
        "date": today_iso,
        "dryRun": bool(args.dry_run),
        "sources": sources,
        "sourceStats": collected.stats,
        "sourceErrors": collected.errors,
        "candidatesDiscovered": len(collected.candidates),
        "queue": len(queue),
        "skippedDuplicates": skipped_dup,
        "skippedPending": skipped_pending,
        "processed": processed,
        "remainingUnprocessed": len(remaining),
        "addedCount": len(new_entries) if not args.dry_run else 0,
        "plannedAdditions": planned if args.dry_run else [],
        "added": new_entries,
        "pendingTotal": len(pending_items),
        "pendingReasons": dict(pending_reasons.most_common()),
        "deployAttempted": False,
        "deployOk": None,
        "deployMessage": "",
    }

    if not args.dry_run:
        seen_work = store.prune_seen(seen_work, today)
        seen_work["updatedAt"] = iso_now()

        if new_entries:
            merged = store.merge_auto_games(
                site, auto_work.get("items", []), updated_label=today_label, updated_iso=today_iso
            )
            store.write_site_files(merged, root)
            store.refresh_index_file(merged, root)
            log(
                f"catalogue merged: +{len(new_entries)} game(s) -> "
                f"playable={merged['meta']['stats']['playable']} realistic={merged['meta']['stats']['realistic']} "
                f"previews={merged['meta']['stats']['previews']}"
            )
        store.save_state(
            root,
            auto=auto_work,
            pending=pending_work,
            seen=seen_work,
            deploy_pending=deploy_state,
        )
        store.write_pending_markdown(pending_work, root)

        if args.deploy and (new_entries or deploy_state.get("pending")):
            if new_entries:
                deploy_state = {"pending": True, "since": iso_now(), "added": len(new_entries)}
                store.save_state(root, deploy_pending=deploy_state)
            log("deploying to Netlify...")
            ok, message = deploy_site(root, os.environ.copy())
            deploy_ok = ok
            deploy_msg = message
            summary["deployAttempted"] = True
            summary["deployOk"] = ok
            summary["deployMessage"] = message
            if ok:
                deploy_state = {"pending": False, "since": None, "added": 0, "lastDeployedAt": iso_now()}
                store.save_state(root, deploy_pending=deploy_state)
                log("deploy ok: " + message)
            else:
                deploy_state = deploy_state if deploy_state.get("pending") else {"pending": True, "since": iso_now(), "added": 0}
                store.save_state(root, deploy_pending=deploy_state)
                log("DEPLOY FAILED: " + message)
        elif new_entries:
            if os.environ.get("PROMPTED_PAGES_DEPLOY") == "1":
                log("site deploy is handled by the workflow's GitHub Pages deploy job")
            else:
                # Local-only run: remember that the merged catalogue is not live yet so
                # the next `--deploy` run publishes it even if that run adds nothing new.
                deploy_state = {
                    "pending": True,
                    "since": deploy_state.get("since") or iso_now(),
                    "added": int(deploy_state.get("added") or 0) + len(new_entries),
                }
                store.save_state(root, deploy_pending=deploy_state)
                log("not deploying (run with --deploy to publish); flagged for the next --deploy run")

    summary["finishedAt"] = iso_now()
    summary["durationSec"] = round(time.time() - started, 1)
    if not args.dry_run:
        store.save_json(root / "updater" / "state" / "last_run.json", summary)

    log(
        "summary: "
        f"processed={processed} added={len(new_entries)} planned={len(planned)} "
        f"pendingTotal={len(pending_items)} remaining={len(remaining)} "
        f"pendingTop={dict(pending_reasons.most_common(6))} duration={summary['durationSec']}s"
    )
    if args.dry_run and planned:
        log("would add:")
        for line in planned:
            log("  " + line)
    if deploy_ok is False:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

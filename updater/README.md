# Prompted auto-updater

Finds newly published AI-made browser games, checks them in a real headless browser, and adds the ones that pass straight to the live catalogue. Runs daily in GitHub Actions; nothing needs to be running on your PC.

## What gets published

A find goes live only when **all** of these are true:

1. **Explicit model credit** from the source (e.g. `Claude Opus 5.6`, `GPT-6.3 Astra`). Unknown or missing model credits are rejected.
2. **Public HTTPS play link** from a curated gallery (BeatAPI, awesome-opus-5.6, AgentPlugins). Sign-in gates such as `claude.ai`, `aistudio.google.com`, ChatGPT share links, and Roblox are never published.
3. **Live in headless Chromium**: HTTP 2xx, stays on a public HTTPS URL, no login/CAPTCHA/error wall, a visible `<canvas>` at least 320×180, and the page mentions the game title.
4. **Fresh preview**: an 800×500 WebP screenshot captured by the updater that is not a blank or single-colour frame.
5. Not already in the catalogue or already waiting in the pending list.

Everything else goes to `updater/state/pending.json` (human-readable summary in `updater/PENDING.md`) with the reason, and is **not** published. Permanent failures (sign-in gates, repo/social links) are not retried; transient ones (timeout, 403, no canvas yet, blank frame) are retried after 14 days, up to 3 attempts.

## Sources

| Key | What it reads | Attribution |
|---|---|---|
| `beatapi` | `BeatAPI/awesome-ai-games` → `data/games.json`, `playable: true` only | `modelLabel` field |
| `awesome-opus` | `fengyiqicoder/awesome-opus-5.6` → `all/games.md` and `all/3d-worlds.md` | the list's stated model (Claude Opus 5.6) |
| `agentplugins` | `agentplugins.pro/ai-games/` model galleries → entries with `data-has-play` → external Play link | "Made with" chips on the entry page (AI model; tech chips like Three.js are ignored) |

AgentPlugins detail pages are fetched once per entry (tracked in `state/seen.json`, capped by `--agentplugins-cap`), so daily runs only look at new entries. If one source fails, the run continues with the others; if every source fails the run exits non-zero.

## Files

- `updater/common.py` — text/URL normalisation, model extraction, topic and stylised heuristics, public-URL guard.
- `updater/sources.py` — the three collectors and their parsers.
- `updater/verify.py` — Playwright verification, screenshot quality checks, catalogue-entry builder.
- `updater/store.py` — state files, pending rules, idempotent merge into `data/site.json` / `data/site.js`, `index.html` count/date refresh.
- `updater/run.py` — CLI orchestrator.
- `updater/state/auto_games.json` — published auto-added entries (source of truth; replayed on every merge).
- `updater/state/pending.json`, `updater/PENDING.md` — not-published finds and reasons.
- `updater/state/seen.json` — AgentPlugins entries already inspected.
- `updater/state/deploy_pending.json` — set when auto-added games exist locally but the last Netlify deploy failed; the next `--deploy` run retries automatically.
- `updater/state/last_run.json` — latest run summary (also shown on the Actions run page).
- `_build/deploy_netlify.py` — existing Netlify REST deploy script, now reading `NETLIFY_AUTH_TOKEN` / `NETLIFY_SITE_ID`.

`thumbs/<id>.webp` files for auto-added games are written next to the original previews and deployed with the site.

## Run locally

```powershell
cd "D:\OPENCODE PROJECT V2\prompted"
python -m unittest discover -s tests -v
python -m updater.run --dry-run --max 5          # test a few, write nothing
python -m updater.run --max 10                   # update local files, no deploy
python -m updater.run --deploy --max 10          # verify and publish if something new passed
```

Options: `--max N` (default 36 or `PROMPTED_MAX_VERIFY`), `--sources beatapi,awesome-opus,agentplugins`, `--date YYYY-MM-DD`, `--agentplugins-cap N`, `--settle-ms N`. Exit codes: `0` success, `1` deploy failed (state is kept and the next `--deploy` run retries), `2` fatal (all sources failed or browser unavailable).

Locally the deploy script uses the token stored by `netlify login` (or `NETLIFY_AUTH_TOKEN` if set); in CI only the env var is used. Chromium: locally system Chrome (`channel="chrome"`) with a bundled-Playwright fallback; in CI the Playwright Chromium installed by the workflow.

## Enable the daily cloud run (one-time setup)

The workflow is `.github/workflows/update.yml` (daily 06:17 UTC + manual **Run workflow**). To switch it on:

1. Create an empty GitHub repository and push the contents of this `prompted/` folder to it (the folder is the repo root, so `.github/` sits at the top level).
2. Create a Netlify personal access token (Netlify → User settings → Applications → Personal access tokens).
3. In the GitHub repo: **Settings → Secrets and variables → Actions → New repository secret**, name `NETLIFY_AUTH_TOKEN`, value = the Netlify token. Never commit the token.
4. Optional: add a repository **variable** `NETLIFY_SITE_ID` to override the site id recorded in `_build/deploy_state.json` (`prompted-worlds`, id `2126a73f-eddd-45aa-ac02-71709f996008`).
5. Open **Actions → Update catalogue → Run workflow** once to check the setup. Later runs are automatic.

The workflow has `contents: write` so it can commit new games, screenshots, state and `_build/deploy_state.json`, and it uses `concurrency` so two runs never race. It only triggers on `schedule` and `workflow_dispatch` — never on pull requests or untrusted input. If the deploy step fails, the verified additions are still committed and `deploy_pending.json` makes the next run retry the deploy.

The first runs are a catch-up: the sources already list more than 150 candidates that are not in the original report (mostly older BeatAPI and awesome-opus entries). At the default 36 verifications per run it takes several daily runs to work through them; you can start a manual run with `max_verify` 50–60 if you want to catch up faster.

## Notes and limits

- The verifier checks that a game loads, renders a canvas, is about the right title and yields a usable screenshot. It is not a playtest; games can still be boring, buggy, keyboard-only or heavy on WebGL.
- Topic (`driving`, `cities`, `scenes`, `flight`, `water`, `shooters`, `sports`) and the stylised flag are keyword heuristics. Frontier families (GPT, Claude, numbered Gemini) go in topic chapters, other labs in `othermodels`, anything stylised in `stylised`.
- Likes and creator are the gallery's recorded snapshot at discovery time, not live counts. BeatAPI's `BeatAPI Arcade` self-hosted builds show no likes.
- Auto-added entries have no `featuredRank`, so the original curated picks stay first and new finds appear after them (newest first) in the curated sort.
- Server-rendered counts, meta descriptions and "updated" timestamps in `index.html` are refreshed on every merge; `app.js` also fills live counts from `data/site.js`.

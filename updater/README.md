# Prompted auto-updater

Finds newly published AI-made browser games, checks them in a real headless browser, and adds the ones that pass straight to the live catalogue. Runs daily in GitHub Actions, which then deploys the site to GitHub Pages (https://cs9104401-coder.github.io/prompted-worlds/); nothing needs to be running on your PC.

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
- `updater/state/deploy_pending.json` — legacy Netlify retry flag used only by `--deploy`; CI leaves it alone (`PROMPTED_PAGES_DEPLOY=1`) because the workflow's deploy job publishes every successful run from `main`.
- `updater/state/last_run.json` — latest run summary (also shown on the Actions run page).
- `_build/stage_pages.py` — stages only the public site files into `_site/` for the GitHub Pages artifact (the workflow's deploy job runs it).
- `_build/deploy_netlify.py` — legacy Netlify REST deploy script (optional local fallback; CI no longer uses it).

`thumbs/<id>.webp` files for auto-added games are written next to the original previews and deployed with the site.

## Run locally

```powershell
cd "D:\OPENCODE PROJECT V2\prompted website"
python -m unittest discover -s tests -v
python -m updater.run --dry-run --max 5          # test a few, write nothing
python -m updater.run --max 10                   # update local files, no deploy
python _build/stage_pages.py                     # build _site/ for GitHub Pages locally
python -m updater.run --deploy --max 10          # legacy: verify and deploy to Netlify if something new passed
```

Options: `--max N` (default 36 or `PROMPTED_MAX_VERIFY`), `--sources beatapi,awesome-opus,agentplugins`, `--date YYYY-MM-DD`, `--agentplugins-cap N`, `--settle-ms N`. Exit codes: `0` success, `1` legacy Netlify deploy failed (state is kept and the next `--deploy` run retries), `2` fatal (all sources failed or browser unavailable).

In CI the updater runs without `--deploy` and with `PROMPTED_PAGES_DEPLOY=1`; the workflow's deploy job then stages `main` with `_build/stage_pages.py` and publishes it to GitHub Pages. The legacy Netlify script uses the token stored by `netlify login` (or `NETLIFY_AUTH_TOKEN` if set) and is not called by CI. Chromium: locally system Chrome (`channel="chrome"`) with a bundled-Playwright fallback; in CI the Playwright Chromium installed by the workflow.

## Daily cloud run (GitHub Pages)

The workflow is `.github/workflows/update.yml` (daily 06:17 UTC, manual **Run workflow**, and deploy-only runs on pushes to `main` that touch public site files).

1. Push this folder to a GitHub repository (the folder is the repo root, so `.github/` sits at the top level).
2. Enable Pages: **Settings → Pages → Build and deployment → Source = GitHub Actions**. No Netlify token or other secret is needed.
3. Open **Actions → Update catalogue → Run workflow** once to check the setup. Later runs are automatic.

The `update` job has `contents: write` so it can commit new games, screenshots and state; the `deploy` job has `pages: write` and `id-token: write`, checks out the latest `main` (including the commit just pushed by the update job) and deploys it with `actions/deploy-pages`. Workflow `concurrency` keeps two runs from racing. It only triggers on `schedule`, `workflow_dispatch` and pushes to `main` — never on pull requests or untrusted input. If the updater fails, the deploy job is skipped; if only the deploy fails, the verified additions stay committed and the next run (or a push) deploys the latest `main`.

The first runs are a catch-up: the sources already list more than 150 candidates that are not in the original report (mostly older BeatAPI and awesome-opus entries). At the default 36 verifications per run it takes several daily runs to work through them; you can start a manual run with `max_verify` 50–60 if you want to catch up faster.

## Notes and limits

- The verifier checks that a game loads, renders a canvas, is about the right title and yields a usable screenshot. It is not a playtest; games can still be boring, buggy, keyboard-only or heavy on WebGL.
- Topic (`driving`, `cities`, `scenes`, `flight`, `water`, `shooters`, `sports`) and the stylised flag are keyword heuristics. Frontier families (GPT, Claude, numbered Gemini) go in topic chapters, other labs in `othermodels`, anything stylised in `stylised`.
- Likes and creator are the gallery's recorded snapshot at discovery time, not live counts. BeatAPI's `BeatAPI Arcade` self-hosted builds show no likes.
- Auto-added entries have no `featuredRank`, so the original curated picks stay first and new finds appear after them (newest first) in the curated sort.
- When a source-listed URL (for example `http://…` or a `*.pages.dev` alias) redirects to a different final play URL, the entry also stores `listedUrl`. The queue treats both URLs as already listed, so the same find is not re-verified and re-added under a new id on later runs.
- Server-rendered counts, meta descriptions and "updated" timestamps in `index.html` are refreshed on every merge; `app.js` also fills live counts from `data/site.js`.

# Prompted

A verified field guide to AI-made browser games and 3D worlds you can open right now: live previews, model credits, creators, likes and direct play links.

**Live site:** https://cs9104401-coder.github.io/prompted-worlds/

- `index.html`, `styles.css`, `app.js`, `data/site.js`, `thumbs/`, `assets/` — the static site (no build step, deployed to GitHub Pages by GitHub Actions). The only third-party runtime request is the small public visitor counter on public HTTP(S) pages: Abacus API, once per browser (localStorage flag), no cookies or referrer; localhost/file previews skip it. The optional Support dialog shows `assets/support-upi-qr.png` and never handles payment details.
- `report.html` — the original research report rendered as a page.
- `updater/` — automatic discovery + verification + publishing pipeline, with its own [README](updater/README.md).
- `.github/workflows/update.yml` — daily GitHub Actions workflow (tests → discover → verify → commit → stage → deploy to GitHub Pages). Pushes to `main` that touch public site files run only the deploy job.
- `_build/stage_pages.py` — stages the public site files into `_site/` for the GitHub Pages artifact.
- `_build/deploy_netlify.py`, `_build/deploy_state.json`, `_headers` — legacy Netlify deploy script, state and headers for the old https://prompted-worlds.netlify.app host (deploys there are blocked by Netlify account credits; the workflow no longer calls it). GitHub Pages ignores `_headers`, so the CSP is also carried by a meta tag in `index.html` and `report.html`.
- `_build/` otherwise holds original one-off build/QA scripts; not all of it is tracked (see `.gitignore`).

## Local preview

```powershell
python -m http.server 8765 --bind 127.0.0.1
# open http://127.0.0.1:8765/
```

## Build the GitHub Pages artifact locally

```powershell
python _build/stage_pages.py
# output is written to _site/ (ignored by git)
```

## Tests

```powershell
python -m unittest discover -s tests -v
```

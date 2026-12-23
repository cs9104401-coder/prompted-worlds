# Prompted

A verified field guide to AI-made browser games and 3D worlds you can open right now: live previews, model credits, creators, likes and direct play links.

- `index.html`, `styles.css`, `app.js`, `data/site.js`, `thumbs/`, `assets/` — the static site (no build step, deployed on Netlify as **https://prompted-worlds.netlify.app**). The only third-party runtime request is the small public visitor counter on public HTTP(S) pages: Abacus API, once per browser (localStorage flag), no cookies or referrer; localhost/file previews skip it. The optional Support dialog shows `assets/support-upi-qr.png` and never handles payment details.
- `report.html` — the original research report rendered as a page.
- `updater/` — automatic discovery + verification + publishing pipeline, with its own [README](updater/README.md).
- `.github/workflows/update.yml` — daily GitHub Actions run (tests → discover → verify → merge → deploy → commit).
- `_build/` — original one-off build/QA scripts and the Netlify deploy script; not all of it is tracked (see `.gitignore`).

## Local preview

```powershell
python -m http.server 8765 --bind 127.0.0.1
# open http://127.0.0.1:8765/
```

## Tests

```powershell
python -m unittest discover -s tests -v
```

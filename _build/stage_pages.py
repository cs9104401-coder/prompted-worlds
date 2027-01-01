"""Stage the public Prompted site files for the GitHub Pages artifact.

Only what the public site needs is copied (no updater state, tests, _build
scratch or data/site.json). GitHub Pages ignores Netlify's `_headers`; the CSP
is carried by meta tags in the public HTML instead.

Usage: python _build/stage_pages.py [dest]   (default: _site inside the repo)
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PUBLIC_FILES = ["index.html", "styles.css", "app.js", "report.html"]
PUBLIC_DIRS = ["thumbs", "assets"]
DATA_FILES = ["site.js"]


def stage(dest: Path, root: Path = ROOT) -> list[tuple[Path, str]]:
    dest = dest.resolve()
    root = root.resolve()
    if dest == root or dest in root.parents or dest == Path(dest.anchor) or dest == Path.home().resolve():
        raise SystemExit(f"Refusing to use {dest} as a staging directory")
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)

    items: list[tuple[Path, str]] = []
    for name in PUBLIC_FILES:
        src = root / name
        if not src.is_file():
            raise SystemExit(f"Missing public file: {src}")
        shutil.copy2(src, dest / name)
        items.append((src, name))
    for name in DATA_FILES:
        src = root / "data" / name
        if not src.is_file():
            raise SystemExit(f"Missing public data file: {src}")
        (dest / "data").mkdir(exist_ok=True)
        shutil.copy2(src, dest / "data" / name)
        items.append((src, f"data/{name}"))
    for name in PUBLIC_DIRS:
        src_dir = root / name
        if not src_dir.is_dir():
            raise SystemExit(f"Missing public directory: {src_dir}")
        for src in sorted(src_dir.rglob("*")):
            if src.is_file():
                rel = src.relative_to(root).as_posix()
                out = dest / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, out)
                items.append((src, rel))
    (dest / ".nojekyll").write_text("", encoding="utf-8")
    return items


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) > 1:
        raise SystemExit("usage: python _build/stage_pages.py [dest]")
    dest = Path(args[0]) if args else ROOT / "_site"
    if not dest.is_absolute():
        dest = ROOT / dest
    items = stage(dest)
    total = sum(src.stat().st_size for src, _ in items)
    print(f"staged {len(items)} files, {total / 1e6:.2f} MB -> {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
STAGE_SCRIPT = ROOT / "_build" / "stage_pages.py"
WORKFLOW = ROOT / ".github" / "workflows" / "update.yml"


def csp_directives(value: str) -> dict[str, list[str]]:
    directives = {}
    for part in value.split(";"):
        tokens = part.strip().split()
        if tokens:
            directives[tokens[0]] = tokens[1:]
    return directives


class GitHubPagesStagingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name) / "site"
        proc = subprocess.run(
            [sys.executable, str(STAGE_SCRIPT), str(cls.out)],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        if proc.returncode != 0:
            raise AssertionError(f"stage_pages failed ({proc.returncode}): {proc.stdout}\n{proc.stderr}")
        cls.site = json.loads((ROOT / "data" / "site.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_copies_only_public_site_files(self):
        for rel in [
            "index.html",
            "styles.css",
            "app.js",
            "report.html",
            "data/site.js",
            "assets/fonts.css",
            "assets/support-upi-qr.png",
            "assets/fonts/anton-latin.woff2",
            ".nojekyll",
        ]:
            self.assertTrue((self.out / rel).is_file(), f"missing staged file: {rel}")
        for rel in [
            "updater",
            "tests",
            "_build",
            ".github",
            "data/site.json",
            "_headers",
            "_site",
            "README.md",
            "PROGRESS.md",
            "report.md",
        ]:
            self.assertFalse((self.out / rel).exists(), f"internal path leaked into artifact: {rel}")

    def test_every_catalogue_preview_is_staged(self):
        files = [g["preview"]["file"] for g in self.site["games"]]
        self.assertGreater(len(files), 300)
        missing = [f for f in files if not (self.out / f).is_file()]
        self.assertEqual(missing, [])
        self.assertFalse(any(f.startswith("/") or "://" in f for f in files))

    def test_pages_html_uses_relative_links_and_meta_csp(self):
        for name in ["index.html", "report.html"]:
            html = (self.out / name).read_text(encoding="utf-8")
            self.assertNotRegex(html, r'''(?:href|src)=["']/(?!/)''', f"root-absolute URL would break under /prompted-worlds/: {name}")
            match = re.search(
                r'<meta http-equiv="Content-Security-Policy" content="([^"]+)">', html
            )
            self.assertIsNotNone(match, f"missing meta CSP in {name}")
            directives = csp_directives(match.group(1))
            self.assertEqual(directives["default-src"], ["'none'"])
            self.assertEqual(directives["connect-src"], ["'self'", "https://abacus.jasoncameron.dev"])
            self.assertEqual(directives["img-src"], ["'self'", "data:"])
            self.assertNotIn("frame-ancestors", directives)
            self.assertNotIn("'unsafe-eval'", directives["script-src"])
        index_html = (self.out / "index.html").read_text(encoding="utf-8")
        report_html = (self.out / "report.html").read_text(encoding="utf-8")
        self.assertIn('href="report.html"', index_html)
        self.assertIn('href="index.html"', report_html)

    def test_meta_csp_matches_netlify_headers_except_meta_unsupported_directives(self):
        headers = (ROOT / "_headers").read_text(encoding="utf-8")
        header_csp = next(line for line in headers.splitlines() if line.strip().startswith("Content-Security-Policy:"))
        header_directives = csp_directives(header_csp.split(":", 1)[1])
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        meta = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]+)">', html).group(1)
        meta_directives = csp_directives(meta)
        for key in ["default-src", "script-src", "style-src", "img-src", "font-src", "connect-src", "frame-src", "base-uri", "object-src"]:
            self.assertEqual(meta_directives.get(key), header_directives.get(key), key)
        # frame-ancestors and the Netlify badge form target are not supported / not needed on Pages.
        self.assertNotIn("frame-ancestors", meta_directives)
        self.assertEqual(meta_directives["form-action"], ["'self'"])


class PagesWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.workflow = WORKFLOW.read_text(encoding="utf-8")

    def test_workflow_deploys_to_github_pages(self):
        for expected in [
            "actions/configure-pages@v6",
            "actions/upload-pages-artifact@v5",
            "actions/deploy-pages@v5",
            "python _build/stage_pages.py _site",
            "name: github-pages",
            "pages: write",
            "id-token: write",
            "contents: write",
            "PROMPTED_PAGES_DEPLOY: \"1\"",
            "python -m updater.run\n",
            "ref: main",
        ]:
            self.assertIn(expected, self.workflow)
        self.assertNotIn("--deploy", self.workflow)
        self.assertNotIn("NETLIFY_AUTH_TOKEN", self.workflow)

    def test_workflow_runs_on_schedule_dispatch_and_main_push(self):
        self.assertIn('cron: "17 6 * * *"', self.workflow)
        self.assertIn("workflow_dispatch:", self.workflow)
        self.assertIn("branches: [main]", self.workflow)
        self.assertIn('"data/site.js"', self.workflow)
        self.assertIn('"thumbs/**"', self.workflow)
        self.assertIn("if: github.event_name != 'push'", self.workflow)
        self.assertIn("needs.update.result == 'skipped'", self.workflow)


if __name__ == "__main__":
    unittest.main()

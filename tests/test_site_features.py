import hashlib
import re
import unittest
from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parent.parent
QR_FILE = ROOT / "assets" / "support-upi-qr.png"
QR_SHA256 = "0b05aec9bb88d9f729e8e43503b46cb7de370477a66d010bc70f7788b243ca63"
UPI_ID = "sd8286272@okhdfcbank"


class SupportFeatureTests(unittest.TestCase):
    def setUp(self):
        self.html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.js = (ROOT / "app.js").read_text(encoding="utf-8")
        self.css = (ROOT / "styles.css").read_text(encoding="utf-8")

    def test_support_dialog_and_triggers(self):
        self.assertEqual(self.html.count('id="supportDialog"'), 1)
        self.assertIn('<dialog class="support-dialog" id="supportDialog" aria-labelledby="supportTitle">', self.html)
        self.assertIn('id="supportTitle">Support Prompted</h2>', self.html)
        self.assertEqual(self.html.count("data-open-support"), 2)  # header and footer
        self.assertIn('id="supportBtn" type="button" data-open-support aria-haspopup="dialog" aria-controls="supportDialog"', self.html)
        self.assertIn('<button type="button" data-open-support aria-haspopup="dialog" aria-controls="supportDialog">Support this site</button>', self.html)
        self.assertIn('src="assets/support-upi-qr.png"', self.html)
        self.assertIn(f'id="supportUpi">{UPI_ID}</p>', self.html)
        self.assertIn(f'id="copyUpi" type="button" data-upi="{UPI_ID}"', self.html)
        self.assertIn(f'href="upi://pay?pa={UPI_ID}&amp;pn=Sushma"', self.html)
        qr_tag = re.search(r'<img[^>]*assets/support-upi-qr\.png[^>]*>', self.html).group(0)
        self.assertNotIn('loading="lazy"', qr_tag)
        self.assertNotIn('decoding="async"', qr_tag)
        self.assertNotIn("Check the payee name shows", self.html)
        self.assertIn("<li>Scan the QR in any UPI app, or open the link on your phone.</li>", self.html)
        self.assertIn("<li>Enter any amount you like — there is no fixed price.</li>", self.html)
        self.assertNotIn("https://", re.search(r'<dialog class="support-dialog".*?</dialog>', self.html, re.S).group(0))

    def test_support_qr_asset_is_the_approved_image(self):
        self.assertTrue(QR_FILE.is_file())
        raw = QR_FILE.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), QR_SHA256)
        with Image.open(QR_FILE) as image:
            self.assertEqual(image.format, "PNG")
            self.assertEqual(image.size, (700, 737))

    def test_support_script_wires_copy_close_and_escape(self):
        self.assertIn("document.querySelectorAll('[data-open-support]')", self.js)
        self.assertIn("navigator.clipboard && window.isSecureContext", self.js)
        self.assertIn("document.execCommand('copy')", self.js)
        self.assertIn("document.documentElement.classList.add('dialog-open')", self.js)
        self.assertIn("dialog.addEventListener('close'", self.js)
        self.assertIn("dialog.addEventListener('cancel'", self.js)
        self.assertIn("window.addEventListener('resize'", self.js)
        self.assertIn(".support-dialog", self.css)
        self.assertIn(".support-dialog::backdrop", self.css)
        self.assertIn("html.dialog-open { overflow: hidden; }", self.css)


class VisitorCounterTests(unittest.TestCase):
    def setUp(self):
        self.html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.js = (ROOT / "app.js").read_text(encoding="utf-8")
        self.css = (ROOT / "styles.css").read_text(encoding="utf-8")
        self.headers = (ROOT / "_headers").read_text(encoding="utf-8")

    def test_badge_is_hidden_until_count_loads(self):
        self.assertEqual(self.html.count('id="visitorBadge"'), 1)
        self.assertRegex(
            self.html,
            r'<p class="visitor-badge" id="visitorBadge" hidden title="Approximate visitor count, counted once per browser">',
        )
        self.assertIn('<span id="visitorCount"></span>', self.html)
        self.assertEqual(self.html.count('id="visitorCount"'), 1)
        # The origin appears only in the CSP meta tag; the badge markup must not hardcode the API.
        csp_meta = re.search(r'<meta http-equiv="Content-Security-Policy"[^>]+>', self.html).group(0)
        self.assertNotIn("abacus.jasoncameron.dev", self.html.replace(csp_meta, ""))

    def test_counter_targets_production_namespace_and_counts_once(self):
        for expected in [
            "var VISITOR_API = 'https://abacus.jasoncameron.dev';",
            "var VISITOR_NAMESPACE = 'prompted-worlds.netlify.app';",
            "var VISITOR_KEY = 'visitors';",
            "var VISITOR_STORAGE_KEY = 'prompted_visitor_counted_v1';",
            "mode: 'cors'",
            "credentials: 'omit'",
            "referrerPolicy: 'no-referrer'",
            "cache: 'no-store'",
            "result.status === 404",
            "new AbortController()",
            "VISITOR_TIMEOUT_MS = 5000",
        ]:
            self.assertIn(expected, self.js)
        self.assertIn("count.textContent = label", self.js)
        visitor_block = self.js.split("// ------------------------------------------------------------ visitor count", 1)[1].split("// ------------------------------------------------------------ boot", 1)[0]
        self.assertNotIn("innerHTML", visitor_block)
        self.assertIn("if (!visitorSiteAllowed() || typeof window.fetch !== 'function') return;", self.js)

    def test_csp_allows_only_the_counter_origin_beyond_self(self):
        csp_line = next(line for line in self.headers.splitlines() if line.strip().startswith("Content-Security-Policy:"))
        directives = {}
        for part in csp_line.split(":", 1)[1].split(";"):
            tokens = part.strip().split()
            if tokens:
                directives[tokens[0]] = tokens[1:]
        self.assertEqual(directives["default-src"], ["'none'"])
        self.assertEqual(directives["connect-src"], ["'self'", "https://abacus.jasoncameron.dev"])
        self.assertEqual(directives["img-src"], ["'self'", "data:"])
        self.assertEqual(directives["frame-ancestors"], ["'none'"])
        self.assertEqual(directives["object-src"], ["'none'"])
        self.assertEqual(directives["base-uri"], ["'none'"])
        self.assertNotIn("'unsafe-eval'", directives["script-src"])
        self.assertNotIn("*", csp_line)

    def test_badge_is_small_fixed_and_avoids_the_netlify_corner(self):
        self.assertRegex(self.css, r"\.visitor-badge \{[^}]*position: fixed;[^}]*left:")
        self.assertRegex(self.css, r"\.visitor-badge \{[^}]*font-size: 11px;")
        self.assertNotRegex(self.css, r"\.visitor-badge \{[^}]*right:")


if __name__ == "__main__":
    unittest.main()

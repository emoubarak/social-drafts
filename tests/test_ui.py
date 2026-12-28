"""Static checks on the social-drafts dashboard: neutral tokens and contrast, no native selects,
SVG icons, touch sizes, and existing controls preserved."""
import re
import unittest
from pathlib import Path

R = Path(__file__).resolve().parent.parent / "dashboard"
HTML = (R / "index.html").read_text()
CSS = (R / "style.css").read_text()
UICSS = (R / "apple-ui.css").read_text()
JS = (R / "app.js").read_text()


def toks(t):
    return {m.group(1): m.group(2).strip() for m in re.finditer(r"--([\w-]+)\s*:\s*([^;]+);", t)}


L = toks(UICSS.split(':root[data-theme="dark"]')[0])
D = toks(UICSS.split(':root[data-theme="dark"]')[1].split("@media")[0])


def lum(h):
    h = h.lstrip("#")
    r, g, b = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    def f(c):
        return c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4

    return .2126 * f(r) + .7152 * f(g) + .0722 * f(b)


def cr(a, b):
    la, lb = lum(a), lum(b)
    return (max(la, lb) + .05) / (min(la, lb) + .05)


def blend(rgba, base):
    r, g, b, a = [float(x) for x in re.findall(r"[\d.]+", rgba)[:4]]
    f = [int(base.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    return "#" + "".join(f"{round(f[i] * (1 - a) + (r, g, b)[i] * a):02x}" for i in range(3))


class UI(unittest.TestCase):
    def test_contrast(self):
        for name, t in (("light", L), ("dark", D)):
            for bg in ("bg", "card", "side"):
                for fg in ("fg", "mut"):
                    self.assertGreaterEqual(cr(t[fg], t[bg]), 4.5, f"{name} {fg} on {bg}")
            for s, b in (("ok", "okb"), ("warn", "warnb"), ("bad", "badb"), ("run", "runb")):
                self.assertGreaterEqual(cr(t[s], blend(t[b], t["card"])), 4.5, f"{name} {s}")
            self.assertGreaterEqual(cr(t["action-ink"], t["action"]), 7)
            self.assertGreaterEqual(cr(t["acc"], t["card"]), 4.5)

    def test_tokens_text_glyphs(self):
        for line in (UICSS + "\n" + CSS).splitlines():
            s = line.strip()
            if not s or s.startswith(("/*", "*")) or s.startswith("--") or re.match(r"^--[\w-]+\s*:", s):
                continue
            if "color-mix" in line:
                continue
            code = re.sub(r"/\*.*?\*/", "", line)
            self.assertIsNone(re.search(r"(#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\()", code), line)
        for m in re.finditer(r"font(?:-size)?\s*:\s*[^;}]*?(\d+(?:\.\d+)?)px", UICSS + CSS):
            self.assertGreaterEqual(float(m.group(1)), 12)
        for text in (HTML, CSS, UICSS, JS):
            self.assertNotIn("—", text)
            self.assertNotIn(" · ", text)
        for ch in "✕‹›▶→✓":
            self.assertNotIn(ch, HTML + JS + CSS)
        self.assertNotIn("uppercase", UICSS + CSS)
        self.assertNotIn("font-weight:700", (UICSS + CSS).replace(" ", ""))
        self.assertIn("stroke-width:1.6", UICSS)

    def test_controls_and_preserved(self):
        self.assertNotIn("<select", HTML.lower())
        self.assertIn('data-pickf="${f}"', JS)
        self.assertIn("filter-f", JS)
        for need in ("role=\"combobox\"", "aria-haspopup=\"listbox\"", "aria-expanded=\"false\"", "class=\"pick-opt\"",
                     "role=\"option\"", "ArrowDown", "ArrowUp", "Escape", "min-height:44px"):
            self.assertIn(need, JS if need != "min-height:44px" else CSS + UICSS)
        for i in ("nav", "main", "review", "refresh", "checked"):
            self.assertIn(f'id="{i}"', HTML)
        for need in ("/api/social", "vueHome", "vueProjects", "vueProject", "vueAccounts", "vueAccount", "vuePosts",
                     "alertsBlock", "accountsTable", "postList", "postCard", "syncFilterPicks", "in-hub"):
            self.assertIn(need, JS + HTML + CSS)
        self.assertIn("prefers-reduced-motion", UICSS + CSS)
        self.assertIn("Retry", JS + HTML)


if __name__ == "__main__":
    unittest.main()

"""Carousel PDF and post image, rendered with headless Chrome/Chromium and pdftoppm."""
import os, shutil, subprocess, tempfile
from pathlib import Path

import common

COLORS = {"background": "#FAF8F4", "accent": "#2F5D8C", "text": "#1C1F24", "muted": "#5A616B",
          "light": "#E3ECF5", "pale": "#9DB6D1", "grey": "#8C929B"}


def browser() -> str | None:
    named = os.environ.get("CHROME")
    for name in ([named] if named else ["google-chrome", "chromium", "chromium-browser"]):
        if shutil.which(name):
            return shutil.which(name)
    return None


def missing_tools() -> list[str]:
    return ([] if browser() else ["Chrome or Chromium"]) + ([] if shutil.which("pdftoppm") else ["pdftoppm"])


def esc(value) -> str:
    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def html(cfg: dict, slides: list[dict], font: str, logo: str) -> str:
    k = {**COLORS, **cfg.get("colors", {})}
    pages = []
    for i, s in enumerate(slides, 1):
        kind = s.get("type")
        kicker = f'<div class="kick">{esc(s["kicker"])}</div>' if s.get("kicker") else ""
        if kind == "cover":
            body = f'{kicker}<h1>{esc(s["title"])}</h1><div class="swipe">Swipe →</div>'
        elif kind == "point":
            body = (f'<div class="num">{esc(s.get("number", ""))}<span>/{esc(s.get("total", ""))}</span></div>'
                    f'<h2>{esc(s["title"])}</h2><p>{esc(s.get("text", ""))}</p>')
        else:
            body = f'{kicker}<h2>{esc(s["title"])}</h2><p>{esc(s.get("text", ""))}</p>'
        mark = f'<img src="{logo}" alt="">' if logo else f'<b>{esc(cfg["name"][:1])}</b>'
        page = f"{i}/{len(slides)}" if len(slides) > 1 else ""
        pages.append(f'<section class="slide{" full" if kind in ("cover", "end") else ""}">{body}<footer>{mark}'
                     f'<span>{esc(cfg.get("site", ""))}</span><span class="pg">{page}</span></footer></section>')
    face = f"@font-face{{font-family:Brand;src:url({font})}}" if font else ""
    css = face + f"""
@page{{size:1080px 1350px;margin:0}}*{{box-sizing:border-box;margin:0}}
body{{font-family:Brand,system-ui,sans-serif;color:{k['text']};-webkit-print-color-adjust:exact;print-color-adjust:exact}}
.slide{{width:1080px;height:1350px;padding:110px 96px 200px;position:relative;background:{k['background']};page-break-after:always;display:flex;flex-direction:column;justify-content:center;overflow:hidden}}
.full{{background:{k['accent']};color:{k['background']}}}
.kick{{font-size:34px;font-weight:600;text-transform:uppercase;color:{k['accent']};margin-bottom:48px}}
.full .kick,.full .swipe,.full footer{{color:{k['light']}}}
h1{{font-size:100px;line-height:1.05;font-weight:800}}h2{{font-size:74px;line-height:1.1;font-weight:800}}
p{{font-size:42px;line-height:1.35;margin-top:56px;color:{k['muted']};max-width:860px}}.full p{{color:{k['background']}}}
.num{{font-size:200px;font-weight:800;color:{k['accent']};line-height:1;margin-bottom:40px}}.num span{{font-size:70px;color:{k['pale']}}}
.swipe{{margin-top:80px;font-size:38px;font-weight:600}}
footer{{position:absolute;left:96px;right:96px;bottom:80px;display:flex;align-items:center;gap:20px;font-size:30px;font-weight:600;color:{k['grey']}}}
footer img{{height:52px}}footer b{{width:52px;height:52px;border-radius:12px;background:{k['light']};color:{k['accent']};display:grid;place-items:center}}
.pg{{margin-left:auto}}"""
    return (f'<!doctype html><html lang="{esc(cfg.get("language_code", "en"))}"><meta charset="utf-8">'
            f'<style>{css}</style><body>{"".join(pages)}</body></html>')


def pdf(cfg: dict, slides: list[dict], out: Path) -> None:
    if not browser():
        raise common.Refused("Chrome or Chromium not found (set CHROME to the executable)")
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        names = {}
        for key in ("font", "logo"):   # both optional
            if cfg.get(key):
                src = common.path_of(cfg, cfg[key])
                names[key] = key + src.suffix
                shutil.copy(src, tmp / names[key])
        (tmp / "slides.html").write_text(html(cfg, slides, names.get("font", ""), names.get("logo", "")))
        subprocess.run([browser(), "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                        f"--print-to-pdf={out.resolve()}", (tmp / "slides.html").as_uri()],
                       capture_output=True, timeout=120, check=True)


def jpeg(source: Path, out: Path) -> None:
    """First page of a PDF as a JPEG."""
    subprocess.run(["pdftoppm", "-r", "96", "-f", "1", "-l", "1", "-jpeg", "-jpegopt", "quality=92", "-singlefile",
                    str(source), str(out.with_suffix(""))], check=True)


def media(cfg: dict, batch: dict, folder: Path) -> dict:
    """Renders the media of a week. Returns {format: [file names]}."""
    folder.mkdir(parents=True, exist_ok=True)
    files = {}
    if "carousel" in batch:
        pdf(cfg, batch["carousel"]["slides"], folder / "carousel.pdf")
        jpeg(folder / "carousel.pdf", folder / "carousel-cover.jpg")
        files["carousel"] = ["carousel.pdf", "carousel-cover.jpg"]
    if "text" in batch:
        visual = batch["text"].get("visual")
        files["text"] = []
        if visual:
            with tempfile.TemporaryDirectory() as d:
                pdf(cfg, [{**visual, "type": "end"}], Path(d, "v.pdf"))
                jpeg(Path(d, "v.pdf"), folder / "image.jpg")
            files["text"] = ["image.jpg"]
    return files

"""Carousel PDF and post image, rendered with headless Chrome/Chromium and pdftoppm."""
import base64, mimetypes, os, re, shutil, subprocess, tempfile
from pathlib import Path

import common

SWIPE = {"en": "Swipe →", "fr": "Faites défiler →"}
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
    value = re.sub(r" ([:;?!»])", "\u00a0\\1", str(value)).replace("« ", "«\u00a0")   # French punctuation stays on its line
    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def sniff_mime(src: Path) -> str | None:
    """The image type from the file's own bytes, not its name (generated images are often JPEG under a .png name)."""
    with open(src, "rb") as f:
        head = f.read(16)
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    return None


def bg_data(cfg: dict, key: str) -> str:
    """The data URI of an image of the account, for a slide background."""
    entry = cfg.get("images", {}).get(key)
    if not entry:
        raise common.Refused(f"{cfg['id']}: unknown image {key!r}")
    src = common.path_of(cfg, entry["file"])
    if not src.is_file():
        raise common.Refused(f"{cfg['id']}: image file not found: {src}")
    mime = sniff_mime(src) or mimetypes.guess_type(src.name)[0] or "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(src.read_bytes()).decode()


def html(cfg: dict, slides: list[dict], font: str, logo: str) -> str:
    k = {**COLORS, **cfg.get("colors", {})}
    pages = []
    for i, s in enumerate(slides, 1):
        kind = s.get("type")
        photo = bool(s.get("image"))
        kicker = f'<div class="kick">{esc(s["kicker"])}</div>' if s.get("kicker") else ""
        if kind == "cover":
            swipe = "" if photo else (f'<div class="swipe">'
                                      f'{esc(cfg.get("swipe_label") or SWIPE.get(cfg.get("language_code", "en"), "→"))}</div>')
            body = f'{kicker}<h1>{esc(s["title"])}</h1>{swipe}'
        elif kind == "point":
            body = (f'<div class="num">{esc(s.get("number", ""))}<span>/{esc(s.get("total", ""))}</span></div>'
                    f'<h2>{esc(s["title"])}</h2><p>{esc(s.get("text", ""))}</p>')
        else:
            body = f'{kicker}<h2>{esc(s["title"])}</h2><p>{esc(s.get("text", ""))}</p>'
        mark = f'<img src="{logo}" alt="">' if logo else f'<b>{esc(cfg["name"][:1])}</b>'
        page = f"{i}/{len(slides)}" if len(slides) > 1 else ""
        classes = "slide" + (" photo" if photo else " full" if kind in ("cover", "end") else "")
        style = f' style="background-image:url({bg_data(cfg, s["image"])})"' if photo else ""
        pages.append(f'<section class="{classes}"{style}>{body}<footer>{mark}'
                     f'<span>{esc(cfg.get("site", ""))}</span><span class="pg">{page}</span></footer></section>')
    faces = font if isinstance(font, dict) else {"normal": font} if font else {}
    face = "".join(f"@font-face{{font-family:Brand;src:url({f});font-weight:{w}}}" for w, f in faces.items())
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
.pg{{margin-left:auto}}
.slide.photo{{background-size:cover;background-position:center;color:#fff;justify-content:flex-end;padding:110px 96px 210px}}
.slide.photo:before{{content:"";position:absolute;inset:0;background:linear-gradient(180deg,rgba(0,0,0,.05) 20%,rgba(0,0,0,.8) 100%)}}
.photo>:not(footer){{position:relative;z-index:1}}
.photo footer{{z-index:1}}
.photo .kick{{color:{k['light']};text-shadow:0 2px 10px rgba(0,0,0,.5)}}
.photo h1{{font-size:84px}}.photo h1,.photo h2{{text-shadow:0 4px 24px rgba(0,0,0,.55)}}
.photo p{{color:{k['light']};text-shadow:0 2px 12px rgba(0,0,0,.55)}}
.photo .swipe{{color:{k['light']};text-shadow:0 2px 8px rgba(0,0,0,.5)}}
.photo footer{{color:{k['light']};text-shadow:0 2px 8px rgba(0,0,0,.5)}}
.photo footer b{{background:rgba(255,255,255,.18);color:#fff}}"""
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
        if cfg.get("fonts"):   # {"400": file, "800": file}
            names["font"] = {}
            for weight, value in cfg["fonts"].items():
                src = common.path_of(cfg, value)
                names["font"][weight] = f"font{weight}{src.suffix}"
                shutil.copy(src, tmp / names["font"][weight])
        (tmp / "slides.html").write_text(html(cfg, slides, names.get("font", ""), names.get("logo", "")))
        subprocess.run([browser(), "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                        f"--print-to-pdf={out.resolve()}", (tmp / "slides.html").as_uri()],
                       capture_output=True, timeout=120, check=True)


def jpeg(source: Path, out: Path) -> None:
    """First page of a PDF as a JPEG."""
    subprocess.run(["pdftoppm", "-r", "96", "-f", "1", "-l", "1", "-jpeg", "-jpegopt", "quality=92", "-singlefile",
                    str(source), str(out.with_suffix(""))], check=True)


def duration(path: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def drawtext(font: str, text: str, colour: str, y: int, base: int) -> str:
    safe = str(text).replace("\\", "").replace("'", "’").replace(":", "\\:").replace("%", "\\%")
    size = min(base, int(980 / (0.56 * max(1, len(safe)))))   # one line fits in 1080 px
    return f"drawtext=fontfile={font}:text='{safe}':fontsize={size}:fontcolor=0x{colour[1:]}:x=(w-text_w)/2:y={y}"


def video(cfg: dict, part: dict, out: Path) -> None:
    """Vertical 1080x1920 video: each clip with two caption lines, then an end card. Needs ffmpeg and a font file."""
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        raise common.Refused("ffmpeg and ffprobe are needed for videos")
    named = cfg.get("video_font") or cfg.get("fonts", {}).get("800") or cfg.get("font")
    if not named:
        raise common.Refused(f"{cfg['id']}: videos need \"video_font\" (a font file)")
    k, font = {**COLORS, **cfg.get("colors", {})}, str(common.path_of(cfg, named))
    clips = [common.path_of(cfg, cfg["clips"][c]["file"]) for c in part["clips"]]
    speed = max(1.0, sum(map(duration, clips)) / cfg.get("video_seconds", 34))
    encode = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20"]
    with tempfile.TemporaryDirectory() as d:
        tmp, parts = Path(d), []
        for i, (clip, caption) in enumerate(zip(clips, part["captions"])):
            top, bottom = (list(caption) + ["", ""])[:2]
            parts.append(tmp / f"{i}.mp4")
            graph = (f"[0:v]setpts=PTS/{speed:.3f},scale=-2:1480,fps=30[v];color=c=0x{k['background'][1:]}:s=1080x1920:r=30[bg];"
                     f"[bg][v]overlay=(W-w)/2:330:shortest=1,{drawtext(font, top, k['text'], 110, 58)},"
                     f"{drawtext(font, bottom, k['accent'], 190, 58)}")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(clip), "-filter_complex", graph, "-an", *encode,
                            str(parts[-1])], check=True)
        lines = (list(part.get("end", [])) + [cfg.get("site", "")])[:4]
        card = ",".join(drawtext(font, t, k["light"] if j == len(lines) - 1 else k["background"],
                                 780 + 100 * j + (100 if j == len(lines) - 1 else 0), 50 if j == len(lines) - 1 else 72)
                        for j, t in enumerate(lines))
        parts.append(tmp / "end.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"color=c=0x{k['accent'][1:]}:s=1080x1920:r=30:d=3.5", "-vf", card, *encode, str(parts[-1])],
                       check=True)
        (tmp / "list.txt").write_text("".join(f"file '{p}'\n" for p in parts))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(tmp / "list.txt"), "-f",
                        "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-shortest", "-c:v", "copy", "-c:a", "aac",
                        "-movflags", "+faststart", str(out)], check=True)


def image_file(cfg: dict, part: dict, folder: Path, name: str = "screenshot") -> str:
    """Copies the real image chosen by the post (or converts it to JPEG) into the week's media folder."""
    entry = cfg.get("images", {}).get(part.get("image", ""))
    if not entry:
        raise common.Refused(f"{cfg['id']}: unknown image {part.get('image')!r}")
    src = common.path_of(cfg, entry["file"])
    if not src.is_file():
        raise common.Refused(f"{cfg['id']}: image file not found: {src}")
    suffix = src.suffix.lower()
    sniffed = sniff_mime(src)   # name the copy after the bytes, not the source's suffix
    if sniffed == "image/jpeg":
        out = folder / f"{name}.jpg"
    elif sniffed == "image/png":
        out = folder / f"{name}.png"
    elif sniffed is None and suffix in (".jpg", ".jpeg", ".png"):
        out = folder / (f"{name}.jpg" if suffix in (".jpg", ".jpeg") else f"{name}{suffix}")
    else:
        out = None
    if out is not None:
        shutil.copy(src, out)
        return out.name
    out = folder / f"{name}.jpg"
    if not shutil.which("ffmpeg"):
        raise common.Refused("ffmpeg is needed to convert images to JPEG")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-q:v", "2", str(out)], check=True)
    return out.name


def card_image(cfg: dict, visual: dict, out: Path) -> None:
    """One 1080x1350 card (accent background) rendered from a visual: the image of text and meme posts."""
    with tempfile.TemporaryDirectory() as d:
        pdf(cfg, [{**visual, "type": "end"}], Path(d, "v.pdf"))
        jpeg(Path(d, "v.pdf"), out)


def media(cfg: dict, batch: dict, folder: Path) -> dict:
    """Renders the media of a week. Returns {format: [file names]}."""
    folder.mkdir(parents=True, exist_ok=True)
    files = {}
    for kind, part in batch.items():
        if kind == "topics":
            continue
        if kind == "carousel":
            pdf(cfg, part["slides"], folder / "carousel.pdf")
            jpeg(folder / "carousel.pdf", folder / "carousel-cover.jpg")
            files["carousel"] = ["carousel.pdf", "carousel-cover.jpg"]
        elif kind == "video":
            video(cfg, part, folder / "video.mp4")
            files["video"] = ["video.mp4"]
        elif kind == "text":
            visual = part.get("visual")
            files["text"] = []
            if part.get("image"):
                files["text"] = [image_file(cfg, part, folder, name="visual")]
            elif visual:
                card_image(cfg, visual, folder / "image.jpg")
                files["text"] = ["image.jpg"]
        elif kind == "meme":
            visual = part.get("visual") or {}
            files["meme"] = []
            if part.get("image"):
                slide = {"type": "end", "image": part["image"], **{k: v for k, v in visual.items() if v}}
                with tempfile.TemporaryDirectory() as d:
                    pdf(cfg, [slide], Path(d, "v.pdf"))
                    jpeg(Path(d, "v.pdf"), folder / "meme.jpg")
                files["meme"] = ["meme.jpg"]
            elif visual:
                card_image(cfg, visual, folder / "meme.jpg")
                files["meme"] = ["meme.jpg"]
        elif kind == "image":
            files["image"] = [image_file(cfg, part, folder)] if part.get("image") else []
    return files

"""Audio (MP3) and video (MP4) from any report, for Diamond AI Agent.

(c) 2026 Mangesh Chorge, Diamond Academy, Wai. All rights reserved.

- Voice: edge-tts (free Microsoft neural voices: English, Hindi, Marathi), gTTS as backup.
- Video: one slide per section (Pillow) + narration, joined with ffmpeg.
  ffmpeg comes from the imageio-ffmpeg package, so nothing extra is installed on Render.
"""
import asyncio
import json
import os
import re
import subprocess
import tempfile

from PIL import Image, ImageDraw, ImageFont

_HERE = os.path.dirname(os.path.abspath(__file__))
FONT_DIR = os.path.join(_HERE, "fonts") if os.path.isdir(os.path.join(_HERE, "fonts")) else _HERE

VOICES = {
    "en": "en-IN-PrabhatNeural",   # Indian English, male
    "en-f": "en-IN-NeerjaNeural",  # Indian English, female
    "hi": "hi-IN-MadhurNeural",    # Hindi
    "mr": "mr-IN-ManoharNeural",   # Marathi
}
W, H = 1280, 720
BLUE, DARK, WHITE, GOLD = (0, 70, 150), (18, 32, 58), (255, 255, 255), (245, 180, 0)


def _ffmpeg() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def _plain(md: str) -> str:
    """Markdown -> text that sounds right when read aloud."""
    s = re.sub(r"```.*?```", " ", md, flags=re.S)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"https?://\S+", "", s)
    lines = []
    for line in s.splitlines():
        t = line.strip()
        if not t or re.fullmatch(r"[|:\-\s]+", t):
            continue
        if t.startswith("|"):
            t = ", ".join(c.strip() for c in t.strip("|").split("|") if c.strip())
        t = re.sub(r"^#+\s*|^[-*+]\s+|^>\s*", "", t)
        t = t.replace("**", "").replace("__", "").replace("`", "").replace("*", "")
        lines.append(t if t.endswith((".", "!", "?", ":")) else t + ".")
    return re.sub(r"[\U00010000-\U0010ffff]", "", " ".join(lines))


# ------------------------------------------------------------------ voice
def _tts_to_file(text: str, path: str, lang: str = "en") -> None:
    voice = VOICES.get(lang, VOICES["en"])
    try:
        import edge_tts

        async def go():
            await edge_tts.Communicate(text, voice).save(path)

        try:
            asyncio.run(go())
        except RuntimeError:  # already inside an event loop
            loop = asyncio.new_event_loop()
            loop.run_until_complete(go())
            loop.close()
        if os.path.getsize(path) > 1000:
            return
    except Exception as e:
        print("edge-tts failed, using gTTS:", e)
    from gtts import gTTS
    gTTS(text=text, lang=lang.split("-")[0]).save(path)


def make_audio(title: str, markdown: str, lang: str = "en") -> bytes:
    """Whole report read aloud as one MP3 (trimmed to about 12 minutes)."""
    text = f"{title}. Presented by Diamond Academy, Wai. " + _plain(markdown)
    text = text[:9000]
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "report.mp3")
        _tts_to_file(text, out, lang)
        with open(out, "rb") as f:
            return f.read()


# ------------------------------------------------------------------ video script
def _script_from_llm(title: str, markdown: str, lang: str) -> list:
    from llm import chat, MODEL
    language = {"hi": "Hindi", "mr": "Marathi"}.get(lang, "English")
    prompt = (
        "Turn this report into a short explainer video script. Return ONLY JSON: "
        '{"slides":[{"title":"...","bullets":["...","..."],"narration":"..."}]}. '
        "5 to 8 slides. Slide titles and bullets in English (max 4 bullets, max 10 words each). "
        f"Narration in {language}, 40 to 70 words per slide, friendly teacher tone. "
        "First slide introduces the topic, last slide sums up. Use only facts from the report."
    )
    r = chat(model=MODEL, messages=[
        {"role": "system", "content": prompt},
        {"role": "user", "content": f"Title: {title}\n\n{markdown[:9000]}"},
    ])
    raw = r.message.content
    raw = raw[raw.find("{"): raw.rfind("}") + 1]
    slides = json.loads(raw)["slides"]
    return [s for s in slides if s.get("narration")][:8]


def _script_fallback(title: str, markdown: str) -> list:
    """No AI available: one slide per '## heading' of the report."""
    slides, cur = [], None
    for line in markdown.splitlines():
        t = line.strip()
        if re.match(r"^#{1,3}\s", t):
            if cur and cur["narration"].strip():
                slides.append(cur)
            cur = {"title": t.lstrip("#").strip().replace("**", ""), "bullets": [], "narration": ""}
        elif cur is not None and t:
            p = _plain(t)
            if re.match(r"^([-*+]|\d+[.)])\s", t) and len(cur["bullets"]) < 4:
                cur["bullets"].append(p.rstrip(".")[:70])
            if len(cur["narration"]) < 500:
                cur["narration"] += " " + p
    if cur and cur["narration"].strip():
        slides.append(cur)
    if not slides:
        slides = [{"title": title, "bullets": [], "narration": _plain(markdown)[:600]}]
    return slides[:8]


# ------------------------------------------------------------------ slide images
def _font(size: int, bold: bool = False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    try:
        return ImageFont.truetype(os.path.join(FONT_DIR, name), size)
    except OSError:
        return ImageFont.load_default()


def _wrap(draw, text, font, width):
    words, lines, line = text.split(), [], ""
    for w in words:
        test = (line + " " + w).strip()
        if draw.textlength(test, font=font) <= width:
            line = test
        else:
            if line:
                lines.append(line)
            line = w
    if line:
        lines.append(line)
    return lines


def _slide_png(path: str, slide: dict, n: int, total: int, deck_title: str) -> None:
    img = Image.new("RGB", (W, H), WHITE)
    d = ImageDraw.Draw(img)
    # header band with Diamond Academy branding
    d.rectangle([0, 0, W, 70], fill=DARK)
    d.text((40, 20), "Diamond Academy, Wai", font=_font(26, True), fill=GOLD)
    d.text((W - 40, 24), f"{n}/{total}", font=_font(22), fill=WHITE, anchor="ra")
    # title
    y = 110
    for line in _wrap(d, slide.get("title", ""), _font(48, True), W - 120)[:2]:
        d.text((60, y), line, font=_font(48, True), fill=BLUE)
        y += 62
    d.rectangle([60, y + 6, 220, y + 12], fill=GOLD)
    y += 50
    # bullets
    bf = _font(32)
    for b in slide.get("bullets", [])[:4]:
        lines = _wrap(d, str(b), bf, W - 190)[:2]
        d.ellipse([70, y + 12, 86, y + 28], fill=GOLD)
        for line in lines:
            d.text((110, y), line, font=bf, fill=(30, 30, 30))
            y += 44
        y += 16
    # footer
    d.rectangle([0, H - 44, W, H], fill=(235, 241, 250))
    d.text((40, H - 34), "(c) 2026 Mangesh Chorge, Diamond Academy, Wai | Diamond AI Agent",
           font=_font(18), fill=(80, 80, 80))
    d.text((W - 40, H - 34), deck_title[:40], font=_font(18), fill=(80, 80, 80), anchor="ra")
    img.save(path)


# ------------------------------------------------------------------ video
def make_video(title: str, markdown: str, lang: str = "en") -> bytes:
    try:
        slides = _script_from_llm(title, markdown, lang)
    except Exception as e:
        print("Video script by AI failed, using headings:", e)
        slides = _script_fallback(title, markdown)
    ff = _ffmpeg()
    with tempfile.TemporaryDirectory() as d:
        clips = []
        for i, s in enumerate(slides, 1):
            png, mp3, mp4 = (os.path.join(d, f"s{i}.{x}") for x in ("png", "mp3", "mp4"))
            _slide_png(png, s, i, len(slides), title)
            _tts_to_file(s["narration"], mp3, lang)
            subprocess.run([ff, "-y", "-loop", "1", "-i", png, "-i", mp3,
                            "-c:v", "libx264", "-tune", "stillimage", "-preset", "veryfast",
                            "-pix_fmt", "yuv420p", "-r", "15", "-c:a", "aac", "-b:a", "128k",
                            "-af", "apad=pad_dur=0.6", "-shortest", mp4],
                           check=True, capture_output=True)
            clips.append(mp4)
        listfile = os.path.join(d, "list.txt")
        with open(listfile, "w") as f:
            f.writelines(f"file '{c}'\n" for c in clips)
        out = os.path.join(d, "video.mp4")
        subprocess.run([ff, "-y", "-f", "concat", "-safe", "0", "-i", listfile, "-c", "copy",
                        "-movflags", "+faststart", out], check=True, capture_output=True)
        with open(out, "rb") as f:
            return f.read()

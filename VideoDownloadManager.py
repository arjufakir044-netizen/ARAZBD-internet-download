
import os
import re
import sys
import json
import time
import uuid
import site
import shutil
import sysconfig
import subprocess
import threading
import importlib
from datetime import datetime, timedelta

if getattr(sys, "frozen", False):          # running as .exe (no console)
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")


# ---------------------------------------------------------------
# Auto-install everything that is needed (runs only when missing)
# ---------------------------------------------------------------
def ensure_packages():
    needed = [("yt_dlp", "yt-dlp"), ("imageio_ffmpeg", "imageio-ffmpeg")]
    missing = []
    for mod, pkg in needed:
        try:
            importlib.import_module(mod)
        except ImportError:
            missing.append(pkg)
    if missing:
        print("Installing:", ", ".join(missing), "- please wait...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "-U"] + missing)
    if not getattr(sys, "frozen", False):
        try:
            stamp = os.path.join(os.path.expanduser("~"), ".yt_downloader_manager", "last_update.txt")
            last = float(open(stamp).read().strip()) if os.path.exists(stamp) else 0
            if time.time() - last > 3 * 86400:                       # at most once every 3 days
                print("Checking for yt-dlp updates...")
                subprocess.call([sys.executable, "-m", "pip", "install", "-q", "-U", "yt-dlp"])
                os.makedirs(os.path.dirname(stamp), exist_ok=True)
                with open(stamp, "w") as f:
                    f.write(str(time.time()))
        except Exception:
            pass
    if not getattr(sys, "frozen", False) and not shutil.which("deno"):
        try:
            subprocess.call([sys.executable, "-m", "pip", "install", "-q", "deno"])
        except Exception:
            pass


def extend_path():
    dirs = set()
    try:
        dirs.add(sysconfig.get_path("scripts"))
        dirs.add(os.path.join(site.getuserbase(), "Scripts"))
        dirs.add(os.path.join(site.getuserbase(), "bin"))
    except Exception:
        pass
    for d in dirs:
        if d and os.path.isdir(d):
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", "")
        if base:
            os.environ["PATH"] = base + os.pathsep + os.environ.get("PATH", "")


ensure_packages()
extend_path()

import math
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import yt_dlp
from yt_dlp.postprocessor.common import PostProcessor

CUR_QUEUE = ["Main"]
DND_OK = False
BaseTk = tk.Tk
try:
    try:
        import tkinterdnd2
    except ImportError:
        if not getattr(sys, "frozen", False):
            subprocess.call([sys.executable, "-m", "pip", "install", "-q", "tkinterdnd2"])
        import tkinterdnd2
    from tkinterdnd2 import TkinterDnD, DND_FILES, DND_TEXT
    BaseTk = TkinterDnD.Tk
    DND_OK = True
except Exception:
    DND_OK = False
    BaseTk = tk.Tk

MEDIA_EXT = (".mp4", ".mkv", ".webm", ".m4a", ".mp3", ".3gp", ".mov", ".flv", ".avi", ".opus", ".ogg", ".aac", ".wav", ".m4v")


class SkipExists(Exception):
    pass


PROXY = [""]
_OrigYDL = yt_dlp.YoutubeDL


class _ProxyYDL(_OrigYDL):
    def __init__(self, params=None, *a, **k):
        params = dict(params or {})
        if PROXY[0] and "proxy" not in params:
            params["proxy"] = PROXY[0]
        super().__init__(params, *a, **k)


yt_dlp.YoutubeDL = _ProxyYDL


def find_ffmpeg():
    path = shutil.which("ffmpeg")
    if path:
        return path
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


FFMPEG = find_ffmpeg()

FORMATS = ["Video (Auto)", "3GP Video", "MP3 Audio"]
QUALITIES = ["Best", "8K", "4K", "1440p", "1080p", "720p", "480p", "360p", "240p", "144p"]
QUALITY_HEIGHT = {"8K": 4320, "4K": 2160}


def quality_height(q):
    """Quality label -> maximum video height (None = best available)."""
    if q in QUALITY_HEIGHT:
        return QUALITY_HEIGHT[q]
    try:
        return int(str(q).rstrip("pP"))
    except Exception:
        return None


STD_HEIGHTS = [4320, 2160, 1440, 1080, 720, 480, 360, 240, 144]


def height_label(h):
    """A real video height (e.g. 1072, 718) -> the matching quality name (1080p, 720p, 4K ...)."""
    for s in reversed(STD_HEIGHTS):            # smallest standard size that fits
        if s >= h * 0.97:
            return "8K" if s == 4320 else ("4K" if s == 2160 else "%dp" % s)
    return "8K"


def labels_from_heights(heights):
    got = set(height_label(h) for h in heights if h and h >= 100)
    order = ["8K", "4K"] + ["%dp" % s for s in STD_HEIGHTS[2:]]
    return [q for q in order if q in got]


def probe_qualities(url, playlist):
    """Ask YouTube which video sizes this link really has. For a playlist, look at the first few videos."""
    heights = set()
    base = {"quiet": True, "no_warnings": True, "no_color": True, "skip_download": True}

    def collect(info):
        for f in (info or {}).get("formats") or []:
            if f.get("vcodec") not in (None, "none") and f.get("height"):
                heights.add(int(f["height"]))

    if playlist:
        try:
            opts = dict(base, extract_flat="in_playlist", noplaylist=False, playlistend=3)
            with yt_dlp.YoutubeDL(opts) as ydl:
                inf = ydl.extract_info(url, download=False)
            ents = [e for e in (inf.get("entries") or []) if e][:3]
        except Exception:
            ents = []
        for e in ents:
            u = e.get("url") or e.get("webpage_url") or ""
            if u and not u.startswith("http"):
                u = "https://www.youtube.com/watch?v=" + u
            if not u:
                continue
            try:
                with yt_dlp.YoutubeDL(dict(base, noplaylist=True)) as ydl:
                    collect(ydl.extract_info(u, download=False))
            except Exception:
                pass
        if heights:
            return heights
    with yt_dlp.YoutubeDL(dict(base, noplaylist=True)) as ydl:
        collect(ydl.extract_info(url, download=False))
    return heights

def probe_formats(url):
    """Qualities (with sizes) of one video link, for the browser button's quality list."""
    opts = {"quiet": True, "no_warnings": True, "no_color": True, "skip_download": True, "noplaylist": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        inf = ydl.extract_info(url, download=False)
    if inf and inf.get("entries"):
        ents = [e for e in inf["entries"] if e]
        if ents:
            inf = ents[0]
    best, audio = {}, 0
    for f in (inf or {}).get("formats") or []:
        size = f.get("filesize") or f.get("filesize_approx") or 0
        has_a = f.get("acodec") not in (None, "none")
        if f.get("vcodec") in (None, "none"):
            if has_a and size > audio:
                audio = size
            continue
        h = f.get("height")
        if not h or h < 100:
            continue
        lab = height_label(int(h))
        score = (f.get("tbr") or 0, size)
        if lab not in best or score > best[lab][0]:
            best[lab] = (score, size, has_a)
    out = []
    for lab in ["8K", "4K", "1440p", "1080p", "720p", "480p", "360p", "240p", "144p"]:
        if lab in best:
            _sc, size, has_a = best[lab]
            out.append({"label": lab, "size": (size + (0 if has_a else audio)) if size else 0})
    if not out:
        out.append({"label": "Best", "size": 0})
    return {"title": (inf or {}).get("title") or url, "formats": out}


def link_key(url):
    """Same video = same key, whatever the link looks like (watch?v=, youtu.be, shorts)."""
    m = re.search(r"(?:[?&]v=|youtu\.be/|/shorts/)([\w-]{11})", url)
    return m.group(1) if m else url.strip().rstrip("/")


def parse_schedule(txt):
    """'HH:MM' -> timestamp of the next time it is that clock time; empty -> 0 (start now)."""
    txt = (txt or "").strip()
    if not txt:
        return 0
    m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", txt)
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError("bad time")
    now = datetime.now()
    tgt = now.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
    if tgt <= now:
        tgt += timedelta(days=1)
    return tgt.timestamp()


STATUS_TEXT = {
    "Queued": "Queued",
    "Downloading": "Downloading",
    "Processing": "Processing",
    "Completed": "Complete",
    "Stopped": "Stopped",
    "Error": "Error",
}
ACTIVE = ("Downloading", "Processing")

TB_BG = "#e6edf7"                 # window background (soft blue-grey, IDM style)
TOOLBAR_BG = "#dce6f4"            # toolbar
PANE_BG = "#eef3fa"               # add-link bar
HEADER_BG = "#d2dff0"             # panel headers
LINE = "#b4c6df"                  # thin borders
SELECT_BG = "#cfe3fb"             # selected row
STRIPE_BG = "#f4f7fc"             # alternate row
ACCENT = "#1e63b8"                # main blue buttons

LOGO_B64 = (
    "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"
    "/wBy0cZRRyQJdAAAAABJRU5ErkJggg=="
)


GLYPH_KIND = {"⬇": "resume", "▶": "startall", "⏹": "stop", "✋": "stopall", "↻": "retry",
              "🗑": "delete", "✔": "delcomp", "📂": "folder", "⚙": "options", "⇄": "convert", "🌐": "browser"}


def lighten(c, f=0.45):
    r, g, b = int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)
    return "#%02x%02x%02x" % (int(r + (255 - r) * f), int(g + (255 - g) * f), int(b + (255 - b) * f))


def _arc_pts(cx, cy, r, start, extent, n=28):
    pts = []
    for i in range(n + 1):
        a = math.radians(start + extent * i / n)
        pts.append((cx + r * math.cos(a), cy - r * math.sin(a)))
    return pts


def _arc_head(cx, cy, r, th, size=5.5):
    a = math.radians(th)
    ex, ey = cx + r * math.cos(a), cy - r * math.sin(a)
    tx, ty = -math.sin(a), -math.cos(a)
    nx, ny = -ty, tx
    return [(ex + tx * size, ey + ty * size), (ex + nx * size, ey + ny * size), (ex - nx * size, ey - ny * size)]


def icon_shapes(kind, c):
    """Modern soft-tint + rounded line icons on a 36x36 grid.
    Shapes: oval(fill) | ring(color,width) | rect(fill) | poly(fill[,outline width]) | line(color,width)."""
    T = lighten(c, 0.80)
    bg = ("oval", (3, 3, 33, 33), T)
    if kind == "resume":
        return [bg, ("line", [(18, 9), (18, 22)], c, 3.4), ("line", [(11.5, 16), (18, 22.5), (24.5, 16)], c, 3.4),
                ("line", [(10.5, 27.5), (25.5, 27.5)], c, 3.4)]
    if kind == "startall":
        return [bg, ("poly", [(14, 11.5), (14, 24.5), (25.5, 18)], c, 3)]
    if kind == "stop":
        return [bg, ("poly", [(12.5, 12.5), (23.5, 12.5), (23.5, 23.5), (12.5, 23.5)], c, 3)]
    if kind == "stopall":
        return [bg, ("line", [(13.5, 11.5), (13.5, 24.5)], c, 4.6), ("line", [(22.5, 11.5), (22.5, 24.5)], c, 4.6)]
    if kind == "retry":
        return [bg, ("line", _arc_pts(18, 18, 8.5, 55, 265), c, 3.2), ("poly", _arc_head(18, 18, 8.5, 320, 5.2), c, 1)]
    if kind == "delete":
        return [("poly", [(10.5, 12), (25.5, 12), (24, 30), (12, 30)], T), ("line", [(8.5, 11), (27.5, 11)], c, 3.2),
                ("line", [(15, 11), (15, 7.5), (21, 7.5), (21, 11)], c, 3),
                ("line", [(11, 13), (12.5, 29), (23.5, 29), (25, 13)], c, 3),
                ("line", [(16, 17), (16, 24)], c, 2.6), ("line", [(20, 17), (20, 24)], c, 2.6)]
    if kind == "delcomp":
        return [bg, ("line", [(11, 18.5), (16, 23.5), (25.5, 13)], c, 4)]
    if kind == "folder":
        return [("poly", [(5, 10), (14, 10), (17, 14), (31, 14), (31, 28.5), (5, 28.5)], T),
                ("line", [(5, 10), (14, 10), (17, 14), (31, 14), (31, 28.5), (5, 28.5), (5, 10)], c, 3),
                ("line", [(5, 19), (31, 19)], c, 2.4)]
    if kind == "options":
        sh = [bg]
        for i in range(8):
            a = math.radians(i * 45)
            sh.append(("line", [(18 + 10.5 * math.cos(a), 18 + 10.5 * math.sin(a)),
                                (18 + 14 * math.cos(a), 18 + 14 * math.sin(a))], c, 4.2))
        sh.append(("ring", (8.5, 8.5, 27.5, 27.5), c, 3.2))
        sh.append(("ring", (14.5, 14.5, 21.5, 21.5), c, 2.6))
        return sh
    if kind == "browser":
        return [bg, ("ring", (9, 9, 27, 27), c, 2.8), ("line", [(9, 18), (27, 18)], c, 2.4),
                ("line", [(18, 9), (18, 27)], c, 2.4),
                ("line", [(13.5, 11), (11.5, 18), (13.5, 25)], c, 2.2),
                ("line", [(22.5, 11), (24.5, 18), (22.5, 25)], c, 2.2)]
    if kind == "convert":
        return [bg, ("line", [(9.5, 14), (26, 14)], c, 3), ("line", [(21.5, 9.5), (26.5, 14), (21.5, 18.5)], c, 3),
                ("line", [(26.5, 23), (10, 23)], c, 3), ("line", [(14.5, 18.5), (9.5, 23), (14.5, 27.5)], c, 3)]
    return [bg]


class ToolIcon(tk.Canvas):
    """Toolbar icon drawn with shapes; wiggles when the mouse touches it."""

    def __init__(self, master, glyph, color, bg):
        tk.Canvas.__init__(self, master, width=36, height=36, bg=bg, highlightthickness=0, bd=0)
        self.kind = GLYPH_KIND.get(glyph, "")
        self._job = None
        self._frame = 0
        self.shapes = []
        self.recolor(color)

    def recolor(self, color):
        self.shapes = icon_shapes(self.kind, color)
        self.draw()

    def _tf(self, x, y, a, sc):
        x = (x - 18) * sc
        y = (y - 18) * sc
        ca, sa = math.cos(a), math.sin(a)
        return 18 + x * ca - y * sa, 18 + x * sa + y * ca

    def draw(self, ang=0.0, sc=1.0):
        self.delete("all")
        a = math.radians(ang)

        def P(x, y):
            return self._tf(x, y, a, sc)

        def flat(pts):
            return [v for p in pts for v in p]

        for sh in self.shapes:
            t, co, fill = sh[0], sh[1], sh[2]
            if t in ("oval", "ring"):
                cx, cy = P((co[0] + co[2]) / 2.0, (co[1] + co[3]) / 2.0)
                rx, ry = (co[2] - co[0]) / 2.0 * sc, (co[3] - co[1]) / 2.0 * sc
                if t == "oval":
                    self.create_oval(cx - rx, cy - ry, cx + rx, cy + ry, fill=fill, outline="")
                else:
                    self.create_oval(cx - rx, cy - ry, cx + rx, cy + ry, outline=fill, width=sh[3] * sc)
            elif t == "rect":
                x0, y0, x1, y1 = co
                self.create_polygon(*flat([P(x0, y0), P(x1, y0), P(x1, y1), P(x0, y1)]), fill=fill, outline="")
            elif t == "poly":
                w = sh[3] if len(sh) > 3 else 0
                self.create_polygon(*flat([P(*p) for p in co]), fill=fill, outline=(fill if w else ""),
                                    width=max(w * sc, 1), joinstyle="round")
            elif t == "line":
                self.create_line(*flat([P(*p) for p in co]), fill=fill, width=sh[3] * sc,
                                 capstyle="round", joinstyle="round")

    def _stop_anim(self):
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
            self._job = None

    def wiggle(self):
        self._stop_anim()
        self._frame = 0
        self._step()

    def _step(self):
        i = self._frame
        if i >= 16:
            self._job = None
            self.draw(0, 1.1)
            return
        amp = 17.0 * (1 - i / 16.0)
        self.draw(amp * math.sin(i * 1.3), 1.1)
        self._frame += 1
        self._job = self.after(24, self._step)

    def hold(self):
        self._stop_anim()
        self.draw(0, 1.1)

    def press(self):
        self._stop_anim()
        self.draw(0, 0.9)

    def rest(self):
        self._stop_anim()
        self.draw(0, 1.0)


def make_cat_icon_old(kind):
    """16x16 icon for the left category list."""
    img = tk.PhotoImage(width=16, height=16)

    def R(col, x0, y0, x1, y1):
        img.put(col, to=(x0, y0, x1, y1))

    if kind == "all":
        R("#e0a820", 1, 3, 7, 5)
        R("#e0a820", 1, 5, 15, 14)
        R("#f6d56a", 1, 8, 15, 14)
    elif kind == "video":
        R("#1f78d1", 1, 3, 15, 13)
        for y in (4, 7, 10):
            R("#ffffff", 2, y, 3, y + 1)
            R("#ffffff", 13, y, 14, y + 1)
        R("#ffffff", 6, 5, 8, 11)
        R("#ffffff", 8, 6, 10, 10)
        R("#ffffff", 10, 7, 11, 9)
    elif kind == "audio":
        R("#d9531e", 6, 3, 7, 11)
        R("#d9531e", 12, 3, 13, 10)
        R("#d9531e", 6, 3, 13, 5)
        R("#d9531e", 3, 10, 7, 13)
        R("#d9531e", 9, 9, 13, 12)
    elif kind == "undone":
        R("#1f78d1", 6, 2, 10, 8)
        for i, (a, b) in enumerate(((3, 13), (4, 12), (5, 11), (6, 10), (7, 9))):
            R("#1f78d1", a, 8 + i, b, 9 + i)
        R("#1f78d1", 3, 13, 13, 14)
    else:
        for x, y in ((2, 7), (3, 8), (4, 9), (5, 10), (6, 9), (7, 8), (8, 7), (9, 6), (10, 5), (11, 4), (12, 3)):
            R("#2e9e3e", x, y, x + 2, y + 2)
    return img




_PIL = [None]


def get_pil():
    if _PIL[0] is None:
        try:
            from PIL import Image, ImageDraw, ImageTk
            _PIL[0] = (Image, ImageDraw, ImageTk)
        except Exception:
            try:
                if not getattr(sys, "frozen", False):
                    subprocess.call([sys.executable, "-m", "pip", "install", "-q", "pillow"])
                    importlib.invalidate_caches()
                from PIL import Image, ImageDraw, ImageTk
                _PIL[0] = (Image, ImageDraw, ImageTk)
            except Exception:
                _PIL[0] = False
    return _PIL[0]


def make_cat_icon(kind):
    """Smooth (anti-aliased) 16x16 category icon; falls back to the old pixel icon if Pillow is missing."""
    pil = get_pil()
    if not pil:
        return make_cat_icon_old(kind)
    try:
        Image, ImageDraw, ImageTk = pil
        im = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        if kind == "all":
            d.rounded_rectangle((6, 22, 62, 60), radius=12, fill="#e8a817")
            d.rounded_rectangle((6, 38, 122, 108), radius=16, fill="#f2b01e")
            d.rounded_rectangle((6, 58, 122, 108), radius=16, fill="#fbd870")
        elif kind == "video":
            d.rounded_rectangle((6, 20, 122, 108), radius=24, fill="#1f78d1")
            d.polygon([(50, 42), (50, 86), (88, 64)], fill="#ffffff")
            d.line([(50, 42), (50, 86), (88, 64), (50, 42)], fill="#ffffff", width=8, joint="curve")
        elif kind == "audio":
            d.ellipse((16, 72, 62, 110), fill="#e8590c")
            d.ellipse((72, 62, 118, 100), fill="#e8590c")
            d.rounded_rectangle((52, 20, 66, 92), radius=6, fill="#e8590c")
            d.rounded_rectangle((108, 10, 122, 82), radius=6, fill="#e8590c")
            d.polygon([(54, 20), (122, 6), (122, 34), (54, 48)], fill="#e8590c")
        elif kind == "undone":
            d.ellipse((10, 10, 118, 118), outline="#1f78d1", width=13)
            d.line([(64, 34), (64, 84)], fill="#1f78d1", width=15)
            d.line([(38, 62), (64, 90), (90, 62)], fill="#1f78d1", width=15, joint="curve")
            for p in ((64, 34), (38, 62), (90, 62)):
                d.ellipse((p[0] - 7, p[1] - 7, p[0] + 7, p[1] + 7), fill="#1f78d1")
        else:
            d.ellipse((6, 6, 122, 122), fill="#2e9e3e")
            d.line([(34, 66), (56, 88), (94, 44)], fill="#ffffff", width=15, joint="curve")
            for p in ((34, 66), (94, 44)):
                d.ellipse((p[0] - 7, p[1] - 7, p[0] + 7, p[1] + 7), fill="#ffffff")
        im = im.resize((16, 16), Image.LANCZOS)
        return ImageTk.PhotoImage(im)
    except Exception:
        return make_cat_icon_old(kind)


class ToolBtn(tk.Frame):
    """Flat icon-over-label toolbar button with hover wiggle and disabled state."""

    def __init__(self, master, icon, text, color, command):
        tk.Frame.__init__(self, master, bg=TOOLBAR_BG, highlightthickness=1,
                          highlightbackground=TOOLBAR_BG, cursor="hand2")
        self.cmd = command
        self.color = color
        self.enabled = True
        self.hover = False
        self.ic = ToolIcon(self, icon, color, TOOLBAR_BG)
        self.tx = tk.Label(self, text=text, font=("Segoe UI", 9), fg="#000000", bg=TOOLBAR_BG)
        self.ic.pack(padx=9, pady=(4, 0))
        self.tx.pack(padx=9, pady=(0, 4))
        for w in (self, self.ic, self.tx):
            w.bind("<Enter>", self._enter)
            w.bind("<Leave>", self._leave)
            w.bind("<ButtonPress-1>", self._press)
            w.bind("<ButtonRelease-1>", self._click)

    def _paint(self, bg, border):
        self.config(bg=bg, highlightbackground=border)
        self.ic.config(bg=bg)
        self.tx.config(bg=bg)

    def _inside(self):
        try:
            x, y = self.winfo_pointerxy()
            return (self.winfo_rootx() <= x < self.winfo_rootx() + self.winfo_width() and
                    self.winfo_rooty() <= y < self.winfo_rooty() + self.winfo_height())
        except Exception:
            return False

    def _enter(self, _e=None):
        if self.enabled and not self.hover:
            self.hover = True
            self._paint("#eaf3fd", "#8fb8e8")
            self.ic.wiggle()

    def _leave(self, _e=None, force=False):
        if not force and self.hover and self._inside():
            return
        self.hover = False
        self._paint(TOOLBAR_BG, TOOLBAR_BG)
        self.ic.rest()

    def _press(self, _e=None):
        if self.enabled:
            self._paint("#c3d9f3", "#6fa3dc")
            self.ic.press()

    def _click(self, e=None):
        if self.enabled:
            self._paint("#eaf3fd", "#8fb8e8")
            self.ic.hold()
            if e is not None and 0 <= e.x_root - self.winfo_rootx() <= self.winfo_width() \
                    and 0 <= e.y_root - self.winfo_rooty() <= self.winfo_height():
                self.cmd()

    def set_enabled(self, on):
        if on == self.enabled:
            return
        self.enabled = on
        self.ic.recolor(self.color if on else "#b4b4b4")
        self.tx.config(fg="#000000" if on else "#a0a0a0")
        self.config(cursor="hand2" if on else "arrow")
        self._leave(force=True)

APP_DIR = os.path.join(os.path.expanduser("~"), ".yt_downloader_manager")
DB_FILE = os.path.join(APP_DIR, "downloads.json")
TEMP_ROOT = os.path.join(APP_DIR, "temp")   # partial / intermediate files live here, not in the save folder


class StopDownload(Exception):
    pass


def human_size(n):
    if not n:
        return "—"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return ("%.0f %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024
    return "%.1f TB" % n


def human_time(sec):
    if sec is None or sec <= 0:
        return ""
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return "%d hour %02d min" % (h, m)
    if m:
        return "%d min %02d sec" % (m, s)
    return "%d sec" % s


def fmt_length(sec):
    if not sec:
        return ""
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return ("%d:%02d:%02d" % (h, m, s)) if h else ("%d:%02d" % (m, s))


def clean_error(msg):
    msg = re.sub(r"\x1b\[[0-9;]*m", "", str(msg))
    return msg.replace("ERROR: ", "").strip()


def is_playlist(url):
    u = url.lower()
    if "youtube.com/playlist" in u:
        return True
    m = re.search(r"[?&]list=([^&#]+)", url)
    # auto-generated "Mix" lists (RD...) are endless, so they are treated as a single video
    return bool(m) and "youtu" in u and not m.group(1).startswith("RD")


LEGACY = {"MP4 ভিডিও": "MP4 Video", "MKV ভিডিও": "MKV Video", "3GP ভিডিও": "3GP Video",
          "3GP অডিও": "3GP Audio", "MP3 অডিও": "MP3 Audio", "সেরা": "Best"}


class Item:
    def __init__(self, url, fmt, quality, folder, status="Queued"):
        self.id = uuid.uuid4().hex[:10]
        self.url = url
        self.fmt = fmt
        self.quality = quality
        self.folder = folder
        self.title = ""
        self.status = status
        self.pct = 0.0
        self.speed = 0
        self.eta = None
        self.size = 0
        self.filepath = ""
        self.added = datetime.now().strftime("%d/%m/%Y %H:%M")
        self.error = ""
        self.converting = False          # True only while the 3GP conversion step is running
        self.tries = 0                   # automatic retries used so far
        self.queue = CUR_QUEUE[0]
        self.name = ""                   # file name chosen in the Download File Info window
        self.cancel = threading.Event()

    @property
    def is_audio(self):
        return "Audio" in self.fmt

    def to_dict(self):
        return {
            "id": self.id, "url": self.url, "fmt": self.fmt, "quality": self.quality,
            "folder": self.folder, "title": self.title, "status": self.status,
            "size": self.size, "filepath": self.filepath, "added": self.added,
            "error": self.error, "pct": int(self.pct), "queue": self.queue, "name": self.name,
        }

    @classmethod
    def from_dict(cls, d):
        d["fmt"] = LEGACY.get(d.get("fmt"), d.get("fmt"))
        d["quality"] = LEGACY.get(d.get("quality"), d.get("quality"))
        it = cls(d.get("url", ""), d.get("fmt", FORMATS[0]), d.get("quality", QUALITIES[0]),
                 d.get("folder", ""), "Stopped")
        it.id = d.get("id", it.id)
        it.title = d.get("title", "")
        it.size = d.get("size", 0)
        it.filepath = d.get("filepath", "")
        it.added = d.get("added", it.added)
        it.error = d.get("error", "")
        it.queue = d.get("queue", "Main") or "Main"
        it.name = d.get("name", "") or ""
        st = d.get("status", "Stopped")
        if st == "Completed" and it.filepath and os.path.exists(it.filepath):
            it.status = "Completed"
            it.pct = 100.0
        elif st == "Error":
            it.status = "Error"
        elif st in ("Queued", "Downloading", "Processing"):
            it.status = "Queued"                 # was running when the PC / program stopped -> continue from the partial file
            try:
                it.pct = float(d.get("pct", 0) or 0)
            except Exception:
                it.pct = 0.0
        else:
            it.status = "Stopped"                # you stopped it yourself -> stays stopped until you press Resume
            try:
                it.pct = float(d.get("pct", 0) or 0)
            except Exception:
                it.pct = 0.0
        return it


CATEGORIES = [
    ("all", "All Downloads", "", "▤"),
    ("video", "Video", "all", "▶"),
    ("audio", "Music", "all", "♪"),
    ("undone", "Unfinished", "", "⬇"),
    ("done", "Finished", "", "✔"),
]


VIDEO_EXT = (".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".wmv", ".m4v", ".mpg", ".mpeg",
             ".3gp", ".ts", ".mts", ".m2ts", ".vob", ".ogv")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff")


def unique_path(path):
    base, ext = os.path.splitext(path)
    n = 1
    while os.path.exists(path):
        path = "%s_%d%s" % (base, n, ext)
        n += 1
    return path


def three_gp_attempts(src, target):
    """ffmpeg commands (best first) for a 3GP that plays on button / feature phones.
    Speed tricks: GPU decoding when available, drop to 15 fps BEFORE scaling,
    fast scaler, skip the H.264 loop filter."""
    vf = ("fps=15,scale=176:144:force_original_aspect_ratio=decrease:flags=fast_bilinear,"
          "pad=176:144:(ow-iw)/2:(oh-ih)/2:black,setsar=1,format=yuv420p")
    h263 = ["-c:v", "h263", "-b:v", "110k", "-maxrate", "130k", "-bufsize", "260k"]
    mpeg4 = ["-c:v", "mpeg4", "-b:v", "110k"]
    amr = ["-ar", "8000", "-ac", "1", "-b:a", "12.2k"]
    aac = ["-ar", "16000", "-ac", "1", "-b:a", "32k"]
    sets = [
        h263 + ["-c:a", "libopencore_amrnb"] + amr,
        h263 + ["-c:a", "amr_nb"] + amr,
        h263 + ["-c:a", "aac"] + aac,
        mpeg4 + ["-c:a", "aac"] + aac,
    ]
    cmds = []
    for codec in sets:
        for hw in (True, False):          # GPU decode first, plain software decode as fallback
            pre = [FFMPEG, "-y"] + (["-hwaccel", "auto"] if hw else []) + ["-skip_loop_filter", "all", "-i", src]
            cmds.append(pre + ["-vf", vf, "-sn", "-map_metadata", "-1"] + codec + ["-f", "3gp", target])
    return cmds


def run_ffmpeg(cmd, on_progress, stop_ev, state):
    """Run ffmpeg without a console window; returns (returncode, last message)."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    cmd = cmd[:1] + ["-progress", "pipe:1", "-nostats"] + cmd[1:]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=flags,
                            universal_newlines=True, encoding="utf-8", errors="replace")
    procs = state.setdefault("procs", set())
    procs.add(proc)
    duration = 0.0
    tail = []
    for line in proc.stdout:
        line = line.strip()
        if stop_ev.is_set():
            break
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", line)
        if m and not duration:
            duration = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        elif line.startswith("out_time_us=") or line.startswith("out_time_ms="):
            try:
                t = int(line.split("=", 1)[1]) / 1e6
            except Exception:
                continue
            if duration:
                on_progress(max(0, min(99, int(t * 100 / duration))))
        elif line and not re.match(r"^\w+=", line):
            tail.append(line)
    if stop_ev.is_set() and proc.poll() is None:
        proc.kill()
    proc.wait()
    procs.discard(proc)
    return proc.returncode, (tail[-1] if tail else "ffmpeg error")


class ConvertTab(tk.Frame):
    def __init__(self, master, kind):
        tk.Frame.__init__(self, master)
        self.kind = kind
        self.exts = VIDEO_EXT if kind == "video" else IMAGE_EXT
        self.rows = {}
        self.order = []
        self.counter = 0
        self.stop_ev = threading.Event()
        self.state = {}
        self.worker = None

        top = tk.Frame(self)
        top.pack(fill="x", padx=8, pady=(8, 4))
        tk.Button(top, text="Add Files...", command=self.add_files).pack(side="left")
        tk.Button(top, text="Add Folder...", command=self.add_folder).pack(side="left", padx=6)
        tk.Button(top, text="Remove Selected", command=self.remove_selected).pack(side="left")
        tk.Button(top, text="Clear List", command=self.clear).pack(side="left", padx=6)
        self.sub = tk.BooleanVar(value=True)
        tk.Checkbutton(top, text="Include subfolders", variable=self.sub).pack(side="left", padx=8)

        mid = tk.Frame(self)
        mid.pack(fill="both", expand=True, padx=8)
        self.tree = ttk.Treeview(mid, columns=("name", "folder", "status"), show="headings",
                                 selectmode="extended", height=8)
        for c, label, w in (("name", "File Name", 230), ("folder", "Folder", 260), ("status", "Status", 150)):
            self.tree.heading(c, text=label)
            self.tree.column(c, width=w, anchor="w", stretch=(c != "status"))
        sb = ttk.Scrollbar(mid, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<Delete>", lambda e: self.remove_selected())
        self.tree.bind("<Control-a>", lambda e: (self.tree.selection_set(self.tree.get_children()), "break")[1])

        if kind == "video":
            tk.Label(self, anchor="w", justify="left",
                     text="Output: .3gp  (H.263 video 176x144, 15 fps, AMR audio) - plays on button phones."
                     ).pack(fill="x", padx=10, pady=8)
        else:
            box = tk.LabelFrame(self, text="Resize", padx=8, pady=6)
            box.pack(fill="x", padx=8, pady=6)
            self.mode = tk.StringVar(value="size")
            self.w = tk.StringVar(value="800")
            self.h = tk.StringVar(value="600")
            self.keep = tk.BooleanVar(value=True)
            self.pct = tk.StringVar(value="50")
            self.fmt = tk.StringVar(value="Same as original")
            r1 = tk.Frame(box)
            r1.pack(fill="x", pady=2)
            tk.Radiobutton(r1, text="By size (pixels):", variable=self.mode, value="size").pack(side="left")
            tk.Label(r1, text="Width").pack(side="left", padx=(10, 2))
            tk.Entry(r1, textvariable=self.w, width=7).pack(side="left")
            tk.Label(r1, text="Height").pack(side="left", padx=(10, 2))
            tk.Entry(r1, textvariable=self.h, width=7).pack(side="left")
            tk.Checkbutton(r1, text="Keep aspect ratio", variable=self.keep).pack(side="left", padx=12)
            r2 = tk.Frame(box)
            r2.pack(fill="x", pady=2)
            tk.Radiobutton(r2, text="By percent:", variable=self.mode, value="percent").pack(side="left")
            tk.Entry(r2, textvariable=self.pct, width=7).pack(side="left", padx=(10, 2))
            tk.Label(r2, text="%").pack(side="left")
            r3 = tk.Frame(box)
            r3.pack(fill="x", pady=2)
            tk.Label(r3, text="Output format:").pack(side="left")
            ttk.Combobox(r3, textvariable=self.fmt, values=["Same as original", "JPG", "PNG", "WEBP"],
                         state="readonly", width=16).pack(side="left", padx=8)
            tk.Label(r3, text="(Originals are never changed - a new file ending in _resized is created)"
                     ).pack(side="left", padx=8)

        row = tk.Frame(self)
        row.pack(fill="x", padx=8, pady=4)
        tk.Label(row, text="Save to:").pack(side="left")
        self.save = tk.StringVar(value="")
        tk.Entry(row, textvariable=self.save).pack(side="left", fill="x", expand=True, padx=8)
        tk.Button(row, text="Browse...", command=self.browse_save).pack(side="left")
        tk.Label(self, text="Leave empty to save next to each original file.", anchor="w"
                 ).pack(fill="x", padx=10)

        bot = tk.Frame(self)
        bot.pack(fill="x", padx=8, pady=10)
        self.btn_start = tk.Button(bot, text="Start", width=14, bg=ACCENT, fg="white",
                                   activebackground="#174f94", activeforeground="white",
                                   command=self.start)
        self.btn_start.pack(side="left")
        self.btn_stop = tk.Button(bot, text="Stop", width=10, command=self.stop, state="disabled")
        self.btn_stop.pack(side="left", padx=8)
        tk.Button(bot, text="Open Output Folder", command=self.open_out).pack(side="left")
        self.summary = tk.Label(bot, text="", anchor="e")
        self.summary.pack(side="right")

        self.after(300, self.poll)

    # ---- list handling
    def add_paths(self, paths):
        have = set(r["path"] for r in self.rows.values())
        for p in paths:
            p = os.path.normpath(p)
            if p in have or not os.path.isfile(p):
                continue
            self.counter += 1
            iid = "f%d" % self.counter
            self.rows[iid] = {"path": p, "status": "Waiting", "shown": "Waiting", "out": ""}
            self.order.append(iid)
            self.tree.insert("", "end", iid=iid, values=(os.path.basename(p), os.path.dirname(p), "Waiting"))
            have.add(p)

    def add_files(self):
        pats = " ".join("*" + e for e in self.exts)
        kinds = "Videos" if self.kind == "video" else "Images"
        paths = filedialog.askopenfilenames(parent=self.winfo_toplevel(), title="Select files",
                                            filetypes=[(kinds, pats), ("All files", "*.*")])
        if paths:
            self.add_paths(paths)

    def add_folder(self):
        d = filedialog.askdirectory(parent=self.winfo_toplevel(), title="Select folder")
        if not d:
            return
        found = []
        for root, dirs, files in os.walk(d):
            for f in sorted(files):
                if f.lower().endswith(self.exts):
                    found.append(os.path.join(root, f))
            if not self.sub.get():
                break
        if not found:
            messagebox.showinfo("Convert", "No matching files found in that folder.",
                                parent=self.winfo_toplevel())
        self.add_paths(found)

    def remove_selected(self):
        for iid in self.tree.selection():
            r = self.rows.get(iid)
            if r and r["status"].startswith("Converting"):
                continue
            self.tree.delete(iid)
            self.rows.pop(iid, None)
            if iid in self.order:
                self.order.remove(iid)

    def clear(self):
        if self.is_running():
            return
        self.tree.delete(*self.tree.get_children())
        self.rows.clear()
        self.order.clear()

    def browse_save(self):
        d = filedialog.askdirectory(parent=self.winfo_toplevel(), title="Save to")
        if d:
            self.save.set(os.path.normpath(d))

    def open_out(self):
        d = self.save.get().strip()
        if not d and self.order:
            d = os.path.dirname(self.rows[self.order[0]]["path"])
        try:
            if d and os.path.isdir(d):
                os.startfile(d)
        except Exception:
            pass

    # ---- run
    def is_running(self):
        return self.worker is not None and self.worker.is_alive()

    def stop(self):
        self.stop_ev.set()
        for proc in list(self.state.get("procs", ())):
            try:
                if proc.poll() is None:
                    proc.kill()
            except Exception:
                pass

    def read_options(self):
        top = self.winfo_toplevel()
        if self.kind == "video":
            return {}
        o = {"mode": self.mode.get(), "keep": self.keep.get(), "fmt": self.fmt.get()}
        try:
            if o["mode"] == "percent":
                pct = float(self.pct.get())
                if not 1 <= pct <= 1000:
                    raise ValueError
                o["pct"] = "%g" % pct
            else:
                w = self.w.get().strip()
                h = self.h.get().strip()
                o["w"] = int(w) if w else 0
                o["h"] = int(h) if h else 0
                if o["w"] < 0 or o["h"] < 0 or (not o["w"] and not o["h"]):
                    raise ValueError
                if not o["keep"] and not (o["w"] and o["h"]):
                    messagebox.showwarning("Resize", "Enter both width and height, or tick Keep aspect ratio.",
                                           parent=top)
                    return None
        except ValueError:
            messagebox.showwarning("Resize", "Please enter valid numbers for the size.", parent=top)
            return None
        return o

    def start(self):
        top = self.winfo_toplevel()
        if self.is_running():
            return
        if not FFMPEG:
            messagebox.showerror("Convert", "ffmpeg was not found.", parent=top)
            return
        todo = [i for i in self.order
                if self.rows[i]["status"] in ("Waiting", "Stopped") or self.rows[i]["status"].startswith("Failed")]
        if not todo:
            messagebox.showinfo("Convert", "Add some files first.", parent=top)
            return
        opts = self.read_options()
        if opts is None:
            return
        out = self.save.get().strip()
        if out:
            try:
                os.makedirs(out, exist_ok=True)
            except Exception as e:
                messagebox.showerror("Convert", "Cannot use that folder:\n%s" % e, parent=top)
                return
        for i in todo:
            self.rows[i]["status"] = "Waiting"
        self.stop_ev.clear()
        self.btn_start.config(state="disabled")
        self.btn_stop.config(state="normal")
        self.worker = threading.Thread(target=self.work, args=(todo, opts, out), daemon=True)
        self.worker.start()

    def image_cmd(self, src, target, o):
        # Lanczos = best-quality resize filter (sharp, no blur); accurate rounding + full chroma
        fl = "flags=lanczos+accurate_rnd+full_chroma_int"
        if o["mode"] == "percent":
            vf = "scale=trunc(iw*%s/100):trunc(ih*%s/100):%s" % (o["pct"], o["pct"], fl)
        elif o["w"] and o["h"]:
            vf = ("scale=%d:%d:force_original_aspect_ratio=decrease:%s" % (o["w"], o["h"], fl)) if o["keep"] \
                else "scale=%d:%d:%s" % (o["w"], o["h"], fl)
        elif o["w"]:
            vf = "scale=%d:-1:%s" % (o["w"], fl)
        else:
            vf = "scale=-1:%d:%s" % (o["h"], fl)
        cmd = [FFMPEG, "-y", "-i", src, "-vf", vf, "-map_metadata", "0", "-frames:v", "1"]
        ext = os.path.splitext(target)[1].lower()
        if ext in (".jpg", ".jpeg"):
            cmd += ["-q:v", "1", "-pix_fmt", "yuvj444p"]      # highest JPEG quality, no colour smoothing
        elif ext == ".webp":
            cmd += ["-quality", "100", "-compression_level", "6"]
        elif ext == ".png":
            cmd += ["-compression_level", "9"]                  # PNG is lossless anyway
        return cmd + [target]

    def work(self, todo, opts, out):
        # convert several files at once (batches finish much faster)
        from concurrent.futures import ThreadPoolExecutor
        cpu = os.cpu_count() or 2
        n = max(1, min(3, cpu // 2)) if self.kind == "video" else max(1, min(4, cpu))
        with ThreadPoolExecutor(max_workers=n) as pool:
            for iid in todo:
                pool.submit(self.convert_one, iid, opts, out)

    def convert_one(self, iid, opts, out):
        if self.stop_ev.is_set():
            return
        r = self.rows.get(iid)
        if r is None:
            return
        src = r["path"]
        folder = out or os.path.dirname(src)
        stem, ext = os.path.splitext(os.path.basename(src))
        r["status"] = "Converting..."
        err = ""
        ok = False
        target = ""
        try:
            def prog(p, r=r):
                r["status"] = "Converting %d%%" % p
            if self.kind == "video":
                target = unique_path(os.path.join(folder, stem + ".3gp"))
                cmds = three_gp_attempts(src, target)
            else:
                f = opts["fmt"]
                new_ext = {"JPG": ".jpg", "PNG": ".png", "WEBP": ".webp"}.get(f, ext)
                target = unique_path(os.path.join(folder, stem + "_resized" + new_ext))
                cmds = [self.image_cmd(src, target, opts)]
            for cmd in cmds:
                if os.path.exists(target):
                    try:
                        os.remove(target)
                    except Exception:
                        pass
                rc, err = run_ffmpeg(cmd, prog, self.stop_ev, self.state)
                if self.stop_ev.is_set():
                    break
                if rc == 0 and os.path.exists(target):
                    ok = True
                    break
        except Exception as e:
            err = str(e)
        if self.stop_ev.is_set() and not ok:
            if target and os.path.exists(target):
                try:
                    os.remove(target)
                except Exception:
                    pass
            r["status"] = "Stopped"
            return
        if ok:
            r["status"] = "Done"
            r["out"] = target
        else:
            r["status"] = "Failed: " + err[:60]

    def poll(self):
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        for iid, r in list(self.rows.items()):
            if r["shown"] != r["status"]:
                r["shown"] = r["status"]
                try:
                    self.tree.set(iid, "status", r["status"])
                except Exception:
                    pass
        running = self.is_running()
        self.btn_start.config(state="disabled" if running else "normal")
        self.btn_stop.config(state="normal" if running else "disabled")
        total = len(self.rows)
        done = sum(1 for r in self.rows.values() if r["status"] == "Done")
        bad = sum(1 for r in self.rows.values() if r["status"].startswith("Failed"))
        self.summary.config(text="Total: %d    Done: %d    Failed: %d" % (total, done, bad))
        self.after(300, self.poll)


CONTENT_JS = r'''
(function () {
  if (window.__vdmLoaded) return;
  window.__vdmLoaded = true;
  var host = document.createElement('div');
  host.style.cssText = 'all:initial;position:fixed;left:0;top:0;z-index:2147483647;display:none;';
  var root = host.attachShadow({mode: 'closed'});
  root.innerHTML =
    '<style>' +
    '@keyframes wig{0%{transform:rotate(0) scale(1.08)}20%{transform:rotate(-9deg) scale(1.08)}' +
    '40%{transform:rotate(8deg) scale(1.08)}60%{transform:rotate(-5deg) scale(1.08)}' +
    '80%{transform:rotate(3deg) scale(1.08)}100%{transform:rotate(0) scale(1.08)}}' +
    '#w{position:relative}' +
    '#b{all:initial;display:flex;align-items:center;gap:6px;cursor:pointer;color:#fff;' +
    'font:600 13px "Segoe UI",Arial,sans-serif;padding:7px 14px 7px 10px;border-radius:20px;' +
    'background:linear-gradient(135deg,#2b8cf0,#1565c0);box-shadow:0 3px 10px rgba(0,0,0,.45);' +
    'transition:transform .12s;white-space:nowrap;float:right}' +
    '#b:hover{animation:wig .5s ease-out;transform:scale(1.08)}' +
    '#b:active{transform:scale(.94)}' +
    'svg{width:16px;height:16px}' +
    '#p{display:none;position:absolute;right:0;top:42px;width:460px;max-height:340px;overflow:auto;' +
    'background:#fff;color:#111;border:1px solid #9aa7b8;box-shadow:0 6px 22px rgba(0,0,0,.35);' +
    'font:12.5px "Segoe UI",Arial,sans-serif}' +
    '#h{padding:7px 12px;font-weight:600;color:#1f3b63;background:#e6edf7;border-bottom:1px solid #c5d2e3}' +
    '.row{display:flex;justify-content:space-between;gap:12px;padding:7px 12px;cursor:pointer;border-bottom:1px solid #eef1f6}' +
    '.row:hover{background:#cfe3fb}' +
    '.row span:first-child{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}' +
    '.row span:last-child{color:#444;white-space:nowrap}' +
    '</style>' +
    '<div id="w"><button id="b"><svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.6" ' +
    'stroke-linecap="round" stroke-linejoin="round"><path d="M12 4v11M6.5 10l5.5 5.5 5.5-5.5M5 20h14"/></svg>' +
    '<span id="t">Download</span></button>' +
    '<div id="p"><div id="h"></div><div id="l"></div></div></div>';
  var btn = root.getElementById('b'), label = root.getElementById('t');
  var panel = root.getElementById('p'), phead = root.getElementById('h'), plist = root.getElementById('l');
  var cur = null, hideT = null, onBtn = false, pending = false, busy = false, isOpen = false;

  function mount() {
    var p = document.fullscreenElement || document.documentElement;
    if (host.parentNode !== p) p.appendChild(host);
  }
  function usable(v) {
    var r = v.getBoundingClientRect();
    return r.width >= 200 && r.height >= 110 && r.bottom > 0 && r.top < innerHeight &&
           r.right > 0 && r.left < innerWidth;
  }
  function show(v) {
    cur = v;
    mount();
    host.style.display = 'block';
    var r = v.getBoundingClientRect();
    var w = btn.offsetWidth || 120;
    host.style.left = Math.max(0, Math.min(r.right, innerWidth) - Math.max(w, 250) - 12) + 'px';
    host.style.top = Math.max(0, r.top) + 12 + 'px';
    host.style.width = Math.max(w, 250) + 'px';
  }
  function hide() {
    hideT = null;
    if (!onBtn && !busy && !isOpen) host.style.display = 'none';
  }
  function check(x, y) {
    var vs = document.getElementsByTagName('video'), found = null;
    for (var i = 0; i < vs.length; i++) {
      if (!usable(vs[i])) continue;
      var r = vs[i].getBoundingClientRect();
      if (x >= r.left && x <= r.right && y >= r.top && y <= r.bottom) { found = vs[i]; break; }
    }
    if (found) {
      if (hideT) { clearTimeout(hideT); hideT = null; }
      if (!isOpen) show(found);
    } else if (!onBtn && !isOpen && !hideT) {
      hideT = setTimeout(hide, 900);
    }
  }
  document.addEventListener('mousemove', function (e) {
    if (pending) return;
    pending = true;
    requestAnimationFrame(function () { pending = false; check(e.clientX, e.clientY); });
  }, true);
  document.addEventListener('fullscreenchange', function () { if (host.style.display !== 'none') mount(); });
  window.addEventListener('scroll', function () { if (cur && !isOpen && host.style.display !== 'none') show(cur); }, true);
  document.addEventListener('mousedown', function (e) { if (isOpen && e.target !== host) closePanel(); }, true);
  document.addEventListener('keydown', function (e) { if (isOpen && e.key === 'Escape') closePanel(); }, true);
  btn.addEventListener('mouseenter', function () { onBtn = true; });
  btn.addEventListener('mouseleave', function () { onBtn = false; });

  function pickUrl(v) {
    try {
      if (/(^|\.)facebook\.com$/.test(location.hostname)) {
        var n = v;
        for (var i = 0; i < 14 && n; i++) {
          n = n.parentElement;
          if (!n) break;
          var a = n.querySelector('a[href*="/videos/"],a[href*="/watch/"],a[href*="/reel/"]');
          if (a && a.href) return a.href;
        }
      }
    } catch (e) {}
    return location.href;
  }
  function fmtSize(b) {
    if (!b) return '';
    var mb = b / 1048576;
    return mb >= 1024 ? (mb / 1024).toFixed(2) + ' GB' : mb.toFixed(mb < 10 ? 1 : 0) + ' MB';
  }
  function closePanel() {
    isOpen = false;
    panel.style.display = 'none';
    if (!onBtn && !hideT) hideT = setTimeout(hide, 900);
  }
  function flash(txt) {
    busy = true;
    label.textContent = txt;
    setTimeout(function () { label.textContent = 'Download'; busy = false; if (!onBtn && !isOpen) hide(); }, 2500);
  }
  function addRow(a, b, fn) {
    var d = document.createElement('div');
    d.className = 'row';
    var s1 = document.createElement('span');
    var s2 = document.createElement('span');
    s1.textContent = a;
    s2.textContent = b;
    d.appendChild(s1);
    d.appendChild(s2);
    d.addEventListener('click', function (e) { e.stopPropagation(); fn(); });
    plist.appendChild(d);
  }
  function choose(url, res, fmt, qual, size) {
    closePanel();
    flash('Sending...');
    try {
      chrome.runtime.sendMessage({vdmUrl: url, fmt: fmt, qual: qual, title: res.title, size: size || 0}, function (r) {
        var st = r && r.st;
        flash(st === 'ok' ? '\u2713 Sent to app' : (st === 'err' ? 'Not accepted' : 'Open the app first'));
      });
    } catch (err) {
      flash('Reload the page');
    }
  }
  function openPanel(url) {
    isOpen = true;
    panel.style.display = 'block';
    phead.textContent = 'Finding qualities...';
    plist.innerHTML = '';
    try {
      chrome.runtime.sendMessage({vdmFormats: url}, function (res) {
        if (!isOpen) return;
        if (!res || res.off) { phead.textContent = 'Open the app first'; return; }
        if (!res.ok) { phead.textContent = 'Could not read this video'; return; }
        phead.textContent = 'Download this video';
        var fl = res.formats || [];
        fl.forEach(function (f, i) {
          addRow((i + 1) + '.  MP4 file, quality ' + (f.label === 'Best' ? 'best' : f.label) + '   ' + (res.title || ''),
                 fmtSize(f.size), function () { choose(url, res, 'Video (Auto)', f.label, f.size); });
        });
        addRow((fl.length + 1) + '.  Audio only (MP3)   ' + (res.title || ''), '',
               function () { choose(url, res, 'MP3 Audio', 'Best', 0); });
      });
    } catch (err) {
      phead.textContent = 'Reload the page';
    }
  }
  btn.addEventListener('click', function (e) {
    e.preventDefault();
    e.stopPropagation();
    if (isOpen) { closePanel(); return; }
    if (!cur) return;
    openPanel(pickUrl(cur));
  }, true);
})();
'''


# ---------------------------------------------------------------
# IDM-style windows: download progress and "Download complete"
# ---------------------------------------------------------------
def long_size(n):
    if not n:
        return "—"
    n = float(n)
    for unit, d in (("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if n >= d:
            return "%.3f  %s" % (n / d, unit)
    return "%d  B" % n


def part_totals(info):
    """Expected size of every stream (video, audio) that will be downloaded for one link."""
    out = {}
    dur = info.get("duration") or 0
    for f in info.get("requested_formats") or [info]:
        size = f.get("filesize") or f.get("filesize_approx") or 0
        if not size and f.get("tbr") and dur:
            size = f["tbr"] * 1000 / 8 * dur
        video = f.get("vcodec") not in (None, "none")
        out[str(f.get("format_id"))] = {"total": int(size), "done": 0, "finished": False,
                                        "kind": "Video" if video else "Audio"}
    return out


class PartsPP(PostProcessor):
    """Runs just before downloading, so the progress bar knows the full size from the start."""
    def __init__(self, item):
        super().__init__()
        self.item = item

    def run(self, info):
        self.item.parts = part_totals(info)
        return [], info


def center_window(win, master, dx=0, dy=0):
    win.update_idletasks()
    w, h = win.winfo_reqwidth(), win.winfo_reqheight()
    if master.state() == "normal":
        x = master.winfo_rootx() + (master.winfo_width() - w) // 2
        y = master.winfo_rooty() + (master.winfo_height() - h) // 2
    else:
        x = (win.winfo_screenwidth() - w) // 2
        y = (win.winfo_screenheight() - h) // 2
    win.geometry("+%d+%d" % (max(x + dx, 0), max(y + dy, 0)))


def readonly_entry(master, var, **k):
    return tk.Entry(master, textvariable=var, state="readonly", relief="solid", bd=1,
                    readonlybackground="white", font=("Segoe UI", 9), **k)


class ProgressWindow(tk.Toplevel):
    BAR_H = 16

    def __init__(self, app, it, offset=0):
        super().__init__(app)
        self.app, self.it = app, it
        self.resizable(False, False)
        self._job = None
        F = ("Segoe UI", 9)

        nb = ttk.Notebook(self)
        nb.pack(fill="x", padx=12, pady=(10, 0))
        t1, t2, t3 = tk.Frame(nb), tk.Frame(nb), tk.Frame(nb)
        nb.add(t1, text="Download status")
        nb.add(t2, text="Speed Limiter")
        nb.add(t3, text="Options on completion")

        # --- tab 1: status
        self.url_var = tk.StringVar(value=it.url)
        tk.Entry(t1, textvariable=self.url_var, state="readonly", relief="flat", bd=0, font=F,
                 width=76).grid(row=0, column=0, columnspan=2, sticky="we", padx=10, pady=(8, 2))
        self.vals = {}
        rows = (("status", "Status"), ("size", "File size"), ("done", "Downloaded"),
                ("rate", "Transfer rate"), ("eta", "Time left"), ("resume", "Resume capability"))
        for r, (key, text) in enumerate(rows, 1):
            tk.Label(t1, text=text, font=F, anchor="w").grid(row=r, column=0, sticky="w", padx=10)
            lb = tk.Label(t1, font=F, anchor="w", width=48, fg="#0000aa" if key == "status" else "black")
            lb.grid(row=r, column=1, sticky="w", padx=(30, 10))
            self.vals[key] = lb
        tk.Frame(t1, height=6).grid(row=len(rows) + 1, column=0)

        # --- tab 2: speed limiter (works while the download is running)
        lim = getattr(it, "limit_kbps", None)
        if lim is None:
            lim = int(app.settings.get("limit_kbps", 0) or 0)
        self.lim_on = tk.BooleanVar(value=lim > 0)
        self.lim_var = tk.StringVar(value=str(lim or 500))
        tk.Checkbutton(t2, text="Use Speed Limiter", variable=self.lim_on, font=F,
                       command=self.apply_limit).grid(row=0, column=0, columnspan=3, sticky="w", padx=10, pady=(14, 6))
        tk.Label(t2, text="Maximum download speed", font=F).grid(row=1, column=0, sticky="w", padx=10)
        e = tk.Entry(t2, textvariable=self.lim_var, width=8, font=F)
        e.grid(row=1, column=1, padx=6)
        tk.Label(t2, text="KB/sec", font=F).grid(row=1, column=2, sticky="w")
        self.lim_var.trace_add("write", lambda *_: self.apply_limit())

        # --- tab 3: options on completion
        self.show_done = tk.BooleanVar(value=not app.settings.get("no_done_popup"))
        self.open_done = tk.BooleanVar(value=bool(getattr(it, "open_when_done", False)))
        tk.Checkbutton(t3, text="Show download complete dialog", variable=self.show_done, font=F,
                       command=lambda: app.settings.update({"no_done_popup": not self.show_done.get()})
                       ).pack(anchor="w", padx=10, pady=(14, 4))
        tk.Checkbutton(t3, text="Open the file when this download is complete", variable=self.open_done, font=F,
                       command=lambda: setattr(it, "open_when_done", self.open_done.get())
                       ).pack(anchor="w", padx=10, pady=4)
        tk.Checkbutton(t3, text="Shut down the computer when all downloads are complete",
                       variable=app.shutdown_var, font=F).pack(anchor="w", padx=10, pady=4)

        # --- progress bar, fills from left to right
        self.bar = tk.Canvas(self, height=self.BAR_H, bg="#e6e6e6", bd=0,
                             highlightthickness=1, highlightbackground="#bcbcbc")
        self.bar.pack(fill="x", padx=12, pady=(10, 0))
        self.fill = self.bar.create_rectangle(0, 0, 0, 0, fill="#107c10", width=0)

        bt = tk.Frame(self)
        bt.pack(fill="x", padx=12, pady=(10, 12))
        self.b_details = tk.Button(bt, text="Show details >>", width=18, font=F, command=self.toggle_details)
        self.b_details.pack(side="left", padx=(12, 0))
        tk.Button(bt, text="Cancel", width=10, font=F, command=self.cancel_download).pack(side="right", padx=(0, 20))
        self.b_pause = tk.Button(bt, text="Pause", width=11, font=F, command=self.pause_resume)
        self.b_pause.pack(side="right", padx=(0, 28))

        self.details = tk.Frame(self)
        self.part_view = ttk.Treeview(self.details, columns=("n", "got", "size", "info"), show="headings", height=3)
        for col, text, w in (("n", "Part", 90), ("got", "Downloaded", 140), ("size", "Size", 140), ("info", "Info", 130)):
            self.part_view.heading(col, text=text)
            self.part_view.column(col, width=w, anchor="w")
        self.part_view.pack(fill="x", padx=12, pady=(0, 12))
        self.details_on = False

        self.protocol("WM_DELETE_WINDOW", self.close)      # X only hides this window, download goes on
        center_window(self, app, offset, offset)
        try:
            self.attributes("-topmost", True)          # show above the browser, like IDM
            self.after(2500, lambda: self.winfo_exists() and self.attributes("-topmost", False))
        except Exception:
            pass
        self.lift()
        self.update_view()

    def apply_limit(self):
        try:
            v = max(0, int(self.lim_var.get()))
        except ValueError:
            return
        self.it.limit_kbps = v if self.lim_on.get() else 0

    def toggle_details(self):
        self.details_on = not self.details_on
        if self.details_on:
            self.details.pack(fill="x")
        else:
            self.details.pack_forget()
        self.b_details.config(text="<< Hide details" if self.details_on else "Show details >>")

    def pause_resume(self):
        it = self.it
        if it.status in ("Stopped", "Error"):
            it.tries = 0
            it.status = "Queued"
        else:
            self.app.stop_item(it)
        self.update_view(reschedule=False)

    def cancel_download(self):
        self.app.stop_item(self.it)
        self.it.popup = False
        self.close()

    def close(self):
        self.it.popup_hidden = True
        self.dispose()

    def dispose(self):
        if self._job:
            self.after_cancel(self._job)
            self._job = None
        self.app._prog_wins.pop(self.it.id, None)
        self.destroy()

    def update_view(self, reschedule=True):
        it = self.it
        if it not in self.app.items:
            if it.status == "Completed":                              # auto-removed from the list
                self.app.finish_popup(it)
            else:                                                     # deleted by the user
                self.dispose()
            return
        pct = max(0.0, min(100.0, float(it.pct or 0)))
        name = (it.name or it.title or "video")
        if len(name) > 45:
            name = name[:45] + "..."
        self.title("%d%% %s" % (pct, name))
        stopping = it.status in ACTIVE and it.cancel.is_set()
        parts = getattr(it, "parts", None) or {}
        got = getattr(it, "got", 0)
        if stopping:
            status = "Pausing..."
        elif it.status == "Downloading":
            status = "Receiving data..." if got else "Connecting..."
        elif it.status == "Processing":
            status = "Converting to 3GP..." if it.converting else "Joining / finishing the file..."
        else:
            status = {"Queued": "Waiting to start...", "Stopped": "Paused", "Completed": "Complete",
                      "Error": "Error: " + (it.error or "")[:55]}.get(it.status, it.status)
        running = it.status == "Downloading" and not stopping
        self.vals["status"].config(text=status)
        self.vals["size"].config(text=long_size(it.size))
        self.vals["done"].config(text=("%s  ( %.2f %% )" % (long_size(got), pct)) if got else "—")
        if it.converting:
            self.vals["done"].config(text="%.0f %% converted" % pct)
        self.vals["rate"].config(text=(long_size(it.speed) + "/sec") if running and it.speed else "—")
        self.vals["eta"].config(text=(human_time(it.eta) or "—") if running else "—")
        self.vals["resume"].config(text="Yes")
        self.bar.coords(self.fill, 0, 0, (self.bar.winfo_width() or 1) * pct / 100.0 + 1, self.BAR_H + 2)

        if it.status in ("Stopped", "Error"):
            self.b_pause.config(text="Resume", state="normal")
        else:
            busy = stopping or it.status == "Completed" or (it.status == "Processing" and not it.converting)
            self.b_pause.config(text="Pause", state="disabled" if busy else "normal")

        if self.details_on:
            self.part_view.delete(*self.part_view.get_children())
            for p in list(parts.values()):
                info = "Complete" if p["finished"] else ("Receiving data..." if running and p["done"] else "Waiting")
                self.part_view.insert("", "end", values=(p["kind"], long_size(p["done"]), long_size(p["total"]), info))
        if reschedule:
            self._job = self.after(200, self.update_view)


class CompleteWindow(tk.Toplevel):
    def __init__(self, app, it):
        super().__init__(app)
        self.app, self.it = app, it
        self.title("Download complete")
        self.resizable(False, False)
        F = ("Segoe UI", 9)
        path = it.filepath or ""
        try:
            size = os.path.getsize(path)
        except Exception:
            size = int(it.size or 0)

        top = tk.Frame(self)
        top.pack(fill="x", padx=12, pady=(12, 8))
        icon = tk.Canvas(top, width=36, height=34, highlightthickness=0, bd=0)
        icon.pack(side="left")
        icon.create_polygon(2, 6, 13, 6, 17, 11, 32, 11, 32, 31, 2, 31, fill="#e8b84a", outline="#a87c1c")
        icon.create_rectangle(8, 3, 26, 22, fill="#e8f2ff", outline="#5b87c5")
        icon.create_polygon(2, 31, 8, 17, 35, 17, 30, 31, fill="#ffd86b", outline="#a87c1c")
        tx = tk.Frame(top)
        tx.pack(side="left", padx=10)
        mb = ("%.2f  MB" % (size / 1048576.0)) if size else "—"
        tk.Label(tx, text="Download complete", font=F, anchor="w").pack(anchor="w")
        tk.Label(tx, text="Downloaded %s (%d Bytes)" % (mb, size), font=F, anchor="w").pack(anchor="w")

        self.addr_var = tk.StringVar(value=it.url)
        self.path_var = tk.StringVar(value=path)
        tk.Label(self, text="Address", font=F).pack(anchor="w", padx=12)
        readonly_entry(self, self.addr_var, width=66).pack(fill="x", padx=12, ipady=2)
        tk.Label(self, text="The file saved as", font=F).pack(anchor="w", padx=12, pady=(8, 0))
        readonly_entry(self, self.path_var).pack(fill="x", padx=12, ipady=2)

        bt = tk.Frame(self)
        bt.pack(fill="x", padx=12, pady=(12, 6))
        b_open = tk.Button(bt, text="Open", width=11, font=F, default="active", command=self.open_it)
        b_open.pack(side="left")
        tk.Button(bt, text="Open with...", width=11, font=F, command=self.open_with).pack(side="left", padx=(14, 0))
        tk.Button(bt, text="Open folder", width=11, font=F, command=self.show_folder).pack(side="left", padx=(14, 0))
        tk.Button(bt, text="Close", width=11, font=F, command=self.destroy).pack(side="right")

        self.never = tk.BooleanVar(value=bool(app.settings.get("no_done_popup")))
        tk.Checkbutton(self, text="Don't show this dialog again", variable=self.never, font=F,
                       command=lambda: app.settings.update({"no_done_popup": self.never.get()})
                       ).pack(anchor="w", padx=20, pady=(2, 10))

        self.bind("<Return>", lambda e: self.open_it())
        self.bind("<Escape>", lambda e: self.destroy())
        center_window(self, app)
        try:
            self.attributes("-topmost", True)
            self.after(2500, lambda: self.winfo_exists() and self.attributes("-topmost", False))
        except Exception:
            pass
        self.lift()
        try:
            self.focus_force()
        except Exception:
            pass
        b_open.focus_set()

    def _exists(self):
        if self.it.filepath and os.path.exists(self.it.filepath):
            return True
        messagebox.showinfo("File not found", "The file was moved or deleted.", parent=self)
        return False

    def open_it(self):
        if self._exists():
            try:
                os.startfile(self.it.filepath)
                self.destroy()
            except Exception as e:
                messagebox.showerror("Open", str(e), parent=self)

    def open_with(self):
        if self._exists():
            try:
                subprocess.Popen('rundll32.exe shell32.dll,OpenAs_RunDLL ' + os.path.normpath(self.it.filepath))
                self.destroy()
            except Exception as e:
                messagebox.showerror("Open with", str(e), parent=self)

    def show_folder(self):
        if self._exists():
            try:
                subprocess.Popen('explorer /select,"%s"' % os.path.normpath(self.it.filepath))
                self.destroy()
            except Exception as e:
                messagebox.showerror("Open folder", str(e), parent=self)


class App(BaseTk):
    def __init__(self):
        super().__init__()
        self.title("Video Download Manager v4.2")
        self.geometry("1000x580")
        self.configure(bg=TB_BG)
        self.minsize(820, 440)

        self.items = []
        self.settings = {
            "folder": os.path.join(os.path.expanduser("~"), "Downloads"),
            "max": 3, "fmt": FORMATS[0], "quality": QUALITIES[0],
        }
        self.filter = "all"
        self._shown = None
        self._last_saved = ""
        self._cat_text = {}
        self._expanding = 0
        self._prev = {}
        self._sd_armed = False
        self._sd_base = 0
        self._prog_wins = {}
        self.load_db()
        PROXY[0] = (self.settings.get("proxy") or "").strip()
        self._last_clip = ""
        self._completed_total = 0
        self._fa_armed = False
        self._fa_base = 0
        self._srv = None
        self._in_links = []
        self._in_lock = threading.Lock()

        self.build_style()
        self.build_toolbar()
        self.build_addbar()
        self.build_body()
        self.build_statusbar()

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.bind("<Control-n>", lambda e: self.add_dialog())
        self.bind("<Delete>", lambda e: None if e.widget.winfo_class() in ("Entry", "TEntry", "Text", "TCombobox") else self.remove_selected())
        self.bind("<FocusIn>", self.on_focus)
        self.setup_dnd()
        if self.settings.get("browser_on", True):
            self.start_server(silent=True)
        self.tick()

    # ---------------------------------------------------------- storage
    def load_db(self):
        try:
            with open(DB_FILE, encoding="utf-8") as f:
                data = json.load(f)
            self.settings.update(data.get("settings", {}))
            for k in ("fmt", "quality"):
                self.settings[k] = LEGACY.get(self.settings.get(k), self.settings.get(k))
            if self.settings.get("fmt") not in FORMATS:
                self.settings["fmt"] = FORMATS[0]
            if self.settings.get("quality") not in QUALITIES:
                self.settings["quality"] = QUALITIES[0]
            self.items = [Item.from_dict(d) for d in data.get("items", [])]
        except Exception:
            pass

    def autosave(self):
        data = {"settings": self.settings, "items": [i.to_dict() for i in self.items]}
        text = json.dumps(data, ensure_ascii=False, indent=1)
        if text != self._last_saved:
            try:
                os.makedirs(APP_DIR, exist_ok=True)
                tmp = DB_FILE + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(text)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, DB_FILE)          # replaces in one step: old list stays intact if power is lost
                self._last_saved = text
            except Exception:
                pass

    # ---------------------------------------------------------- UI build
    def build_style(self):
        st = ttk.Style(self)
        for theme in ("vista", "clam"):
            try:
                st.theme_use(theme)
                break
            except Exception:
                pass
        st.configure("Treeview", rowheight=22, font=("Segoe UI", 9), background="white",
                     fieldbackground="white", borderwidth=0)
        st.configure("Treeview.Heading", font=("Segoe UI", 9), padding=3)
        st.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"), padding=4, background=HEADER_BG, foreground="#1f3b63")
        st.map("Treeview", background=[("selected", SELECT_BG)], foreground=[("selected", "#000000")])

    def build_menu(self):
        bar = tk.Menu(self)
        m_tasks = tk.Menu(bar, tearoff=0)
        m_tasks.add_command(label="Add new download   Ctrl+N", command=self.add_dialog)
        m_tasks.add_command(label="Convert...", command=self.convert_dialog)
        m_tasks.add_command(label="Options", command=self.options_dialog)
        m_tasks.add_command(label="Import links from text file...", command=self.import_links)
        m_tasks.add_command(label="Download history", command=self.history_dialog)
        m_tasks.add_command(label="Queues (start / stop time)...", command=self.queues_dialog)
        m_tasks.add_command(label="Auto folders by type...", command=self.category_dialog)
        m_tasks.add_command(label="Browser integration...", command=self.browser_dialog)
        m_tasks.add_command(label="Export list...", command=self.export_list)
        m_tasks.add_command(label="Import list...", command=self.import_list)
        m_tasks.add_command(label="Make .exe file...", command=self.make_exe)
        m_tasks.add_separator()
        m_tasks.add_command(label="Exit", command=self.on_close)
        bar.add_cascade(label="Tasks", menu=m_tasks)

        m_file = tk.Menu(bar, tearoff=0)
        m_file.add_command(label="Open file", command=self.open_file)
        m_file.add_command(label="Open folder", command=self.open_folder)
        m_file.add_command(label="Copy link", command=self.copy_link)
        bar.add_cascade(label="File", menu=m_file)

        m_dl = tk.Menu(bar, tearoff=0)
        m_dl.add_command(label="Resume", command=self.resume_selected)
        m_dl.add_command(label="Resume All (Stopped)", command=self.resume_all)
        m_dl.add_command(label="Stop", command=self.stop_selected)
        m_dl.add_command(label="Stop All", command=self.stop_all)
        m_dl.add_separator()
        m_dl.add_command(label="Select All   Ctrl+A", command=self.select_all)
        m_dl.add_command(label="Delete (list only)   Del", command=self.remove_selected)
        m_dl.add_command(label="Delete Completed", command=self.remove_completed)
        bar.add_cascade(label="Downloads", menu=m_dl)

        m_help = tk.Menu(bar, tearoff=0)
        m_help.add_command(label="About", command=lambda: messagebox.showinfo(
            "About", "Video Download Manager v4\n\nDownload only your own or permitted content."))
        bar.add_cascade(label="Help", menu=m_help)
        self.config(menu=bar)

    def build_toolbar(self):
        bar = tk.Frame(self, bg=TOOLBAR_BG)
        bar.pack(fill="x")
        try:
            self.logo_img = tk.PhotoImage(data=LOGO_B64)
            tk.Label(bar, image=self.logo_img, bg=TOOLBAR_BG).pack(side="left", padx=(8, 10), pady=3)
        except Exception:
            pass
        buttons = [
            ("resume", "⬇", "Resume", "#1f78d1", self.resume_selected),
            ("startall", "▶", "Start All", "#2e9e3e", self.resume_all),
            ("stop", "⏹", "Stop", "#d32f2f", self.stop_selected),
            ("stopall", "✋", "Stop All", "#e53935", self.stop_all),
            ("retry", "↻", "Retry Errors", "#1f78d1", self.retry_errors),
            ("delete", "🗑", "Delete", "#c62828", self.remove_selected),
            ("delcomp", "✔", "Delete Co...", "#2e9e3e", self.remove_completed),
            ("folder", "📂", "Folder", "#f2b01e", self.open_folder),
            ("options", "⚙", "Options", "#4a78c2", self.options_dialog),
        ]
        self.tb = {}
        for key, icon, text, color, cmd in buttons:
            b = ToolBtn(bar, icon, text, color, cmd)
            b.pack(side="left", padx=1, pady=3)
            self.tb[key] = b
        cb = ToolBtn(bar, "⇄", "Convert", "#8b5cf6", self.convert_dialog)
        cb.pack(side="right", padx=8, pady=3)
        bb = ToolBtn(bar, "🌐", "Browser Button", "#0e9aa7", self.quick_setup)
        bb.pack(side="right", padx=1, pady=3)
        tk.Frame(self, height=1, bg=LINE).pack(fill="x")

    def update_toolbar(self):
        sel = self.selected_items()
        live = lambda i: i.status in ACTIVE or i.status == "Queued"
        state = {
            "resume": any(i.status in ("Stopped", "Error") for i in sel),
            "startall": any(i.status == "Stopped" for i in self.items),
            "stop": any(live(i) for i in sel),
            "stopall": any(live(i) for i in self.items),
            "retry": any(i.status == "Error" for i in self.items),
            "delete": bool(sel),
            "delcomp": any(i.status == "Completed" for i in self.items),
        }
        for key, on in state.items():
            self.tb[key].set_enabled(on)

    def build_body(self):
        pan = ttk.PanedWindow(self, orient="horizontal")
        pan.pack(fill="both", expand=True)

        self.cat_imgs = {k: make_cat_icon(k) for k in ("all", "video", "audio", "undone", "done")}
        left = tk.Frame(pan, bg="white", highlightthickness=1, highlightbackground=LINE)
        tk.Label(left, text="Categories", anchor="w", bg=HEADER_BG, fg="#1f3b63", font=("Segoe UI", 9, "bold"),
                 padx=6, pady=3).pack(fill="x")
        self.cat = ttk.Treeview(left, show="tree", selectmode="browse")
        self.cat.pack(fill="both", expand=True)
        for key, label, parent, icon in CATEGORIES:
            self.cat.insert(parent, "end", iid=key, text=" " + label, image=self.cat_imgs[key], open=True, tags=(key,))
            self._cat_text[key] = label
        for key, col in (("all", "#d9a521"), ("video", "#1f78d1"), ("audio", "#d9531e"),
                         ("undone", "#1f78d1"), ("done", "#2e9e3e")):
            self.cat.tag_configure(key, foreground=col)
        self.cat.selection_set("all")
        self.cat.bind("<<TreeviewSelect>>", self.on_category)
        pan.add(left, weight=1)

        right = tk.Frame(pan, highlightthickness=1, highlightbackground=LINE)
        cols = ("name", "fmt", "size", "status", "progress", "speed", "eta", "added", "queue")
        heads = {
            "name": ("File Name", 300), "fmt": ("Format", 90), "size": ("Size", 80),
            "status": ("Status", 110), "progress": ("Progress", 150), "speed": ("Transfer rate", 100),
            "eta": ("Time left", 100), "added": ("Date Added", 120), "queue": ("Queue", 80),
        }
        self.tree = ttk.Treeview(right, columns=cols, show="headings", selectmode="extended")
        for c in cols:
            self.tree.heading(c, text=heads[c][0])
            self.tree.column(c, width=heads[c][1], anchor="w", stretch=(c == "name"))
        sb = ttk.Scrollbar(right, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.tag_configure("Completed", foreground="#2e7d32")     # green  - finished
        self.tree.tag_configure("Error", foreground="#c62828")         # red    - failed
        self.tree.tag_configure("Downloading", foreground="#1565c0")   # blue   - downloading (blue progress bar)
        self.tree.tag_configure("Processing", foreground="#e07b00")    # orange - converting
        self.tree.tag_configure("Queued", foreground="#000000")
        self.tree.tag_configure("Stopped", foreground="#000000")
        self.tree.tag_configure("even", background="#ffffff")
        self.tree.tag_configure("odd", background=STRIPE_BG)
        pan.add(right, weight=5)

        self.tree.bind("<Double-1>", self.on_double)
        self._drag_anchor = None
        self.tree.bind("<ButtonPress-1>", self.on_press, add="+")
        self.tree.bind("<B1-Motion>", self.on_drag)
        self.tree.bind("<ButtonRelease-1>", lambda e: setattr(self, "_drag_anchor", None), add="+")
        self.tree.bind("<Control-a>", self.select_all)
        self.tree.bind("<Control-A>", self.select_all)
        self.bind_all("<Control-KeyPress>", self.on_ctrl_key, add="+")   # keycode 65 = A key on any layout
        self.tree.bind("<Button-3>", self.on_right_click)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.update_status_bar())

        self.menu = tk.Menu(self, tearoff=0)
        self.menu.add_command(label="Open File", command=self.open_file)
        self.menu.add_command(label="Open Folder", command=self.open_folder)
        self.menu.add_separator()
        self.menu.add_command(label="Select All", command=self.select_all)
        self.menu.add_command(label="Resume", command=self.resume_selected)
        self.menu.add_command(label="Stop", command=self.stop_selected)
        self.menu.add_command(label="Copy Link", command=self.copy_link)
        self.menu.add_command(label="Error Details", command=self.show_error)
        self.menu.add_separator()
        self.menu.add_command(label="Move to Top", command=lambda: self.move_selected("top"))
        self.menu.add_command(label="Move Up", command=lambda: self.move_selected("up"))
        self.menu.add_command(label="Move Down", command=lambda: self.move_selected("down"))
        self.menu.add_command(label="Move to Bottom", command=lambda: self.move_selected("bottom"))
        self.menu.add_separator()
        self.menu.add_command(label="Delete (from list only)", command=self.remove_selected)
        self.menu.add_separator()
        self.q_menu = tk.Menu(self.menu, tearoff=0)
        self.menu.add_cascade(label="Send to queue", menu=self.q_menu)

    def build_statusbar(self):
        self.sbar = tk.Label(self, text="", anchor="w", bg=HEADER_BG, fg="#1f3b63", padx=10, pady=4,
                             font=("Segoe UI", 9))
        self.sbar.pack(fill="x", side="bottom")

    # ---------------------------------------------------------- helpers
    def selected_items(self):
        ids = set(self.tree.selection())
        return [i for i in self.items if i.id in ids]

    def match(self, it):
        f = self.filter
        if f == "all":
            return True
        if f == "video":
            return not it.is_audio
        if f == "audio":
            return it.is_audio
        if f == "done":
            return it.status == "Completed"
        if f == "undone":
            return it.status != "Completed"
        return True

    def row(self, it):
        name = it.title or it.url
        bar_n = int(it.pct // 10)
        progress = "%s %d%%" % ("█" * bar_n + "░" * (10 - bar_n), int(it.pct))
        speed = (human_size(it.speed) + "/s") if (it.status == "Downloading" and it.speed) else ""
        eta = human_time(it.eta) if it.status == "Downloading" else ""
        if it.status == "Processing" and it.converting:
            status = "Converting %d%%" % int(it.pct)
        else:
            status = STATUS_TEXT.get(it.status, it.status)
        return (name, it.fmt, human_size(it.size), status,
                progress, speed, eta, it.added, it.queue)

    def on_category(self, _e=None):
        sel = self.cat.selection()
        if sel:
            self.filter = sel[0]
            self._shown = None

    # ---------------------------------------------------------- main loop
    def tick(self):
        try:
            self.schedule()
            self.ensure_popups()
            self.refresh()
            self.notify_changes()
            self.auto_features()
            self.check_shutdown()
            self.autosave()
        except Exception as e:
            print("tick error:", e)
        self.after(400, self.tick)

    def schedule(self):
        ts = self.settings.get("schedule_ts", 0) or 0
        if ts:
            if time.time() < ts:
                return                       # waiting for the chosen start time
            self.settings["schedule_ts"] = 0
        active = sum(1 for i in self.items if i.status in ACTIVE)
        limit = int(self.settings.get("max", 3))
        for it in self.items:
            if active >= limit:
                break
            if it.status == "Queued" and self.queue_allowed(it.queue):
                self.start_item(it)
                active += 1

    def refresh(self):
        visible = [i for i in self.items if self.match(i)]
        ids = [i.id for i in visible]
        if ids != self._shown:
            keep = set(self.tree.selection())
            self.tree.delete(*self.tree.get_children())
            for n, it in enumerate(visible):
                self.tree.insert("", "end", iid=it.id, values=self.row(it),
                                 tags=(it.status, "odd" if n % 2 else "even"))
            sel = [i for i in ids if i in keep]
            if sel:
                self.tree.selection_set(sel)
            self._shown = ids
        else:
            for n, it in enumerate(visible):
                self.tree.item(it.id, values=self.row(it), tags=(it.status, "odd" if n % 2 else "even"))

        counts = {
            "all": len(self.items),
            "video": sum(1 for i in self.items if not i.is_audio),
            "audio": sum(1 for i in self.items if i.is_audio),
            "done": sum(1 for i in self.items if i.status == "Completed"),
            "undone": sum(1 for i in self.items if i.status != "Completed"),
        }
        for key, label, parent, icon in CATEGORIES:
            text = " %s (%d)" % (label, counts[key])
            if self.cat.item(key, "text") != text:
                self.cat.item(key, text=text)
        self.update_status_bar()

    def update_status_bar(self):
        total = len(self.items)
        act = sum(1 for i in self.items if i.status in ACTIVE)
        done = sum(1 for i in self.items if i.status == "Completed")
        speed = sum(i.speed or 0 for i in self.items if i.status == "Downloading")
        text = "Total: %d    Downloading: %d    Complete: %d" % (total, act, done)
        if speed:
            text += "    Speed: %s/s" % human_size(speed)
        sel = self.selected_items()
        if len(sel) == 1 and sel[0].status == "Error" and sel[0].error:
            text += "    |    Error: " + sel[0].error[:140]
        if self._expanding:
            text += "    |    Reading playlist..."
        ts = self.settings.get("schedule_ts", 0) or 0
        if ts and time.time() < ts:
            text += "    |    Scheduled start: " + datetime.fromtimestamp(ts).strftime("%H:%M")
        self.sbar.config(text=text)
        self.update_toolbar()

    # ---------------------------------------------------------- actions
    # ---------------------------------------------------------- inline Add URL bar
    def build_addbar(self):
        BG = PANE_BG
        bar = tk.Frame(self, bg=BG, highlightthickness=1, highlightbackground=LINE)
        bar.pack(fill="x")
        self.add_bar = bar

        self.url_var = tk.StringVar()
        self.fmt_var = tk.StringVar(value=self.settings.get("fmt", FORMATS[0]))
        self.qual_var = tk.StringVar(value=self.settings.get("quality", QUALITIES[0]))
        self.folder_var = tk.StringVar(value=self.settings.get("folder"))
        self.sub_var = tk.StringVar(value="")
        self.type_var = tk.StringVar(value="Single video")

        r1 = tk.Frame(bar, bg=BG)
        r1.pack(fill="x", padx=8, pady=(6, 2))
        tk.Label(r1, text="Link:", bg=BG, font=("Segoe UI", 9)).pack(side="left")
        self.url_entry = tk.Entry(r1, textvariable=self.url_var, font=("Segoe UI", 10))
        self.url_entry.pack(side="left", fill="x", expand=True, padx=6, ipady=2)
        self.url_entry.bind("<Return>", lambda e: self.add_inline())
        tk.Button(r1, text="Paste", width=7, command=self.paste_url).pack(side="left")
        tk.Button(r1, text="Add", width=10, bg=ACCENT, fg="white", font=("Segoe UI", 9, "bold"),
                  command=self.add_inline).pack(side="left", padx=(6, 0))

        r2 = tk.Frame(bar, bg=BG)
        r2.pack(fill="x", padx=8, pady=2)
        tk.Label(r2, text="Format:", bg=BG, font=("Segoe UI", 9)).pack(side="left")
        ttk.Combobox(r2, textvariable=self.fmt_var, values=FORMATS, state="readonly",
                     width=12).pack(side="left", padx=(4, 10))
        tk.Label(r2, text="Quality:", bg=BG, font=("Segoe UI", 9)).pack(side="left")
        self.qual_cb = ttk.Combobox(r2, textvariable=self.qual_var, values=QUALITIES, state="readonly", width=7)
        self.qual_cb.pack(side="left", padx=(4, 10))

        def _fmt_changed(*_a):
            self.qual_cb.config(state="disabled" if "Audio" in self.fmt_var.get() else "readonly")
        self.fmt_var.trace_add("write", _fmt_changed)
        _fmt_changed()
        tk.Label(r2, text="Link type:", bg=BG, font=("Segoe UI", 9)).pack(side="left")
        ttk.Combobox(r2, textvariable=self.type_var, values=("Single video", "Playlist"),
                     state="readonly", width=12).pack(side="left", padx=(4, 10))
        self.shutdown_var = tk.BooleanVar(value=False)
        tk.Checkbutton(r2, text="Shut down PC when all downloads finish", variable=self.shutdown_var,
                       bg=BG, activebackground=BG, font=("Segoe UI", 9)).pack(side="left")

        r3 = tk.Frame(bar, bg=BG)
        r3.pack(fill="x", padx=8, pady=(2, 6))
        tk.Label(r3, text="Save to:", bg=BG, font=("Segoe UI", 9)).pack(side="left")
        tk.Entry(r3, textvariable=self.folder_var, font=("Segoe UI", 9)).pack(
            side="left", fill="x", expand=True, padx=(4, 4))
        tk.Button(r3, text="Browse...", command=self.browse_folder).pack(side="left")
        tk.Label(r3, text="Queue:", bg=BG, font=("Segoe UI", 9)).pack(side="left", padx=(10, 2))
        self.queue_var = tk.StringVar(value="Main")
        self.queue_cb = ttk.Combobox(r3, textvariable=self.queue_var, values=self.queue_names(), state="readonly", width=9)
        self.queue_cb.pack(side="left")
        self.queue_var.trace_add("write", lambda *a: CUR_QUEUE.__setitem__(0, self.queue_var.get() or "Main"))
        tk.Label(r3, text="When finished:", bg=BG, font=("Segoe UI", 9)).pack(side="left", padx=(10, 2))
        self.finish_var = tk.StringVar(value="Nothing")
        ttk.Combobox(r3, textvariable=self.finish_var, values=("Nothing", "Sleep", "Restart", "Hibernate", "Close program"),
                     state="readonly", width=12).pack(side="left")

        self.q_info = tk.Label(bar, text="", anchor="w", bg=BG, fg="#555555", font=("Segoe UI", 9))
        self.q_info.pack(fill="x", padx=8, pady=(0, 4))
        self._q_after = None
        self._q_id = 0
        self._q_cache = {}
        self.url_var.trace_add("write", lambda *a: self._schedule_quality())
        self.type_var.trace_add("write", lambda *a: self._schedule_quality())

    def paste_url(self):
        try:
            clip = self.clipboard_get()
        except tk.TclError:
            return
        links = re.findall(r"https?://[^\s,]+", clip)
        if links:
            self.url_var.set("  ".join(links))
            self.url_entry.focus_set()
            self.url_entry.icursor("end")

    def browse_folder(self):
        d = filedialog.askdirectory(parent=self, initialdir=self.folder_var.get() or None)
        if d:
            self.folder_var.set(d)

    def _schedule_quality(self):
        if self._q_after:
            try:
                self.after_cancel(self._q_after)
            except Exception:
                pass
        self._q_after = self.after(700, self.detect_quality)

    def _set_quality_values(self, values, info):
        self.qual_cb.config(values=values)
        if self.qual_var.get() not in values:
            self.qual_var.set("Best")
        self.q_info.config(text=info)

    def detect_quality(self):
        """Read the link in the background and show only the qualities this video / playlist really has."""
        self._q_after = None
        m = re.findall(r"https?://[^\s,]+", self.url_var.get())
        if not m:
            self._q_id += 1
            self._set_quality_values(QUALITIES, "")
            return
        url = m[0]
        playlist = self.type_var.get() == "Playlist"
        key = (url, playlist)
        if key in self._q_cache:
            self._apply_quality(self._q_cache[key])
            return
        self._q_id += 1
        my_id = self._q_id
        self.q_info.config(text="Checking available quality...")

        def work():
            try:
                heights = probe_qualities(url, playlist)
            except Exception:
                heights = None
            self.after(0, lambda: done(heights))

        def done(heights):
            if my_id != self._q_id:
                return                       # link changed meanwhile
            if heights:
                self._q_cache[key] = heights
            self._apply_quality(heights)

        threading.Thread(target=work, daemon=True).start()

    def _apply_quality(self, heights):
        labels = labels_from_heights(heights or [])
        if not labels:
            self._set_quality_values(QUALITIES, "Could not read quality for this link - showing all options.")
            return
        self._set_quality_values(["Best"] + labels, "Available quality for this link: " + ", ".join(labels))

    def add_dialog(self):
        """Add URL button / Ctrl+N: no popup any more - just jump to the link box on the main screen."""
        if not self.url_var.get().strip():
            self.paste_url()
        self.url_entry.focus_set()
        self.url_entry.selection_range(0, "end")

    def ask_folder(self, default, count):
        """Small window shown every time links are added: pick where they should be saved. None = cancelled."""
        dlg = tk.Toplevel(self)
        dlg.title("Save to which folder?")
        dlg.transient(self)
        dlg.resizable(False, False)
        dlg.grab_set()
        res = {"v": None}
        var = tk.StringVar(value=default)

        tk.Label(dlg, anchor="w", font=("Segoe UI", 10, "bold"),
                 text="Where do you want to save %s?" % ("this link" if count == 1 else "these %d links" % count)
                 ).pack(fill="x", padx=14, pady=(14, 2))
        tk.Label(dlg, anchor="w", fg="#555555",
                 text="Press OK to use this folder, or Browse to choose another one."
                 ).pack(fill="x", padx=14)
        row = tk.Frame(dlg)
        row.pack(fill="x", padx=14, pady=10)
        ent = tk.Entry(row, textvariable=var, width=58, font=("Segoe UI", 9))
        ent.pack(side="left", fill="x", expand=True, padx=(0, 6), ipady=2)

        def browse():
            d = filedialog.askdirectory(parent=dlg, initialdir=var.get() or None)
            if d:
                var.set(os.path.normpath(d))

        tk.Button(row, text="Browse...", command=browse).pack(side="left")

        def ok(_e=None):
            v = var.get().strip()
            if not v:
                messagebox.showwarning("Folder", "Please choose a folder.", parent=dlg)
                return
            res["v"] = v
            dlg.destroy()

        btns = tk.Frame(dlg)
        btns.pack(fill="x", padx=14, pady=(0, 14))
        tk.Button(btns, text="OK", width=14, bg=ACCENT, fg="white", font=("Segoe UI", 9, "bold"),
                  command=ok).pack(side="left")
        tk.Button(btns, text="Cancel", width=10, command=dlg.destroy).pack(side="right")
        dlg.bind("<Return>", ok)
        dlg.bind("<Escape>", lambda e: dlg.destroy())
        try:
            self.update_idletasks()
            dlg.update_idletasks()
            x = self.winfo_rootx() + (self.winfo_width() - dlg.winfo_reqwidth()) // 2
            y = self.winfo_rooty() + (self.winfo_height() - dlg.winfo_reqheight()) // 3
            dlg.geometry("+%d+%d" % (max(x, 0), max(y, 0)))
        except Exception:
            pass
        ent.focus_set()
        ent.icursor("end")
        self.wait_window(dlg)
        return res["v"]

    def add_inline(self):
        urls = re.findall(r"https?://[^\s,]+", self.url_var.get())
        if not urls:
            messagebox.showwarning("No Link", "Please enter a valid link (http...).", parent=self)
            self.url_entry.focus_set()
            return
        if len(urls) == 1 and self.type_var.get() == "Single video":
            self.quality_popup(urls[0])                 # quality + size list, then the Download File Info window
            self.url_var.set("")
            self.url_entry.focus_set()
            return
        fmt, qual = self.fmt_var.get(), self.qual_var.get()
        default = self.folder_var.get().strip() or os.path.join(os.path.expanduser("~"), "Downloads")
        base = self.ask_folder(default, len(urls))      # asks every time; OK = chosen (or current) folder
        if not base:
            return                                      # cancelled: link stays in the box, nothing added
        start = True                      # downloads always start as soon as they are added
        self.settings.update({"fmt": fmt, "quality": qual, "folder": default})
        name = re.sub(r'[<>:"/\\|?*]', "_", self.sub_var.get()).strip().strip(".")
        folder = os.path.join(base, name) if name else base
        mode = "playlist" if self.type_var.get() == "Playlist" else "single"
        status = "Queued" if start else "Stopped"
        have = {link_key(i.url) for i in self.items}
        dups = 0
        for u in urls:
            has_video_id = bool(re.search(r"[?&]v=[\w-]{6,}", u))
            if mode == "playlist" or (mode == "auto" and is_playlist(u) and not has_video_id):
                self.expand_playlist(u, fmt, qual, folder, start)     # reads playlist in background, adds every video
            else:
                if link_key(u) in have:
                    dups += 1                         # already in the list
                    continue
                if link_key(u) in self.settings.get("done_links", []):
                    if not messagebox.askyesno("Already downloaded", "This video was downloaded before:\n%s\n\nDownload it again?" % u[:100]):
                        continue
                have.add(link_key(u))
                self.items.append(Item(u, fmt, qual, folder, status))
        if dups:
            messagebox.showinfo("Already in list", "%d link(s) are already in your list and were not added again.\n"
                                "(Delete the old one from the list first if you want to download it again.)" % dups)
        self._shown = None
        self.url_var.set("")
        self.sub_var.set("")
        self.url_entry.focus_set()

    def add_dialog_popup(self):
        """Old popup version (kept, no longer used by the buttons)."""
        dlg = tk.Toplevel(self)
        dlg.title("Add New Download")
        dlg.transient(self)
        dlg.geometry("580x470")
        dlg.grab_set()

        tk.Label(dlg, text="Video or playlist link (one per line for multiple links):").pack(anchor="w", padx=12, pady=(12, 4))
        txt = tk.Text(dlg, height=5, wrap="none")
        txt.pack(fill="x", padx=12)
        try:
            clip = self.clipboard_get().strip()
            if clip.lower().startswith("http"):
                txt.insert("1.0", clip)
        except tk.TclError:
            pass
        txt.focus_set()

        def paste():
            try:
                txt.delete("1.0", "end")
                txt.insert("1.0", self.clipboard_get().strip())
            except tk.TclError:
                pass

        tk.Button(dlg, text="Paste from Clipboard", command=paste).pack(anchor="w", padx=12, pady=4)

        link_type = tk.StringVar(value="auto")
        trow = tk.Frame(dlg)
        trow.pack(fill="x", padx=12, pady=2)
        tk.Label(trow, text="Link type:").pack(side="left")
        for val, label in (("auto", "Auto detect"), ("single", "Single video"), ("playlist", "Playlist")):
            tk.Radiobutton(trow, text=label, variable=link_type, value=val).pack(side="left", padx=(8, 0))

        fmt = tk.StringVar(value=self.settings.get("fmt", FORMATS[0]))
        qual = tk.StringVar(value=self.settings.get("quality", QUALITIES[0]))
        folder = tk.StringVar(value=self.settings.get("folder"))

        row = tk.Frame(dlg)
        row.pack(fill="x", padx=12, pady=6)
        tk.Label(row, text="Format:").pack(side="left")
        ttk.Combobox(row, textvariable=fmt, values=FORMATS, state="readonly", width=14).pack(side="left", padx=8)
        tk.Label(row, text="Quality:").pack(side="left")
        ttk.Combobox(row, textvariable=qual, values=QUALITIES, state="readonly", width=8).pack(side="left", padx=8)

        row2 = tk.Frame(dlg)
        row2.pack(fill="x", padx=12, pady=6)
        tk.Label(row2, text="Save to:").pack(side="left")
        tk.Entry(row2, textvariable=folder).pack(side="left", fill="x", expand=True, padx=8)

        def browse():
            d = filedialog.askdirectory(parent=dlg)
            if d:
                folder.set(d)

        tk.Button(row2, text="Browse...", command=browse).pack(side="left")

        row3 = tk.Frame(dlg)
        row3.pack(fill="x", padx=12, pady=(0, 2))
        tk.Label(row3, text="New folder name:").pack(side="left")
        sub = tk.StringVar(value="")
        tk.Entry(row3, textvariable=sub).pack(side="left", fill="x", expand=True, padx=8)
        tk.Label(dlg, anchor="w", fg="#555555",
                 text="Optional. Leave empty to save directly in the folder above. "
                      "If filled, a new folder is created inside it for this link's videos."
                 ).pack(fill="x", padx=12)

        def submit():
            urls = [u.strip() for u in txt.get("1.0", "end").splitlines() if u.strip()]
            urls = [u for u in urls if u.lower().startswith("http")]
            if not urls:
                messagebox.showwarning("No Link", "Please enter a valid link (http...).", parent=dlg)
                return
            self.settings.update({"fmt": fmt.get(), "quality": qual.get(), "folder": folder.get()})
            f, q, d, lt = fmt.get(), qual.get(), folder.get(), link_type.get()
            name = re.sub(r'[<>:"/\\|?*]', "_", sub.get()).strip().strip(".")
            if name:
                d = os.path.join(d, name)      # separate folder only for this batch; saved default stays the same
            dlg.destroy()
            self.confirm_dialog(urls, f, q, d, lt)     # nothing is downloaded until you press Start Download

        btns = tk.Frame(dlg)
        btns.pack(fill="x", padx=12, pady=14)
        tk.Button(btns, text="OK", width=16, bg=ACCENT, fg="white", command=submit).pack(side="left")
        tk.Button(btns, text="Cancel", width=10, command=dlg.destroy).pack(side="right")

    def confirm_dialog(self, urls, fmt, qual, folder, mode="auto"):
        """IDM-style 'Download File Info' window: shows what was found, then Start / Later / Cancel."""
        dlg = tk.Toplevel(self)
        dlg.title("Download File Info")
        dlg.transient(self)
        dlg.geometry("720x470")
        dlg.minsize(560, 380)
        dlg.grab_set()

        info = tk.Label(dlg, text="Reading link...", anchor="w")
        info.pack(fill="x", padx=12, pady=(10, 2))
        tk.Label(dlg, anchor="w", text="Format: %s     Quality: %s     Save to: %s" % (fmt, qual, folder)
                 ).pack(fill="x", padx=12)

        mid = tk.Frame(dlg)
        mid.pack(fill="both", expand=True, padx=12, pady=8)
        tree = ttk.Treeview(mid, columns=("title", "length"), show="headings", selectmode="extended")
        tree.heading("title", text="File Name")
        tree.heading("length", text="Length")
        tree.column("title", width=520, anchor="w")
        tree.column("length", width=80, anchor="w", stretch=False)
        sb = ttk.Scrollbar(mid, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        tree.bind("<Control-a>", lambda e: (tree.selection_set(tree.get_children()), "break")[1])

        state = {"entries": [], "done": False, "errors": [], "final": False}

        def work():
            for url in urls:
                try:
                    if mode == "playlist" or (mode == "auto" and is_playlist(url)):
                        opts = {"quiet": True, "no_warnings": True, "no_color": True, "skip_download": True,
                                "extract_flat": "in_playlist", "noplaylist": False}
                        with yt_dlp.YoutubeDL(opts) as ydl:
                            inf = ydl.extract_info(url, download=False)
                        got = 0
                        for e in (inf.get("entries") or []):
                            if not e:
                                continue
                            title = e.get("title") or ""
                            if title.startswith("[Private") or title.startswith("[Deleted"):
                                continue
                            u = e.get("url") or e.get("webpage_url") or ""
                            if u and not u.startswith("http"):
                                u = "https://www.youtube.com/watch?v=" + u
                            if u:
                                state["entries"].append((u, title, fmt_length(e.get("duration")), e.get("id") or ""))
                                got += 1
                        if got:
                            continue
                    opts = {"quiet": True, "no_warnings": True, "no_color": True,
                            "skip_download": True, "noplaylist": True}
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        inf = ydl.extract_info(url, download=False)
                    state["entries"].append((url, inf.get("title") or url, fmt_length(inf.get("duration")),
                                             inf.get("id") or ""))
                except Exception as ex:
                    state["entries"].append((url, url, "", ""))
                    state["errors"].append(clean_error(ex))
            state["done"] = True

        threading.Thread(target=work, daemon=True).start()

        def finish(start):
            sel = [int(i) for i in tree.selection()]
            if not sel:
                messagebox.showwarning("Download", "Select at least one item.", parent=dlg)
                return
            for i in sorted(sel):
                u, t, d, v = state["entries"][i]
                it = Item(u, fmt, qual, folder, "Queued" if start else "Stopped")
                it.title = t if t != u else ""
                it.popup = start
                self.items.append(it)
            self._shown = None
            dlg.destroy()

        btns = tk.Frame(dlg)
        btns.pack(fill="x", padx=12, pady=(0, 14))
        b_start = tk.Button(btns, text="Start Download", width=16, bg=ACCENT, fg="white",
                            state="disabled", command=lambda: finish(True))
        b_start.pack(side="left")
        b_later = tk.Button(btns, text="Download Later", width=14, state="disabled",
                            command=lambda: finish(False))
        b_later.pack(side="left", padx=8)
        b_all = tk.Button(btns, text="Select All", width=10,
                          command=lambda: tree.selection_set(tree.get_children()))
        b_all.pack(side="left")
        tk.Button(btns, text="Cancel", width=10, command=dlg.destroy).pack(side="right")

        shown = [0]

        def poll():
            try:
                if not dlg.winfo_exists():
                    return
            except Exception:
                return
            ents = list(state["entries"])
            while shown[0] < len(ents):
                i = shown[0]
                u, t, d, v = ents[i]
                tree.insert("", "end", iid=str(i), values=(t or u, d))
                shown[0] += 1
            if not state["done"]:
                info.config(text="Reading link...  (%d found)" % len(ents))
            elif not state["final"]:
                state["final"] = True
                # a single video picked out of a playlist link: select only that one
                want = set()
                for u in (urls if mode == "auto" else []):
                    m = re.search(r"[?&]v=([\w-]{6,})", u)
                    if m:
                        want.add(m.group(1))
                pick = [str(i) for i, e in enumerate(ents) if e[3] in want]
                tree.selection_set(pick if pick else tree.get_children())
                text = "%d item(s) found. Select what you want to download." % len(ents)
                if state["errors"]:
                    text += "   (some links could not be read)"
                info.config(text=text)
                b_start.config(state="normal")
                b_later.config(state="normal")
            dlg.after(200, poll)

        poll()

    def expand_playlist(self, url, fmt, qual, folder, start):
        """Read a playlist in the background and add every video as its own item (retries if some are missing)."""
        self._expanding += 1
        result = {}

        def read_once():
            opts = {"quiet": True, "no_warnings": True, "no_color": True, "skip_download": True,
                    "extract_flat": "in_playlist", "noplaylist": False, "ignoreerrors": True,
                    "extractor_retries": 5, "socket_timeout": 30}
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
            links, skipped = [], 0
            seen = set()
            for e in ((info or {}).get("entries") or []):
                if not e:
                    skipped += 1                      # video is deleted / blocked, YouTube gives nothing for it
                    continue
                title = e.get("title") or ""
                if title.startswith("[Private") or title.startswith("[Deleted"):
                    skipped += 1
                    continue
                u = e.get("url") or e.get("webpage_url") or ""
                if u and not u.startswith("http"):
                    u = "https://www.youtube.com/watch?v=" + u
                if u and u not in seen:
                    seen.add(u)
                    links.append((u, title))
            return links, skipped, (info or {}).get("playlist_count")

        def work():
            best = ([], 0, None)
            try:
                for attempt in range(3):              # a playlist is sometimes read incompletely - try again
                    try:
                        got = read_once()
                    except Exception as ex:
                        result["error"] = clean_error(ex)
                        time.sleep(2)
                        continue
                    if len(got[0]) > len(best[0]):
                        best = got
                    total = got[2]
                    if got[0] and (not total or len(got[0]) + got[1] >= total):
                        break
                    time.sleep(2)
                result["links"], result["skipped"], result["total"] = best
            except Exception as ex:
                result["error"] = clean_error(ex)
            self.after(0, done)

        def done():
            self._expanding = max(0, self._expanding - 1)
            links = result.get("links")
            if links:
                have = {link_key(i.url) for i in self.items}
                dup = 0
                old = 0
                for u, title in links:
                    if link_key(u) in have:
                        dup += 1
                        continue
                    have.add(link_key(u))
                    if link_key(u) in self.settings.get("done_links", []):
                        old += 1
                        continue
                    it = Item(u, fmt, qual, folder, "Queued" if start else "Stopped")
                    it.title = title
                    self.items.append(it)
                if dup or old:
                    messagebox.showinfo("Playlist", "%d video(s) already in your list and %d downloaded before were skipped." % (dup, old))
                total = result.get("total") or 0
                if total and len(links) < total:
                    messagebox.showinfo("Playlist", "Playlist has %d videos.\n%d added.\n%d could not be added "
                                        "(private, deleted or blocked by YouTube)." % (total, len(links), total - len(links)))
            else:
                self.items.append(Item(url, fmt, qual, folder, "Queued" if start else "Stopped"))
                if result.get("error"):
                    messagebox.showwarning("Playlist", "Could not read the playlist:\n" + result["error"][:300])
            self._shown = None

        threading.Thread(target=work, daemon=True).start()

    def convert_dialog(self):
        dlg = getattr(self, "_conv", None)
        try:
            if dlg is not None and dlg.winfo_exists():
                dlg.deiconify()
                dlg.lift()
                return
        except Exception:
            pass
        dlg = tk.Toplevel(self)
        dlg.title("Convert")
        dlg.geometry("780x580")
        dlg.minsize(680, 520)
        dlg.transient(self)
        nb = ttk.Notebook(dlg)
        nb.pack(fill="both", expand=True, padx=6, pady=6)
        tabs = [ConvertTab(nb, "video"), ConvertTab(nb, "image")]
        nb.add(tabs[0], text="Video to 3GP")
        nb.add(tabs[1], text="Image Resize")

        def close():
            if any(t.is_running() for t in tabs):
                if not messagebox.askyesno("Convert", "A conversion is running. Stop it and close?", parent=dlg):
                    return
                for t in tabs:
                    t.stop()
            dlg.destroy()

        dlg.protocol("WM_DELETE_WINDOW", close)
        self._conv = dlg
        self._conv_tabs = tabs

    def options_dialog(self):
        dlg = tk.Toplevel(self)
        dlg.title("Options")
        dlg.transient(self)
        dlg.geometry("560x780")
        dlg.grab_set()
        folder = tk.StringVar(value=self.settings.get("folder"))
        mx = tk.IntVar(value=int(self.settings.get("max", 3)))

        r1 = tk.Frame(dlg)
        r1.pack(fill="x", padx=12, pady=12)
        tk.Label(r1, text="Default folder:").pack(side="left")
        tk.Entry(r1, textvariable=folder).pack(side="left", fill="x", expand=True, padx=8)

        def browse():
            d = filedialog.askdirectory(parent=dlg)
            if d:
                folder.set(d)

        tk.Button(r1, text="Browse...", command=browse).pack(side="left")

        r2 = tk.Frame(dlg)
        r2.pack(fill="x", padx=12, pady=4)
        tk.Label(r2, text="Max simultaneous downloads:").pack(side="left")
        tk.Entry(r2, textvariable=mx, width=6).pack(side="left", padx=8)

        limit = tk.StringVar(value=str(self.settings.get("limit_kbps", 0) or 0))
        ts0 = self.settings.get("schedule_ts", 0) or 0
        sched = tk.StringVar(value=datetime.fromtimestamp(ts0).strftime("%H:%M") if ts0 > time.time() else "")
        cookies = tk.StringVar(value=self.settings.get("cookies", "None"))
        subs = tk.BooleanVar(value=bool(self.settings.get("subs", False)))
        thumb = tk.BooleanVar(value=bool(self.settings.get("thumb", False)))
        sound = tk.BooleanVar(value=bool(self.settings.get("sound", True)))

        r3 = tk.Frame(dlg)
        r3.pack(fill="x", padx=12, pady=4)
        tk.Label(r3, text="Speed limit (KB/s, 0 = no limit):").pack(side="left")
        tk.Entry(r3, textvariable=limit, width=8).pack(side="left", padx=8)

        r4 = tk.Frame(dlg)
        r4.pack(fill="x", padx=12, pady=4)
        tk.Label(r4, text="Start downloads at (HH:MM, empty = start now):").pack(side="left")
        tk.Entry(r4, textvariable=sched, width=8).pack(side="left", padx=8)

        r5 = tk.Frame(dlg)
        r5.pack(fill="x", padx=12, pady=4)
        tk.Label(r5, text="Use browser login (for age-restricted / members videos):").pack(side="left")
        ttk.Combobox(r5, textvariable=cookies, values=("None", "Chrome", "Edge", "Firefox", "Brave"),
                     state="readonly", width=9).pack(side="left", padx=8)

        tk.Checkbutton(dlg, text="Also download subtitles (English, Bangla, Hindi, Marathi - if available)",
                       variable=subs).pack(anchor="w", padx=12)
        tk.Checkbutton(dlg, text="Also download thumbnail image", variable=thumb).pack(anchor="w", padx=12)
        tk.Checkbutton(dlg, text="Play a sound when a download finishes or fails", variable=sound).pack(anchor="w", padx=12)

        def update_ytdlp():
            if getattr(sys, "frozen", False):
                messagebox.showinfo("Update", "Updating is not available in the .exe version.", parent=dlg)
                return
            ubtn.config(state="disabled", text="Updating...")

            def work():
                try:
                    rc = subprocess.call([sys.executable, "-m", "pip", "install", "-q", "-U", "yt-dlp"],
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                except Exception:
                    rc = 1
                self.after(0, lambda: finished(rc))

            def finished(rc):
                try:
                    ubtn.config(state="normal", text="Update yt-dlp now")
                    messagebox.showinfo("Update", ("yt-dlp updated. Please close and open the program again."
                                                   if rc == 0 else "Update failed. Check your internet."), parent=dlg)
                except Exception:
                    pass

            threading.Thread(target=work, daemon=True).start()

        ubtn = tk.Button(dlg, text="Update yt-dlp now", command=update_ytdlp)
        ubtn.pack(anchor="w", padx=12, pady=8)

        def save():
            self.settings["folder"] = folder.get()
            try:
                self.settings["max"] = max(1, int(mx.get()))
            except Exception:
                self.settings["max"] = 3
            try:
                self.settings["limit_kbps"] = max(0, int(limit.get() or 0))
            except Exception:
                self.settings["limit_kbps"] = 0
            try:
                self.settings["schedule_ts"] = parse_schedule(sched.get())
            except Exception:
                messagebox.showwarning("Options", "Start time must look like 23:30 (24-hour).", parent=dlg)
                return
            self.settings["cookies"] = cookies.get()
            self.settings["subs"] = bool(subs.get())
            self.settings["thumb"] = bool(thumb.get())
            self.settings["sound"] = bool(sound.get())
            self.settings["proxy"] = self._opt_extra[0].get().strip()
            self.settings["watch_clip"] = bool(self._opt_extra[1].get())
            try:
                self.settings["retries"] = max(0, min(10, int(self._opt_extra[2].get())))
            except Exception:
                self.settings["retries"] = 3
            self.settings["stall_restart"] = bool(self._opt_extra[3].get())
            self.settings["auto_remove"] = bool(self._opt_extra[4].get())
            self.settings["retry_end"] = bool(self._opt_extra[5].get())
            self.settings["exists_mode"] = self._opt_extra[6].get()
            PROXY[0] = self.settings["proxy"]
            dlg.destroy()

        proxy = tk.StringVar(value=self.settings.get("proxy", ""))
        clipw = tk.BooleanVar(value=bool(self.settings.get("watch_clip", True)))
        rp = tk.Frame(dlg)
        rp.pack(fill="x", padx=12, pady=4)
        tk.Label(rp, text="Proxy (blank = none):").pack(side="left")
        tk.Entry(rp, textvariable=proxy).pack(side="left", fill="x", expand=True, padx=8)
        tk.Label(dlg, text="e.g. http://127.0.0.1:8080   or   socks5://127.0.0.1:1080", fg="#666666").pack(anchor="w", padx=12)
        tk.Checkbutton(dlg, text="Offer to add video links copied to clipboard", variable=clipw).pack(anchor="w", padx=12)
        retries = tk.IntVar(value=int(self.settings.get("retries", 3)))
        stall = tk.BooleanVar(value=bool(self.settings.get("stall_restart", False)))
        autorm = tk.BooleanVar(value=bool(self.settings.get("auto_remove", False)))
        retryend = tk.BooleanVar(value=bool(self.settings.get("retry_end", False)))
        rr = tk.Frame(dlg)
        rr.pack(fill="x", padx=12, pady=4)
        tk.Label(rr, text="Automatic retries for temporary errors (0-10):").pack(side="left")
        tk.Spinbox(rr, from_=0, to=10, textvariable=retries, width=4).pack(side="left", padx=8)
        tk.Checkbutton(dlg, text="Restart a download that is stuck (no speed for 5 minutes)", variable=stall).pack(anchor="w", padx=12)
        tk.Checkbutton(dlg, text="Remove finished downloads from the list automatically", variable=autorm).pack(anchor="w", padx=12)
        tk.Checkbutton(dlg, text="When all downloads end, try the failed ones once more", variable=retryend).pack(anchor="w", padx=12)
        exists = tk.StringVar(value=self.settings.get("exists_mode", "Default"))
        re_ = tk.Frame(dlg)
        re_.pack(fill="x", padx=12, pady=4)
        tk.Label(re_, text="If the file already exists:").pack(side="left")
        ttk.Combobox(re_, textvariable=exists, values=("Default", "Ask me", "Rename automatically", "Overwrite", "Skip"),
                     state="readonly", width=20).pack(side="left", padx=8)
        self._opt_extra = (proxy, clipw, retries, stall, autorm, retryend, exists)
        tk.Button(dlg, text="Save", width=12, command=save).pack(pady=10)

    def show_progress(self, it):
        win = self._prog_wins.get(it.id)
        if win is not None and win.winfo_exists():
            win.deiconify()
            win.lift()
            return
        it.popup_hidden = False
        try:
            self._prog_wins[it.id] = ProgressWindow(self, it, 26 * (len(self._prog_wins) % 6))
        except Exception:
            import traceback
            it.popup_failed = True
            messagebox.showerror("Progress window error", traceback.format_exc()[-900:], parent=self)

    def ensure_popups(self):
        # safety net: a running download that should show its progress window always gets one
        for it in self.items:
            if (getattr(it, "popup", False) and not getattr(it, "popup_hidden", False)
                    and not getattr(it, "popup_failed", False) and it.status in ACTIVE):
                win = self._prog_wins.get(it.id)
                if win is None or not win.winfo_exists():
                    self.show_progress(it)

    def finish_popup(self, it):
        win = self._prog_wins.get(it.id)
        if win is not None:
            win.dispose()
        if getattr(it, "open_when_done", False) and it.filepath and os.path.exists(it.filepath):
            try:
                os.startfile(it.filepath)
            except Exception:
                pass
        if getattr(it, "popup", False) and not self.settings.get("no_done_popup"):
            try:
                CompleteWindow(self, it)
            except Exception:
                import traceback
                messagebox.showerror("Download complete window error", traceback.format_exc()[-900:], parent=self)
        it.popup = False

    def start_item(self, it):
        if it.status in ACTIVE:
            return
        if self.settings.get("cat_on"):
            kind = "3gp" if it.fmt.startswith("3GP") else ("audio" if it.is_audio else "video")
            cd = (self.settings.get("cat_dirs") or {}).get(kind, "").strip()
            if cd:
                it.folder = cd
        try:
            p = it.folder
            while p and not os.path.isdir(p):
                nxt = os.path.dirname(p)
                if nxt == p:
                    break
                p = nxt
            free = shutil.disk_usage(p).free
            if free < 300 * 1024 * 1024:
                it.error = "Low disk space: only %d MB free in %s. Free some space and press Retry." % (free // 1048576, p)
                it.status = "Error"
                return
        except Exception:
            pass
        it.cancel.clear()
        it.converting = False
        it.error = ""
        it.last_move = time.time()
        it.status = "Downloading"
        it.speed = 0
        threading.Thread(target=self.run_item, args=(it,), daemon=True).start()
        if getattr(it, "popup", False) and not getattr(it, "popup_hidden", False):
            self.show_progress(it)

    def auto_features(self):
        st = self.settings
        now = time.time()
        if st.get("stall_restart"):
            for it in self.items:
                if it.status == "Downloading" and not it.converting:
                    if now - getattr(it, "last_move", now) > 300:      # no movement for 5 minutes
                        it.stall_requeue = True
                        it.cancel.set()
                        it.last_move = now
                elif it.status == "Stopped" and getattr(it, "stall_requeue", False):
                    it.stall_requeue = False
                    it.status = "Queued"
        if st.get("retry_end") and not any(i.status in ACTIVE or i.status == "Queued" for i in self.items):
            for it in self.items:
                if it.status == "Error" and not getattr(it, "auto_retried", False):
                    it.auto_retried = True
                    it.tries = 0
                    it.status = "Queued"
        for it in self.items:
            if it.status == "Downloading" and not it.converting and not self.queue_allowed(it.queue):
                it.q_paused = True                     # queue stop time reached
                it.cancel.set()
            elif it.status == "Stopped" and getattr(it, "q_paused", False) and self.queue_allowed(it.queue):
                it.q_paused = False
                it.status = "Queued"
        self.poll_server()
        self.check_finish()
        if st.get("auto_remove") and any(i.status == "Completed" for i in self.items):
            self.items = [i for i in self.items if i.status != "Completed"]
            self._shown = None

    def resume_all(self):
        for it in self.items:
            if it.status == "Stopped":
                it.status = "Queued"

    # ================= queues =================
    def queues(self):
        q = self.settings.setdefault("queues", {})
        q.setdefault("Main", {"start": "", "stop": ""})
        return q

    def queue_names(self):
        return list(self.queues().keys())

    def queue_allowed(self, name):
        try:
            q = (self.settings.get("queues") or {}).get(name)
            if not q:
                return True
            def mins(t):
                h, m = t.strip().split(":")
                return int(h) * 60 + int(m)
            st = q.get("start", "").strip()
            sp = q.get("stop", "").strip()
            if not st and not sp:
                return True
            now = datetime.now()
            n = now.hour * 60 + now.minute
            if st and sp:
                a, b = mins(st), mins(sp)
                return (a <= n < b) if a < b else (n >= a or n < b)
            if st:
                return n >= mins(st)
            return n < mins(sp)
        except Exception:
            return True

    def send_to_queue(self, name):
        for it in self.selected_items():
            it.queue = name

    def queues_dialog(self):
        from tkinter import simpledialog
        dlg = tk.Toplevel(self)
        dlg.title("Queues")
        dlg.transient(self)
        dlg.geometry("430x330")
        lb = tk.Listbox(dlg, exportselection=False, height=10)
        lb.pack(side="left", fill="y", padx=10, pady=10)
        right = tk.Frame(dlg)
        right.pack(side="left", fill="both", expand=True, padx=6, pady=10)
        st = tk.StringVar()
        sp = tk.StringVar()
        tk.Label(right, text="Start time (HH:MM, empty = any)").pack(anchor="w")
        tk.Entry(right, textvariable=st, width=10).pack(anchor="w", pady=(0, 8))
        tk.Label(right, text="Stop time (HH:MM, empty = none)").pack(anchor="w")
        tk.Entry(right, textvariable=sp, width=10).pack(anchor="w", pady=(0, 8))
        tk.Label(right, text="Downloads run only between start and stop.\nAfter the stop time they pause and\ncontinue again at the next start time.",
                 fg="#666666", justify="left").pack(anchor="w", pady=4)

        def fill():
            lb.delete(0, "end")
            for n in self.queue_names():
                lb.insert("end", n)

        def cur():
            sel = lb.curselection()
            return lb.get(sel[0]) if sel else None

        def on_sel(_e=None):
            n = cur()
            if n:
                q = self.queues()[n]
                st.set(q.get("start", ""))
                sp.set(q.get("stop", ""))

        def valid(t):
            t = t.strip()
            if not t:
                return True
            try:
                h, m = t.split(":")
                return 0 <= int(h) < 24 and 0 <= int(m) < 60
            except Exception:
                return False

        def save():
            n = cur()
            if not n:
                return
            if not (valid(st.get()) and valid(sp.get())):
                messagebox.showwarning("Queues", "Time must look like 23:30 (24-hour).", parent=dlg)
                return
            self.queues()[n] = {"start": st.get().strip(), "stop": sp.get().strip()}
            messagebox.showinfo("Queues", "Saved.", parent=dlg)

        def new():
            name = simpledialog.askstring("New queue", "Queue name:", parent=dlg)
            if name:
                name = name.strip()[:20]
                if name and name not in self.queues():
                    self.queues()[name] = {"start": "", "stop": ""}
                    fill()
                    self.queue_cb["values"] = self.queue_names()

        def delete():
            n = cur()
            if not n or n == "Main":
                messagebox.showinfo("Queues", "The Main queue cannot be deleted.", parent=dlg)
                return
            for it in self.items:
                if it.queue == n:
                    it.queue = "Main"
            self.queues().pop(n, None)
            if self.queue_var.get() == n:
                self.queue_var.set("Main")
            fill()
            self.queue_cb["values"] = self.queue_names()

        lb.bind("<<ListboxSelect>>", on_sel)
        fill()
        lb.selection_set(0)
        on_sel()
        bt = tk.Frame(right)
        bt.pack(side="bottom", fill="x")
        tk.Button(bt, text="Save times", command=save).pack(side="left")
        tk.Button(bt, text="New queue", command=new).pack(side="left", padx=4)
        tk.Button(bt, text="Delete", command=delete).pack(side="left")

    # ================= categories =================
    def category_dialog(self):
        dlg = tk.Toplevel(self)
        dlg.title("Auto folders by type")
        dlg.transient(self)
        dlg.geometry("560x260")
        dirs = self.settings.get("cat_dirs") or {}
        on = tk.BooleanVar(value=bool(self.settings.get("cat_on", False)))
        tk.Checkbutton(dlg, text="Save each type in its own folder (empty box = use the normal Save to folder)",
                       variable=on).pack(anchor="w", padx=12, pady=10)
        vars_ = {}
        for key, label in (("video", "Video:"), ("audio", "Music (MP3):"), ("3gp", "3GP:")):
            r = tk.Frame(dlg)
            r.pack(fill="x", padx=12, pady=4)
            tk.Label(r, text=label, width=12, anchor="w").pack(side="left")
            v = tk.StringVar(value=dirs.get(key, ""))
            vars_[key] = v
            tk.Entry(r, textvariable=v).pack(side="left", fill="x", expand=True, padx=6)

            def browse(v=v):
                d = filedialog.askdirectory(parent=dlg)
                if d:
                    v.set(os.path.normpath(d))
            tk.Button(r, text="Browse...", command=browse).pack(side="left")

        def save():
            self.settings["cat_on"] = bool(on.get())
            self.settings["cat_dirs"] = {k: v.get().strip() for k, v in vars_.items()}
            dlg.destroy()

        tk.Button(dlg, text="Save", width=12, command=save).pack(pady=12)

    # ================= browser integration =================
    def start_server(self, silent=False):
        if self._srv:
            return True
        import http.server
        import socketserver
        from urllib.parse import urlparse, parse_qs
        token = self.settings.get("browser_token")
        if not token:
            token = uuid.uuid4().hex
            self.settings["browser_token"] = token
        app = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _push(self, url, t, extra=None):
                if t == token and re.match(r"https?://", url or ""):
                    with app._in_lock:
                        app._in_links.append(dict(extra, url=url) if extra else url)
                    return True
                return False

            def _send(self, code, body, ctype="text/html; charset=utf-8"):
                data = body.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(data)

            def do_OPTIONS(self):
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "*")
                self.end_headers()

            def do_GET(self):
                q = parse_qs(urlparse(self.path).query)
                ok = self._push((q.get("url") or [""])[0], (q.get("t") or [""])[0])
                msg = "Sent to Video Download Manager" if ok else "Not accepted"
                self._send(200, "<html><body style='font-family:Segoe UI;text-align:center;padding-top:30px'>"
                                "<h3>%s</h3><script>setTimeout(function(){window.close()},1500)</script></body></html>" % msg)

            def do_POST(self):
                try:
                    n = int(self.headers.get("Content-Length", "0") or 0)
                    data = json.loads(self.rfile.read(n).decode("utf-8"))
                    if self.path.startswith("/formats"):
                        if data.get("t") != token or not re.match(r"https?://", data.get("url") or ""):
                            self._send(403, json.dumps({"ok": False}), "application/json")
                            return
                        try:
                            res = probe_formats(data["url"])
                            res["ok"] = True
                        except Exception as ex:
                            res = {"ok": False, "error": str(clean_error(ex))[:200]}
                        self._send(200, json.dumps(res), "application/json")
                        return
                    extra = None
                    if data.get("qual"):
                        fm = data.get("fmt") if data.get("fmt") in FORMATS else FORMATS[0]
                        ql = data.get("qual") if data.get("qual") in QUALITIES else "Best"
                        try:
                            sz = int(float(data.get("size") or 0))
                        except Exception:
                            sz = 0
                        extra = {"fmt": fm, "qual": ql, "title": str(data.get("title") or ""), "size": sz}
                    ok = self._push(data.get("url", ""), data.get("t", ""), extra)
                except Exception:
                    ok = False
                self._send(200 if ok else 403, json.dumps({"ok": ok}), "application/json")

        class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True
            allow_reuse_address = True

        try:
            self._srv = S(("127.0.0.1", 9614), H)
        except Exception as ex:
            self._srv = None
            if not silent:
                messagebox.showerror("Browser integration", "Could not start (port 9614 busy?):\n%s" % ex)
            return False
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()
        return True

    def stop_server(self):
        srv = self._srv
        self._srv = None
        if srv:
            try:
                threading.Thread(target=srv.shutdown, daemon=True).start()
                srv.server_close()
            except Exception:
                pass

    def quality_popup(self, url):
        # IDM-style list: every quality of this video with its size. Click one -> Download File Info window.
        dlg = tk.Toplevel(self)
        dlg.title("Download this video")
        dlg.transient(self)
        dlg.resizable(False, False)
        try:
            dlg.attributes("-topmost", True)
        except Exception:
            pass
        head = tk.Label(dlg, text="Finding qualities...", anchor="w", width=78, bg=HEADER_BG, fg="#1f3b63",
                        font=("Segoe UI", 9, "bold"), padx=10, pady=5)
        head.pack(fill="x")
        body = tk.Frame(dlg, bg="white")
        body.pack(fill="both", expand=True)
        tk.Button(dlg, text="Cancel", width=10, command=dlg.destroy).pack(anchor="e", padx=10, pady=8)
        dlg.bind("<Escape>", lambda e: dlg.destroy())
        box = {"title": ""}

        def pick(fmt, qual, size):
            dlg.destroy()
            self.browser_add({"url": url, "fmt": fmt, "qual": qual, "title": box["title"], "size": size})

        def add_row(text, size_txt, fmt, qual, size):
            r = tk.Frame(body, bg="white", cursor="hand2")
            r.pack(fill="x")
            la = tk.Label(r, text=text, anchor="w", bg="white", font=("Segoe UI", 9))
            la.pack(side="left", fill="x", expand=True, padx=(10, 6), pady=4)
            lb = tk.Label(r, text=size_txt, anchor="e", bg="white", fg="#444444", font=("Segoe UI", 9))
            lb.pack(side="right", padx=10)

            def paint(c):
                for w in (r, la, lb):
                    w.config(bg=c)

            for w in (r, la, lb):
                w.bind("<Enter>", lambda ev: paint(SELECT_BG))
                w.bind("<Leave>", lambda ev: paint("white"))
                w.bind("<Button-1>", lambda ev: pick(fmt, qual, size))

        def fill(res):
            try:
                if not dlg.winfo_exists():
                    return
            except Exception:
                return
            if not res.get("ok"):
                head.config(text="Could not read this video: " + str(res.get("error", ""))[:80])
                return
            box["title"] = res.get("title") or ""
            head.config(text=(box["title"][:75] or "Choose quality"))
            ttl = box["title"][:45]
            fl = res.get("formats") or []
            for i, f in enumerate(fl):
                lab = "best" if f["label"] == "Best" else f["label"]
                add_row("%d.  MP4 file, quality %s     %s" % (i + 1, lab, ttl),
                        human_size(f["size"]) if f["size"] else "", "Video (Auto)", f["label"], f["size"])
            add_row("%d.  Audio only (MP3)     %s" % (len(fl) + 1, ttl), "", "MP3 Audio", "Best", 0)

        def work():
            try:
                res = probe_formats(url)
                res["ok"] = True
            except Exception as ex:
                res = {"ok": False, "error": clean_error(ex)}
            self.after(0, lambda: fill(res))

        threading.Thread(target=work, daemon=True).start()
        try:
            dlg.update_idletasks()
            x = self.winfo_rootx() + (self.winfo_width() - dlg.winfo_reqwidth()) // 2
            y = self.winfo_rooty() + (self.winfo_height() - dlg.winfo_reqheight()) // 4
            dlg.geometry("+%d+%d" % (max(x, 0), max(y, 0)))
            dlg.lift()
            dlg.focus_force()
        except Exception:
            pass

    def browser_add(self, info):
        # IDM-style 'Download File Info' window (URL, Category, Save As, size, Download Later / Start Download / Cancel)
        url = info["url"]
        fmt = info.get("fmt") or FORMATS[0]
        qual = info.get("qual") or "Best"
        title = info.get("title") or ""
        try:
            size = int(float(info.get("size") or 0))
        except Exception:
            size = 0
        if link_key(url) in {link_key(i.url) for i in self.items}:
            if not messagebox.askyesno("Already in list", "This link is already in your list.\n\nAdd it again?", parent=self):
                return
        default = self.folder_var.get().strip() or os.path.join(os.path.expanduser("~"), "Downloads")
        dlg = tk.Toplevel(self)
        dlg.title("Download File Info")
        dlg.resizable(False, False)
        try:
            dlg.attributes("-topmost", True)
        except Exception:
            pass
        F = ("Segoe UI", 9)
        safe = re.sub(r'[<>:"/\\|?*]', "_", title).strip().strip(".")[:150] or "video"
        is_aud = "Audio" in fmt
        state = {"ext": ".mp3" if is_aud else ".mp4", "fmt": fmt, "qual": qual}
        path_var = tk.StringVar(value=os.path.join(default, safe + state["ext"]))
        cat_var = tk.StringVar(value="Music" if is_aud else "Video")
        rem_var = tk.BooleanVar(value=True)
        q_var = tk.StringVar(value="Audio only (MP3)" if is_aud else ("Best available" if qual == "Best" else qual))

        body = tk.Frame(dlg)
        body.pack(fill="both", expand=True, padx=14, pady=(14, 4))
        body.columnconfigure(1, weight=1)

        tk.Label(body, text="URL", anchor="e", font=F).grid(row=0, column=0, sticky="e", padx=(0, 8), pady=3)
        ue = tk.Entry(body, font=F, width=60)
        ue.insert(0, url)
        ue.config(state="readonly")
        ue.grid(row=0, column=1, columnspan=2, sticky="we", ipady=2)

        tk.Label(body, text="Quality", anchor="e", font=F).grid(row=1, column=0, sticky="e", padx=(0, 8), pady=3)
        tk.Label(body, textvariable=q_var, anchor="w", font=("Segoe UI", 9, "bold")).grid(row=1, column=1, sticky="w")

        tk.Label(body, text="Category", anchor="e", font=F).grid(row=2, column=0, sticky="e", padx=(0, 8), pady=3)
        cat_cb = ttk.Combobox(body, textvariable=cat_var, values=("Video", "Music"), state="readonly", width=24)
        cat_cb.grid(row=2, column=1, sticky="w")

        tk.Label(body, text="Save As", anchor="e", font=F).grid(row=3, column=0, sticky="e", padx=(0, 8), pady=3)
        ent = tk.Entry(body, textvariable=path_var, font=F)
        ent.grid(row=3, column=1, sticky="we", ipady=2)

        def browse():
            cur = path_var.get().strip()
            p = filedialog.asksaveasfilename(parent=dlg, initialdir=os.path.dirname(cur) or default,
                                             initialfile=os.path.basename(cur), defaultextension=state["ext"])
            if p:
                path_var.set(os.path.normpath(p))

        tk.Button(body, text="...", width=3, command=browse).grid(row=3, column=2, padx=(6, 0))
        tk.Checkbutton(body, text="Remember this folder for next downloads", variable=rem_var,
                       font=F).grid(row=4, column=1, sticky="w", pady=(4, 0))

        side = tk.Frame(body)
        side.grid(row=0, column=3, rowspan=4, padx=(18, 4))
        tk.Label(side, text="MP3" if is_aud else "MP4", fg="white", bg="#5b3fa0", width=7, pady=8,
                 font=("Segoe UI", 10, "bold")).pack()
        tk.Label(side, text=(human_size(size) if size else "size unknown"), font=F).pack(pady=(6, 0))

        def on_cat(*_a):
            music = cat_var.get() == "Music"
            state["ext"] = ".mp3" if music else ".mp4"
            state["fmt"] = "MP3 Audio" if music else (fmt if "Audio" not in fmt else "Video (Auto)")
            state["qual"] = "Best" if music else qual
            q_var.set("Audio only (MP3)" if music else ("Best available" if state["qual"] == "Best" else state["qual"]))
            path_var.set(os.path.splitext(path_var.get())[0] + state["ext"])

        cat_cb.bind("<<ComboboxSelected>>", on_cat)

        def add(start):
            p = path_var.get().strip()
            folder, fname = os.path.split(p)
            stem = re.sub(r'[<>:"/\\|?*]', "_", os.path.splitext(fname)[0]).strip().strip(".")
            if not folder or not stem:
                messagebox.showwarning("Save As", "Please give a folder and a file name.", parent=dlg)
                return
            it = Item(url, state["fmt"], state["qual"], folder, "Queued" if start else "Stopped")
            it.title = title if title and title != url else ""
            it.name = stem
            it.size = size
            it.popup = start                    # Start Download -> show the progress window
            self.items.append(it)
            if rem_var.get():
                self.folder_var.set(folder)
                self.settings["folder"] = folder
            self._shown = None
            dlg.destroy()
            if start:
                self.schedule()                 # begin now, the progress window opens at once

        bt = tk.Frame(dlg)
        bt.pack(fill="x", padx=14, pady=(10, 14))
        tk.Button(bt, text="Download Later", width=14, command=lambda: add(False)).pack(side="left")
        tk.Button(bt, text="Start Download", width=16, bg=ACCENT, fg="white", font=("Segoe UI", 9, "bold"),
                  command=lambda: add(True)).pack(side="left", padx=8)
        tk.Button(bt, text="Cancel", width=10, command=dlg.destroy).pack(side="right")
        dlg.bind("<Return>", lambda e: add(True))
        dlg.bind("<Escape>", lambda e: dlg.destroy())
        try:
            dlg.update_idletasks()
            x = self.winfo_rootx() + (self.winfo_width() - dlg.winfo_reqwidth()) // 2
            y = self.winfo_rooty() + (self.winfo_height() - dlg.winfo_reqheight()) // 3
            dlg.geometry("+%d+%d" % (max(x, 0), max(y, 0)))
            dlg.lift()
            dlg.focus_force()
            dlg.after(1500, lambda: dlg.attributes("-topmost", False))
        except Exception:
            pass

    def poll_server(self):
        with self._in_lock:
            links = self._in_links[:]
            del self._in_links[:]
        if not links:
            return
        try:
            self.deiconify()
            self.lift()
            self.focus_force()
        except Exception:
            pass
        old = self.url_var.get()
        for u in links:
            if isinstance(u, dict):
                self.browser_add(u)
                continue
            self.url_var.set(u)
            self.add_inline()
        if old.strip():
            self.url_var.set(old)

    def write_extension(self):
        """Writes the browser extension files next to this program and returns the folder."""
        if not self.settings.get("browser_token"):
            self.settings["browser_token"] = uuid.uuid4().hex
        tok = self.settings["browser_token"]
        src = sys.argv[1] if len(sys.argv) > 1 else ""
        base = os.path.dirname(os.path.abspath(src)) if os.path.isfile(src) else APP_DIR
        d = os.path.join(base, "VDM_Browser_Extension")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump({"manifest_version": 3, "name": "Video Download Manager", "version": "1.3",
                       "description": "Shows a Download button on videos and sends them to Video Download Manager.",
                       "permissions": ["contextMenus"], "host_permissions": ["http://127.0.0.1/*"],
                       "background": {"service_worker": "background.js"},
                       "content_scripts": [{"matches": ["http://*/*", "https://*/*"], "js": ["content.js"],
                                            "run_at": "document_idle", "all_frames": True}],
                       "action": {"default_title": "Send this page to Video Download Manager"}}, f, indent=1)
        bg = (
            "const PORT = 9614, TOKEN = '__TOKEN__';\n"
            "async function send(url, x) {\n"
            "  let st = 'off';\n"
            "  try {\n"
            "    const r = await fetch('http://127.0.0.1:' + PORT + '/add', {method: 'POST', "
            "headers: {'Content-Type': 'text/plain'}, body: JSON.stringify({url: url, t: TOKEN, fmt: x && x.fmt, qual: x && x.qual, title: x && x.title, size: x && x.size})});\n"
            "    st = r.ok ? 'ok' : 'err';\n"
            "  } catch (e) { st = 'off'; }\n"
            "  chrome.action.setBadgeText({text: st === 'ok' ? 'OK' : (st === 'err' ? 'ERR' : 'OFF')});\n"
            "  setTimeout(() => chrome.action.setBadgeText({text: ''}), 2500);\n"
            "  return st;\n"
            "}\n"
            "chrome.action.onClicked.addListener(tab => send(tab.url));\n"
            "chrome.runtime.onInstalled.addListener(() => chrome.contextMenus.create("
            "{id: 'vdm', title: 'Send to Video Download Manager', contexts: ['link', 'video', 'page']}));\n"
            "chrome.contextMenus.onClicked.addListener((info, tab) => "
            "send(info.linkUrl || info.srcUrl || info.pageUrl || tab.url));\n"
            "chrome.runtime.onMessage.addListener((msg, sender, reply) => {\n"
            "  if (msg && msg.vdmFormats) {\n"
            "    fetch('http://127.0.0.1:' + PORT + '/formats', {method: 'POST', headers: {'Content-Type': 'text/plain'}, "
            "body: JSON.stringify({url: msg.vdmFormats, t: TOKEN})})\n"
            "      .then(r => r.json()).then(j => reply(j)).catch(() => reply({off: true}));\n"
            "    return true;\n"
            "  }\n"
            "  if (msg && msg.vdmUrl) { send(msg.vdmUrl, msg).then(st => reply({st: st})); return true; }\n"
            "});\n"
        ).replace("__TOKEN__", tok)
        with open(os.path.join(d, "background.js"), "w", encoding="utf-8") as f:
            f.write(bg)
        with open(os.path.join(d, "content.js"), "w", encoding="utf-8") as f:
            f.write(CONTENT_JS)
        return d

    def quick_setup(self):
        """One-click helper: builds the extension, opens its folder and lets you open the browser's extension page."""
        try:
            self.start_server(silent=True)
            self.settings["browser_on"] = True
            d = self.write_extension()
        except Exception as ex:
            messagebox.showerror("Browser Button", "Failed:\n%s" % ex, parent=self)
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(d)
        except Exception:
            pass
        try:
            os.startfile(d)
        except Exception:
            pass

        dlg = tk.Toplevel(self)
        dlg.title("Browser Button")
        dlg.transient(self)
        dlg.resizable(False, False)
        F = ("Nirmala UI", 10)
        tk.Label(dlg, text="ভিডিওর ওপর Download বোতাম চালু করুন (একবারই করতে হবে)", font=("Nirmala UI", 11, "bold"),
                 anchor="w").pack(fill="x", padx=16, pady=(14, 6))
        steps = ("১) নিচে আপনার ব্রাউজারের বোতাম চাপুন। একটা পেজ খুলবে।\n"
                 "২) ওই পেজের ওপরে ডানদিকে  Developer mode  সুইচটা চালু করুন।\n"
                 "৩) বাঁদিকে ওপরে  Load unpacked  চাপুন।\n"
                 "৪) যে ফোল্ডারটা খুলে গেছে, তার নাম  VDM_Browser_Extension।\n"
                 "     ওটা বেছে  Select Folder  চাপুন।  (ফোল্ডারের ঠিকানা কপি করা আছে, চাইলে পেস্ট করতে পারেন।)\n\n"
                 "ব্যস! এরপর ভিডিও চালালে ডান-উপরে Download বোতাম আসবে।\n"
                 "মনে রাখবেন: এই অ্যাপটা খোলা থাকতে হবে।")
        tk.Label(dlg, text=steps, font=F, justify="left", anchor="w").pack(fill="x", padx=16)

        def exe_for(names):
            roots = [os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", ""),
                     os.environ.get("LocalAppData", "")]
            for r in roots:
                for n in names:
                    pth = os.path.join(r, n)
                    if r and os.path.exists(pth):
                        return pth
            return None

        def open_in(names, url):
            exe = exe_for(names)
            if not exe:
                messagebox.showinfo("Browser Button", "এই ব্রাউজারটা পাওয়া যায়নি।\nআপনার ব্রাউজারে নিজে  %s  লিখে খুলুন।" % url, parent=dlg)
                return
            try:
                subprocess.Popen([exe, url])
            except Exception as ex:
                messagebox.showerror("Browser Button", "Failed:\n%s" % ex, parent=dlg)

        row = tk.Frame(dlg)
        row.pack(pady=12)
        tk.Button(row, text="Chrome", width=12, bg=ACCENT, fg="white", font=("Segoe UI", 9, "bold"),
                  command=lambda: open_in([r"Google\Chrome\Application\chrome.exe"], "chrome://extensions")
                  ).pack(side="left", padx=5)
        tk.Button(row, text="Brave", width=12, bg=ACCENT, fg="white", font=("Segoe UI", 9, "bold"),
                  command=lambda: open_in([r"BraveSoftware\Brave-Browser\Application\brave.exe"], "brave://extensions")
                  ).pack(side="left", padx=5)
        tk.Button(row, text="Edge", width=12, bg=ACCENT, fg="white", font=("Segoe UI", 9, "bold"),
                  command=lambda: open_in([r"Microsoft\Edge\Application\msedge.exe"], "edge://extensions")
                  ).pack(side="left", padx=5)
        tk.Button(dlg, text="ফোল্ডার আবার খুলুন", command=lambda: os.startfile(d)).pack(pady=(0, 14))

    def browser_dialog(self):
        dlg = tk.Toplevel(self)
        dlg.title("Browser integration")
        dlg.transient(self)
        dlg.geometry("560x350")
        on = tk.BooleanVar(value=bool(self.settings.get("browser_on", True)))

        def toggle():
            self.settings["browser_on"] = bool(on.get())
            if on.get():
                if not self.start_server():
                    on.set(False)
                    self.settings["browser_on"] = False
            else:
                self.stop_server()

        tk.Checkbutton(dlg, text="Turn on browser integration (listens only on this PC, port 9614)",
                       variable=on, command=toggle).pack(anchor="w", padx=12, pady=10)
        tk.Label(dlg, justify="left", anchor="w", wraplength=520,
                 text="Chrome / Edge / Brave extension: click 'Create extension folder', then open the browser's "
                      "Extensions page, turn on Developer mode, press 'Load unpacked' and choose that folder. "
                      "Then a 'Download' button appears on top-right of every video you hover (YouTube etc.); the toolbar button and right-click menu also work. Keep this program open.\n\n"
                      "Any browser: 'Copy bookmarklet', make a new bookmark and paste it as the address. "
                      "Click that bookmark on a video page.").pack(anchor="w", padx=12)

        def token():
            if not self.settings.get("browser_token"):
                self.settings["browser_token"] = uuid.uuid4().hex
            return self.settings["browser_token"]

        def make_ext():
            try:
                d = self.write_extension()
                messagebox.showinfo("Browser integration", "Extension folder created:\n" + d, parent=dlg)
            except Exception as ex:
                messagebox.showerror("Browser integration", "Failed:\n%s" % ex, parent=dlg)

        def bookmarklet():
            code = ("javascript:(function(){window.open('http://127.0.0.1:9614/add?t=%s&url='+"
                    "encodeURIComponent(location.href),'vdm','width=320,height=140')})();" % token())
            self.clipboard_clear()
            self.clipboard_append(code)
            messagebox.showinfo("Browser integration", "Bookmarklet copied.", parent=dlg)

        bt = tk.Frame(dlg)
        bt.pack(pady=14)
        tk.Button(bt, text="Create extension folder", command=make_ext).pack(side="left", padx=4)
        tk.Button(bt, text="Copy bookmarklet", command=bookmarklet).pack(side="left", padx=4)

    # ================= drag & drop =================
    def setup_dnd(self):
        if not DND_OK:
            return
        try:
            for w in (self.tree, self.url_entry):
                w.drop_target_register(DND_TEXT, DND_FILES)
                w.dnd_bind("<<Drop>>", self.on_drop)
        except Exception:
            pass

    def on_drop(self, e):
        data = e.data or ""
        links = []
        try:
            parts = list(self.tk.splitlist(data))
        except Exception:
            parts = [data]
        for p in parts:
            if os.path.isfile(p):
                try:
                    txt = open(p, encoding="utf-8", errors="ignore").read()
                    links += re.findall(r"https?://[^\s,]+", txt)
                except Exception:
                    pass
            else:
                links += re.findall(r"https?://[^\s,{}]+", p)
        uniq = []
        for u in links:
            if u not in uniq:
                uniq.append(u)
        if uniq:
            self.url_var.set("  ".join(uniq))
            self.add_inline()
        return e.action

    # ================= finish action =================
    def check_finish(self):
        act = self.finish_var.get()
        if act == "Nothing":
            self._fa_armed = False
            return
        busy = any(i.status in ACTIVE or i.status == "Queued" for i in self.items)
        done = self._completed_total
        if busy:
            if not self._fa_armed:
                self._fa_armed = True
                self._fa_base = done
            return
        if self._fa_armed and done > self._fa_base:
            self._fa_armed = False
            self.finish_var.set("Nothing")
            self.after(200, lambda: self.do_finish(act))

    def do_finish(self, act):
        if act == "Close program":
            self.on_close()
            return
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if os.name != "nt":
            messagebox.showinfo("Downloads finished", "All downloads are finished.")
            return
        try:
            if act == "Sleep":
                self.autosave()
                subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], creationflags=flags)
            elif act == "Hibernate":
                self.autosave()
                subprocess.Popen(["shutdown", "/h"], creationflags=flags)
            elif act == "Restart":
                subprocess.Popen(["shutdown", "/r", "/t", "60"], creationflags=flags)
                keep = messagebox.askyesno("Restart", "All downloads finished.\nThe PC will restart in 60 seconds.\n\n"
                                           "Press 'No' to cancel the restart.", icon="warning")
                if not keep:
                    subprocess.call(["shutdown", "/a"], creationflags=flags)
        except Exception:
            pass

    # ================= export / import =================
    def export_list(self):
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".json", initialfile="download_list.json",
                                            filetypes=[("List file", "*.json")])
        if not path:
            return
        try:
            data = {"app": "VideoDownloadManager", "items": [i.to_dict() for i in self.items],
                    "queues": self.queues()}
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            messagebox.showinfo("Export", "%d item(s) saved." % len(self.items))
        except Exception as ex:
            messagebox.showerror("Export", "Failed:\n%s" % ex)

    def import_list(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[("List file", "*.json"), ("All files", "*.*")])
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            rows = data.get("items", [])
        except Exception:
            messagebox.showerror("Import", "This is not a valid list file.")
            return
        with_done = messagebox.askyesno("Import", "Also import the finished downloads?")
        have = {link_key(i.url) for i in self.items}
        added = 0
        for d in rows:
            try:
                if d.get("status") == "Completed" and not with_done:
                    continue
                it = Item.from_dict(dict(d))
                if not it.url or link_key(it.url) in have:
                    continue
                it.id = uuid.uuid4().hex[:10]
                have.add(link_key(it.url))
                self.items.append(it)
                added += 1
            except Exception:
                pass
        for n, v in (data.get("queues") or {}).items():
            self.queues().setdefault(n, v)
        self.queue_cb["values"] = self.queue_names()
        self._shown = None
        messagebox.showinfo("Import", "%d item(s) added." % added)

    # ================= file already exists =================
    def make_exists_filter(self, it, holder, mode):
        def mf(info, incomplete=False):
            if incomplete or not holder:
                return None
            try:
                ydl_ = holder[0]
                stem = os.path.splitext(os.path.basename(ydl_.prepare_filename(info)))[0]
                folder = it.folder
                found = [f for f in os.listdir(folder)
                         if os.path.splitext(f)[0] == stem and os.path.splitext(f)[1].lower() in MEDIA_EXT]
                if not found:
                    return None
                choice = {"Rename automatically": "rename", "Overwrite": "over", "Skip": "skip"}.get(mode)
                if mode == "Ask me":
                    choice = self.ask_exists(it, stem)
                if choice == "over":
                    ydl_.params["overwrites"] = True
                    return None
                if choice == "rename":
                    n = 2
                    names = {os.path.splitext(f)[0] for f in os.listdir(folder)}
                    while "%s (%d)" % (stem, n) in names:
                        n += 1
                    tmpl = "%(title).150B" + " (%d).%%(ext)s" % n
                    o = ydl_.params.get("outtmpl")
                    if isinstance(o, dict):
                        o = dict(o)
                        o["default"] = tmpl
                        ydl_.params["outtmpl"] = o
                    else:
                        ydl_.params["outtmpl"] = tmpl
                    return None
                it.skipped = True
                it.skip_path = os.path.join(folder, found[0])
                return "File already exists - skipped"
            except Exception:
                return None
        return mf

    def ask_exists(self, it, stem):
        ev = threading.Event()
        res = ["skip"]

        def show():
            dlg = tk.Toplevel(self)
            dlg.title("File already exists")
            dlg.transient(self)
            tk.Label(dlg, text="A file with this name already exists:\n\n%s\n\nWhat do you want to do?" % stem[:80],
                     justify="left", padx=14, pady=12).pack()
            bt = tk.Frame(dlg)
            bt.pack(pady=10)

            def pick(v):
                res[0] = v
                dlg.destroy()
                ev.set()

            tk.Button(bt, text="Rename", width=10, command=lambda: pick("rename")).pack(side="left", padx=4)
            tk.Button(bt, text="Overwrite", width=10, command=lambda: pick("over")).pack(side="left", padx=4)
            tk.Button(bt, text="Skip", width=10, command=lambda: pick("skip")).pack(side="left", padx=4)
            dlg.protocol("WM_DELETE_WINDOW", lambda: pick("skip"))

        self.after(0, show)
        while not ev.wait(1):
            if it.cancel.is_set():
                break
        return res[0]

    def on_focus(self, e):
        if e.widget is not self or not self.settings.get("watch_clip", True):
            return
        try:
            clip = self.clipboard_get()
        except tk.TclError:
            return
        links = re.findall(r"https?://[^\s,]+", clip)
        if not links or clip == self._last_clip:
            return
        self._last_clip = clip
        have = {link_key(i.url) for i in self.items}
        new = [u for u in links if link_key(u) not in have]
        if not new or not re.search(r"youtu|vimeo|facebook|fb\.watch|tiktok|instagram|twitter|x\.com|dailymotion", " ".join(new), re.I):
            return
        if messagebox.askyesno("Link found", "%d video link(s) found in clipboard:\n%s\n\nAdd to the link box?" % (len(new), new[0][:80])):
            self.url_var.set("  ".join(new))
            self.url_entry.focus_set()

    def import_links(self):
        path = filedialog.askopenfilename(parent=self, title="Choose a text file with links",
                                          filetypes=[("Text files", "*.txt *.csv *.list"), ("All files", "*.*")])
        if not path:
            return
        try:
            text = open(path, encoding="utf-8", errors="ignore").read()
        except Exception as ex:
            messagebox.showerror("Import", "Could not read file:\n%s" % ex)
            return
        links = []
        for u in re.findall(r"https?://[^\s,]+", text):
            if u not in links:
                links.append(u)
        if not links:
            messagebox.showinfo("Import", "No links found in that file.")
            return
        if messagebox.askyesno("Import", "%d link(s) found. Add all?" % len(links)):
            self.url_var.set("  ".join(links))
            self.type_var.set("Single video")
            self.add_inline()

    def history_dialog(self):
        dlg = tk.Toplevel(self)
        dlg.title("Download history")
        dlg.transient(self)
        dlg.geometry("820x440")
        tree = ttk.Treeview(dlg, columns=("t", "title", "url"), show="headings", selectmode="extended")
        for c, txt, w in (("t", "Date", 120), ("title", "Title", 380), ("url", "Link", 280)):
            tree.heading(c, text=txt)
            tree.column(c, width=w, anchor="w")
        sb = ttk.Scrollbar(dlg, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        btns = tk.Frame(dlg)
        btns.pack(side="bottom", fill="x", padx=8, pady=6)
        sb.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        hist = self.settings.get("history", [])
        for h in reversed(hist):
            tree.insert("", "end", values=(h.get("t", ""), h.get("title", ""), h.get("url", "")))

        def copy():
            urls = [tree.item(i, "values")[2] for i in tree.selection()]
            if urls:
                self.clipboard_clear()
                self.clipboard_append("\n".join(urls))

        def readd():
            urls = [tree.item(i, "values")[2] for i in tree.selection()]
            if urls:
                for u in urls:
                    k = link_key(u)
                    if k in self.settings.get("done_links", []):
                        self.settings["done_links"].remove(k)
                self.url_var.set("  ".join(urls))
                dlg.destroy()

        def clear():
            if messagebox.askyesno("History", "Clear all history?", parent=dlg):
                self.settings["history"] = []
                self.settings["done_links"] = []
                tree.delete(*tree.get_children())

        tk.Button(btns, text="Copy link", command=copy).pack(side="left")
        tk.Button(btns, text="Download again", command=readd).pack(side="left", padx=6)
        tk.Button(btns, text="Clear history", command=clear).pack(side="right")

    def make_exe(self):
        if getattr(sys, "frozen", False):
            messagebox.showinfo("Make .exe", "You are already using the .exe version.")
            return
        src = sys.argv[1] if len(sys.argv) > 1 else ""
        if not os.path.isfile(src):
            messagebox.showerror("Make .exe", "Could not find the program file.")
            return
        if not messagebox.askyesno("Make .exe", "Build a single .exe file (no Python needed to run it)?\n"
                                   "It takes 3-6 minutes. A black window will show progress."):
            return
        outdir = os.path.dirname(os.path.abspath(src))

        def work():
            try:
                work_dir = os.path.join(APP_DIR, "exe_build")
                shutil.rmtree(work_dir, ignore_errors=True)
                os.makedirs(work_dir)
                text = open(src, encoding="utf-8").read().split("#" + "PYSTART", 1)[1]
                py = os.path.join(work_dir, "VideoDownloadManager.py")
                with open(py, "w", encoding="utf-8") as f:
                    f.write(text)
                subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "-U", "pyinstaller"])
                dnd_args = ["--collect-all", "tkinterdnd2"] if DND_OK else []
                subprocess.check_call([sys.executable, "-m", "PyInstaller", "--onefile", "--windowed", "--noconfirm",
                                       "--name", "VideoDownloadManager", "--collect-all", "yt_dlp",
                                       "--collect-all", "imageio_ffmpeg"] + dnd_args + ["--distpath", os.path.join(work_dir, "dist"),
                                       "--workpath", os.path.join(work_dir, "build"), "--specpath", work_dir, py])
                exe = os.path.join(work_dir, "dist", "VideoDownloadManager.exe")
                target = os.path.join(outdir, "VideoDownloadManager.exe")
                shutil.copy2(exe, target)
                self.after(0, lambda: messagebox.showinfo("Make .exe", "Done! File saved here:\n" + target))
            except Exception as e:
                msg = str(e)[:300]
                self.after(0, lambda: messagebox.showerror("Make .exe", "Failed:\n" + msg))

        threading.Thread(target=work, daemon=True).start()

    def retry_errors(self):
        for it in self.items:
            if it.status == "Error":
                it.tries = 0
                it.status = "Queued"

    def show_error(self):
        sel = self.selected_items()
        if not sel:
            return
        it = sel[0]
        if it.status != "Error" or not it.error:
            messagebox.showinfo("Error Details", "This item has no error.")
            return
        messagebox.showinfo("Error Details", "Link:\n%s\n\nReason:\n%s" % (it.url, it.error[:800]))

    def move_selected(self, where):
        sel = {i.id for i in self.selected_items()}
        if not sel:
            return
        its = list(self.items)
        if where == "top":
            its = [i for i in its if i.id in sel] + [i for i in its if i.id not in sel]
        elif where == "bottom":
            its = [i for i in its if i.id not in sel] + [i for i in its if i.id in sel]
        elif where == "up":
            for n in range(1, len(its)):
                if its[n].id in sel and its[n - 1].id not in sel:
                    its[n - 1], its[n] = its[n], its[n - 1]
        elif where == "down":
            for n in range(len(its) - 2, -1, -1):
                if its[n].id in sel and its[n + 1].id not in sel:
                    its[n + 1], its[n] = its[n], its[n + 1]
        self.items[:] = its
        self._shown = None

    def beep(self, kind):
        if os.name != "nt" or not self.settings.get("sound", True):
            return
        try:
            import winsound
            winsound.MessageBeep(kind)
        except Exception:
            pass

    def notify_changes(self):
        for it in self.items:
            old = self._prev.get(it.id)
            if old is not None and old != it.status:
                if it.status == "Completed":
                    self._completed_total += 1
                    done = self.settings.setdefault("done_links", [])
                    k = link_key(it.url)
                    if k not in done:
                        done.append(k)
                    hist = self.settings.setdefault("history", [])
                    hist.append({"t": datetime.now().strftime("%Y-%m-%d %H:%M"), "title": it.title or it.url,
                                 "url": it.url, "path": it.filepath or ""})
                    del hist[:-2000]
                    self.beep(0)                 # MB_OK
                    if getattr(it, "popup", False) or it.id in self._prog_wins:
                        self.finish_popup(it)
                elif it.status == "Error":
                    self.beep(16)                # MB_ICONHAND
            self._prev[it.id] = it.status

    def check_shutdown(self):
        if not self.shutdown_var.get():
            self._sd_armed = False
            return
        busy = any(i.status in ACTIVE or i.status == "Queued" for i in self.items)
        done = self._completed_total
        if busy:
            if not self._sd_armed:
                self._sd_armed = True
                self._sd_base = done
            return
        if self._sd_armed and done > self._sd_base:
            self._sd_armed = False
            self.shutdown_var.set(False)
            self.after(200, self.do_shutdown)

    def do_shutdown(self):
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if os.name != "nt":
            messagebox.showinfo("Downloads finished", "All downloads are finished.")
            return
        try:
            subprocess.Popen(["shutdown", "/s", "/t", "60"], creationflags=flags)
        except Exception:
            return
        keep = messagebox.askyesno("Shut down", "All downloads finished.\nThe PC will shut down in 60 seconds.\n\n"
                                   "Press 'No' to cancel the shutdown.", icon="warning")
        if not keep:
            try:
                subprocess.call(["shutdown", "/a"], creationflags=flags)
            except Exception:
                pass

    def resume_selected(self):
        for it in self.selected_items():
            if it.status in ("Stopped", "Error"):
                it.tries = 0
                it.status = "Queued"

    def stop_selected(self):
        for it in self.selected_items():
            self.stop_item(it)

    def stop_all(self):
        for it in self.items:
            self.stop_item(it)

    def stop_item(self, it):
        it.q_paused = False
        it.stall_requeue = False
        if it.status in ACTIVE:
            it.cancel.set()
        elif it.status == "Queued":
            it.status = "Stopped"

    def remove_selected(self):
        sel = self.selected_items()
        if not sel:
            return
        also_file = False
        if not messagebox.askyesno("Delete", "Remove %d item(s) from the list only?\n\n"
                                   "The video files stay in your folder." % len(sel)):
            return
        for it in sel:
            if it.status in ACTIVE:
                it.cancel.set()
            if also_file and it.filepath and os.path.exists(it.filepath):
                try:
                    os.remove(it.filepath)
                except Exception:
                    pass
            self.items.remove(it)
            shutil.rmtree(os.path.join(TEMP_ROOT, it.id), ignore_errors=True)
        self._shown = None

    def remove_completed(self):
        self.items = [i for i in self.items if i.status != "Completed"]
        self._shown = None

    def open_file(self):
        sel = self.selected_items()
        if sel and sel[0].filepath and os.path.exists(sel[0].filepath):
            try:
                os.startfile(sel[0].filepath)
            except Exception:
                pass
        else:
            messagebox.showinfo("File not found", "The file has not been created yet or was deleted.")

    def open_folder(self):
        sel = self.selected_items()
        path = sel[0].filepath if sel else ""
        folder = sel[0].folder if sel else self.settings.get("folder")
        try:
            if path and os.path.exists(path):
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            else:
                os.startfile(folder)
        except Exception:
            pass

    def copy_link(self):
        sel = self.selected_items()
        if sel:
            self.clipboard_clear()
            self.clipboard_append(sel[0].url)

    def on_double(self, _e):
        sel = self.selected_items()
        if not sel:
            return
        it = sel[0]
        if it.status == "Completed":
            self.open_file()
        elif it.status == "Error":
            messagebox.showerror("Error", it.error or "Unknown error")
        else:
            it.popup = True
            if it.status == "Stopped":
                it.status = "Queued"
            self.show_progress(it)

    def on_press(self, e):
        # remember the row where the mouse went down (start of a drag-selection)
        self._drag_anchor = None
        self.tree.focus_set()
        if self.tree.identify_region(e.x, e.y) == "cell":
            self._drag_anchor = self.tree.identify_row(e.y) or None

    def on_drag(self, e):
        # hold the left button and drag up/down to select many rows (like IDM)
        if not self._drag_anchor:
            return
        rows = self.tree.get_children()
        if not rows or self._drag_anchor not in rows:
            return
        if e.y < 0:
            self.tree.yview_scroll(-1, "units")
        elif e.y > self.tree.winfo_height():
            self.tree.yview_scroll(1, "units")
        iid = self.tree.identify_row(max(e.y, 0))
        if not iid:
            iid = rows[0] if e.y < 0 else rows[-1]
        i1, i2 = rows.index(self._drag_anchor), rows.index(iid)
        lo, hi = min(i1, i2), max(i1, i2)
        self.tree.selection_set(rows[lo:hi + 1])
        return "break"

    def select_all(self, _e=None):
        self.tree.focus_set()
        self.tree.selection_set(self.tree.get_children())
        self.update_status_bar()
        return "break"

    def on_ctrl_key(self, e):
        if getattr(e, "keycode", None) != 65:
            return None
        try:
            if e.widget.winfo_toplevel() is not self:
                return None                       # dialogs keep their own Ctrl+A
            if e.widget.winfo_class() in ("Entry", "TEntry", "Text", "TCombobox"):
                return None                       # typing boxes keep normal behaviour
        except Exception:
            return None
        return self.select_all()

    def on_right_click(self, e):
        iid = self.tree.identify_row(e.y)
        if iid:
            if iid not in self.tree.selection():
                self.tree.selection_set(iid)
            self.q_menu.delete(0, "end")
            for qn in self.queue_names():
                self.q_menu.add_command(label=qn, command=lambda n=qn: self.send_to_queue(n))
            self.menu.tk_popup(e.x_root, e.y_root)

    def on_close(self):
        for t in getattr(self, "_conv_tabs", []):
            try:
                t.stop()
            except Exception:
                pass
        for it in self.items:
            it.cancel.set()
        self.stop_server()
        self.autosave()
        self.destroy()

    # ---------------------------------------------------------- download worker
    def build_opts(self, it, hook):
        fmt = it.fmt
        q = it.quality
        qh = quality_height(q)
        h = "" if (q == "Best" or not qh) else "[height<=%s]" % qh
        opts = {
            "outtmpl": "%(title).150B.%(ext)s",
            "paths": {"home": (os.path.join(TEMP_ROOT, it.id, "src") if fmt.startswith("3GP") else it.folder),
                      "temp": os.path.join(TEMP_ROOT, it.id)},
            "writethumbnail": False,
            "writesubtitles": False,
            "writeautomaticsub": False,
            "writeinfojson": False,
            "writedescription": False,
            "keepvideo": False,
            "progress_hooks": [hook],
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "no_color": True,
            "ffmpeg_location": FFMPEG,
            "continuedl": True,
            "retries": 10,
            "fragment_retries": 10,
            "extractor_retries": 5,
            "file_access_retries": 5,
            "socket_timeout": 30,
        }
        if getattr(it, "name", ""):
            opts["outtmpl"] = it.name.replace("%", "%%") + ".%(ext)s"
        if fmt == "Video (Auto)":
            # best video + best audio that this link really has; the container (mp4 / mkv) is picked automatically
            opts["format"] = "bestvideo%s+bestaudio/best%s" % (h, h)
        elif fmt == "MP4 Video":
            opts["format"] = "bestvideo%s[ext=mp4]+bestaudio[ext=m4a]/best%s[ext=mp4]/bestvideo%s+bestaudio/best%s" % (h, h, h, h)
            opts["merge_output_format"] = "mp4"
        elif fmt == "MKV Video":
            opts["format"] = "bestvideo%s+bestaudio/best%s" % (h, h)
            opts["merge_output_format"] = "mkv"
        elif fmt == "WebM Video":
            opts["format"] = "bestvideo%s[ext=webm]+bestaudio[ext=webm]/bestvideo%s+bestaudio/best%s" % (h, h, h)
            opts["merge_output_format"] = "webm"
        elif fmt == "MP3 Audio":
            opts["format"] = "bestaudio/best"
            opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]
        elif fmt == "3GP Video":
            hh = h or "[height<=360]"
            opts["format"] = "bestvideo%s+bestaudio/best%s/best" % (hh, hh)
            opts["merge_output_format"] = "mkv"
        elif fmt == "3GP Audio":
            opts["format"] = "bestaudio/best"

        if self.settings.get("stall_restart"):
            opts["socket_timeout"] = 60
        try:
            lim = int(self.settings.get("limit_kbps", 0) or 0)
        except Exception:
            lim = 0
        if lim > 0:
            opts["ratelimit"] = lim * 1024
        ck = self.settings.get("cookies", "None")
        if ck and ck != "None":
            opts["cookiesfrombrowser"] = (ck.lower(),)
        pps = list(opts.get("postprocessors", []))
        if not fmt.startswith("3GP"):
            if self.settings.get("subs"):
                opts["writesubtitles"] = True
                opts["subtitleslangs"] = ["en.*", "bn", "hi", "mr"]
                pps.append({"key": "FFmpegSubtitlesConvertor", "format": "srt"})
            if self.settings.get("thumb"):
                opts["writethumbnail"] = True
                pps.append({"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"})
        if pps:
            opts["postprocessors"] = pps
        return opts

    def run_item(self, it):
        it.parts = {}
        holder = []

        def hook(d):
            if it.cancel.is_set():
                raise StopDownload()
            lim = getattr(it, "limit_kbps", None)          # Speed Limiter tab of the progress window
            if lim is not None and holder:
                holder[0].params["ratelimit"] = lim * 1024 if lim > 0 else None
            info = d.get("info_dict") or {}
            if info.get("title") and not it.title:
                it.title = info["title"]
            parts = it.parts
            part = parts.get(str(info.get("format_id")))
            if parts and part is None:
                return                                     # subtitle / thumbnail file, not part of the bar
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            if d["status"] == "downloading":
                it.status = "Downloading"
                if part is not None:
                    part["done"] = done
                    part["total"] = max(total or part["total"], done)
                if parts and all(p["total"] for p in parts.values()):
                    total = sum(p["total"] for p in parts.values())       # video + audio = one bar
                    done = sum(p["done"] for p in parts.values())
                it.got = done
                if total:
                    it.size = total
                    it.pct = min(99.0, done * 100.0 / total)
                it.speed = d.get("speed") or 0
                it.eta = d.get("eta")
                if it.speed and total:
                    it.eta = max(0, total - done) / it.speed
                    it.last_move = time.time()
            elif d["status"] == "finished":
                if part is not None:
                    part["done"] = part["total"] = total or done or part["total"]
                    part["finished"] = True
                    it.got = sum(p["done"] for p in parts.values())
                if all(p["finished"] for p in parts.values()):
                    it.status = "Processing"
                    it.speed = 0
                    it.eta = None

        try:
            os.makedirs(it.folder, exist_ok=True)
            opts = self.build_opts(it, hook)
            it.skipped = False
            emode = self.settings.get("exists_mode", "Default")
            it.got = 0
            if emode != "Default" and not it.fmt.startswith("3GP"):
                opts["match_filter"] = self.make_exists_filter(it, holder, emode)
            with yt_dlp.YoutubeDL(opts) as ydl:
                holder.append(ydl)
                ydl.add_post_processor(PartsPP(it), when="before_dl")
                info = ydl.extract_info(it.url, download=True)
                if it.skipped:
                    raise SkipExists()
                path = None
                if info.get("requested_downloads"):
                    path = info["requested_downloads"][0].get("filepath")
                if not path:
                    path = ydl.prepare_filename(info)
                if info.get("title"):
                    it.title = info["title"]

            if it.cancel.is_set():
                raise StopDownload()

            if it.fmt.startswith("3GP"):
                it.status = "Processing"
                it.converting = True         # download finished -> list shows "Converting"
                target = os.path.join(it.folder, os.path.splitext(os.path.basename(path))[0] + ".3gp")
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                if it.fmt == "3GP Video":
                    attempts = three_gp_attempts(path, target)
                else:
                    attempts = [
                        [FFMPEG, "-y", "-i", path, "-vn", "-c:a", "aac", "-b:a", "64k",
                         "-ar", "44100", "-f", "3gp", target],
                    ]
                ok = False
                last_err = ""
                it.pct = 0.0                       # conversion progress starts from 0%

                def conv_prog(p):
                    it.pct = float(p)

                conv_state = {}
                for cmd in attempts:
                    if os.path.exists(target):
                        try:
                            os.remove(target)
                        except Exception:
                            pass
                    it.pct = 0.0
                    rc, msg = run_ffmpeg(cmd, conv_prog, it.cancel, conv_state)
                    if it.cancel.is_set():
                        if os.path.exists(target):
                            try:
                                os.remove(target)
                            except Exception:
                                pass
                        raise StopDownload()
                    if rc == 0 and os.path.exists(target):
                        ok = True
                        break
                    last_err = msg or "unknown ffmpeg error"
                if not ok:
                    raise Exception("3GP conversion failed: " + last_err)
                if os.path.exists(target) and target != path:
                    try:
                        os.remove(path)
                    except Exception:
                        pass
                path = target

            shutil.rmtree(os.path.join(TEMP_ROOT, it.id), ignore_errors=True)
            it.filepath = path
            try:
                it.size = os.path.getsize(path)
            except Exception:
                pass
            it.pct = 100.0
            it.speed = 0
            it.eta = None
            it.converting = False
            it.status = "Completed"
        except SkipExists:
            it.filepath = getattr(it, "skip_path", "") or ""
            try:
                it.size = os.path.getsize(it.filepath)
            except Exception:
                pass
            it.pct = 100.0
            it.speed = 0
            it.eta = None
            it.status = "Completed"
        except StopDownload:
            it.status = "Stopped"
            it.speed = 0
            it.eta = None
        except Exception as e:
            it.speed = 0
            it.eta = None
            if it.cancel.is_set():
                it.status = "Stopped"
            else:
                it.error = clean_error(e)
                permanent = re.search(r"private|unavailable|removed|members|copyright|confirm your age|"
                                      r"not available|3GP conversion", it.error, re.I)
                if it.tries < int(self.settings.get("retries", 3)) and not permanent:
                    it.tries += 1                       # temporary problem: wait a little and try again by itself
                    time.sleep(4 * it.tries)
                    if it.cancel.is_set():
                        it.status = "Stopped"
                    else:
                        it.pct = it.pct if it.pct < 99 else 0.0
                        it.status = "Queued"
                else:
                    it.status = "Error"


if __name__ == "__main__":
    if not FFMPEG:
        print("ffmpeg could not be found/installed. Check internet and run again.")
    App().mainloop()

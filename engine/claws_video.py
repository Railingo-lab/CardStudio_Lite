# -*- coding: utf-8 -*-
"""Moving backgrounds for finished cards, as a seamless looping MP4 (Card Studio's Video window, 2026-12-31).

Only the background behind the trim moves. Art and text are the finished card's own pixels.
Three sources for the movement:
  "blank"    the animated blank: a looping video of the empty frame, kept next to the still blank under the same name
             (assets/blanks/gems/ruby_lilly.jpg -> ruby_lilly.mp4). Samuel 2026-12-31: the main way to make video cards.
  "builtin"  the card's own background drifts, twinkles, and the corner emblems light up in turn
  "file"     a video file plays behind the frame; a video made from a card blank is lined up with the frame by itself
Optional holo sheen on the trim (tools/holo/holo_render.py does that part).
Based on gem_frame_anim.py and video_frame_card.py, which made the first Tabletop Simulator video cards.
Needs ffmpeg: tools/ffmpeg/ffmpeg.exe in the studio folder, or ffmpeg on PATH.
"""
from __future__ import annotations
import gc, hashlib, math, os, re, shutil, subprocess, sys, tempfile, threading, time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

import claws_engine as E

try:
    import holo_render as holo            # packaged app
except ImportError:
    sys.path.insert(0, str(E.STUDIO / "tools" / "holo"))
    import holo_render as holo
holo.MASKS = Path(E.MASKS)                # the packaged module can't find the studio folder by itself
holo.SECT = holo.MASKS / "sections" / "psychic"

W, H, FPS = holo.W, holo.H, 24
BUILTIN_N = 144                           # 6 s
FLOW, FAST_FLOW, FAST_CYCLES, WOB = 130.0, 195.0, 2, 26.0
MAX_CLIP = 10.0                           # seconds used from a video file
ALIGN_MIN = 0.35                          # below this match the video isn't a picture of the card frame
GEM_SHEEN = 2.3                           # Samuel 2026-12-31: softer sheen on gems, none on blood cards
VIDEO_TYPES = [("Videos", "*.mp4 *.mov *.webm *.mkv *.avi *.m4v *.gif"), ("All files", "*.*")]
DEFAULTS = {"source": "builtin", "file": "", "speed": "slow", "sheen": 0.0, "start": 0.0, "zoom": 100, "dx": 0, "dy": 0}

# twinkles (slow), sparks (fast), emblem glow, glow colour
LOOKS = {"emerald": (80, 70, 1.0, (1, .82, .42)), "peridot": (0, 45, .6, (.85, 1, .45)), "ruby": (70, 70, 1.0, (1, .72, .95)),
         "tanzanite": (90, 70, 1.25, (.72, .55, 1)), "topaz": (40, 70, .75, (1, .82, .4)), "diamond": (0, 45, .6, (.8, .92, 1)),
         "amethyst": (70, 70, 1.0, (1, .62, .5)), "german": (0, 45, .6, (.85, .95, 1)), "soviet": (45, 45, .6, (1, .82, .4))}
LOOK_FOR_TYPE = {"PSYCHIC": "ruby", "SHADOW": "tanzanite", "MAGIC": "amethyst", "RELIGION": "topaz", "CHIVALRY": "topaz",
                 "PHYSICAL": "diamond", "GERMAN": "german", "SOVIET": "soviet"}
LOOK_FOR_OWNER = {"damian": "peridot", "chad": "emerald", "andreas": "diamond"}   # the three PHYSICAL characters


class VideoError(Exception):
    """A problem to show to the person as it is."""


class Cancelled(Exception):
    pass


def look_for(spec) -> str:
    gem = str(spec.get("gem") or "").split("_")[0].lower()
    if gem in LOOKS:
        return gem
    typ = str(spec.get("type") or "").upper()
    if typ == "PHYSICAL":
        return LOOK_FOR_OWNER.get(str(spec.get("owner") or "").lower(), "diamond")
    return LOOK_FOR_TYPE.get(typ, "diamond")


def blank_video(spec):
    """The animated version of this card's blank, or None."""
    try: b = Path(E.blank_for(E.normalize(dict(spec))))
    except Exception: return None
    return next((p for p in (b.with_suffix(x) for x in (".mp4", ".mov", ".webm", ".mkv")) if p.is_file()), None)


def default_settings(spec) -> dict:
    return dict(DEFAULTS, source="blank" if blank_video(spec) else "builtin", sheen=GEM_SHEEN if spec.get("gem") else 0.0)


# --------------------------------------------------------------------------- ffmpeg
def find_ffmpeg():
    for p in (E.STUDIO / "tools" / "ffmpeg" / "ffmpeg.exe", Path(E.ROOT).parent / "tools" / "ffmpeg" / "ffmpeg.exe"):
        if os.name == "nt" and p.is_file():
            return str(p)
    return shutil.which("ffmpeg")


def _ffmpeg():
    f = find_ffmpeg()
    if not f:
        raise VideoError("Card Studio can't find ffmpeg, the program that reads and writes videos. "
                         "It belongs in tools\\ffmpeg\\ffmpeg.exe inside the CardStudio folder.")
    return f


_NOWIN = {"creationflags": 0x08000000} if os.name == "nt" else {}   # no black console window


def _run(args, cancel=None):
    """Run ffmpeg. Its messages go to a temp file, so a full pipe can never stall it."""
    with tempfile.TemporaryFile() as err:
        p = subprocess.Popen([_ffmpeg(), "-hide_banner", "-nostdin", *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err, **_NOWIN)
        while True:
            try:
                p.wait(.2); break
            except subprocess.TimeoutExpired:
                if cancel is not None and cancel.is_set():
                    p.kill(); p.wait(); raise Cancelled()
        err.seek(0)
        return p.returncode, err.read().decode("utf-8", "replace")


def probe(path) -> tuple:
    """(width, height, seconds) of a video file, as it is shown (rotation applied)."""
    _, msg = _run(["-i", str(path)])
    v = re.search(r"Video:.*?[ ,](\d{2,5})x(\d{2,5})", msg)
    if not v:
        raise VideoError(f"This file doesn't open as a video:\n{path}")
    w, h = int(v[1]), int(v[2])
    r = re.search(r"rotation of (-?[\d.]+)", msg)
    if r and round(abs(float(r[1]))) % 180 == 90:
        w, h = h, w
    d = re.search(r"Duration: (\d+):(\d+):([\d.]+)", msg)
    return w, h, (int(d[1]) * 3600 + int(d[2]) * 60 + float(d[3])) if d else 0.0


# --------------------------------------------------------------------------- image helpers
def smooth(a, s):
    """Three box blurs, close to a Gaussian of sigma s."""
    r = max(1, round(s)); a = a.astype(np.float64)
    for ax in (0, 1, 0, 1, 0, 1):
        a = np.moveaxis(a, ax, 0); p = np.pad(a, ((r + 1, r), (0, 0)), "edge"); c = np.cumsum(p, 0)
        a = np.moveaxis((c[2 * r + 1:] - c[:-2 * r - 1]) / (2 * r + 1), 0, ax)
    return a.astype(np.float32)


def _fill(img, w):
    """Extend the background under trim and panels, so moving clouds never drag frame pieces along."""
    out = img * w[..., None]; have = w.copy()
    for s in (2, 5, 12, 30, 80, 200):
        ws = smooth(w, s); est = np.stack([smooth(img[..., c] * w, s) for c in range(3)], -1) / np.maximum(ws, 1e-6)[..., None]
        use = (1 - have) * np.clip(ws * 20, 0, 1)
        out += est * use[..., None]; have += use
    return out / np.maximum(have, 1e-6)[..., None]


def _sample(t, x, y):
    x = np.clip(x, 0, W - 1.001); y = np.clip(y, 0, H - 1.001)
    x0, y0 = x.astype(np.int32), y.astype(np.int32); fx, fy = (x - x0)[:, None], (y - y0)[:, None]
    return (t[y0, x0] * (1 - fx) + t[y0, x0 + 1] * fx) * (1 - fy) + (t[y0 + 1, x0] * (1 - fx) + t[y0 + 1, x0 + 1] * fx) * fy


def _pulse(t, c, w):
    d = abs((t - c + .5) % 1 - .5); return math.exp(-(d / w) ** 2)


_masks = None


def masks():
    global _masks
    if _masks is None:
        _masks = holo.shared_masks()
    return _masks


# --------------------------------------------------------------------------- lining a video up with the card frame
def _edges(img):
    """Zero-mean, unit-size edge picture with a taper at the border."""
    g = smooth(np.asarray(img, np.float32), 1); gy, gx = np.gradient(g); m = np.hypot(gx, gy)
    m = m / (np.percentile(m, 98) + 1e-6); m = np.minimum(m, 1); m[:3] = m[-3:] = 0; m[:, :3] = m[:, -3:] = 0
    m -= m.mean()
    return m


def align(gray, blank_gray, others=None):
    """Find the card frame in a video frame. gray: the video's median frame (HxW float), blank_gray: the card blank.
    Returns (score, (a, b, c, d)) with video_x = a*card_x + b, video_y = c*card_y + d."""
    vh, vw = gray.shape
    cover = max(vw / W, vh / H)                       # video px per card px when the video covers the card
    q = 304 / W                                       # search on a quarter-size card
    def resized(im, w, h): return np.asarray(Image.fromarray(im.astype(np.float32)).resize((max(8, w), max(8, h)), Image.BOX), np.float32)
    def search(q, sxs, sys_, blank_gray=blank_gray):
        cw, ch = round(W * q), round(H * q); T = _edges(resized(blank_gray, cw, ch)); fw, fh = cw * 2, ch * 2
        FT = np.fft.rfft2(T, (fh, fw)); nt = np.sqrt((T * T).sum()); best = (-1, None)
        for sx in sxs:
            for sy in sys_:
                w, h = round(vw / sx * q), round(vh / sy * q)
                if not (cw * .8 <= w <= cw * 1.5 and ch * .8 <= h <= ch * 1.5): continue
                V = _edges(resized(gray, w, h)); c = np.fft.irfft2(np.conj(FT) * np.fft.rfft2(V, (fh, fw)), (fh, fw))
                lim = round(.12 * cw); c = np.fft.fftshift(c); cy, cx = fh // 2, fw // 2
                # allowed travel: the video may stick out over the card or fall a little short of it
                y0, y1, x0, x1 = min(0, h - ch) - lim // 4, max(0, h - ch) + lim // 4, min(0, w - cw) - lim // 4, max(0, w - cw) + lim // 4
                win = c[cy + y0:cy + y1 + 1, cx + x0:cx + x1 + 1]
                i, j = np.unravel_index(win.argmax(), win.shape); s = win[i, j] / (nt * np.sqrt((V * V).sum()) + 1e-6)
                if s > best[0]:
                    rx, ry = vw / w, vh / h           # exact video px per small px
                    py = _peak(c, cy + y0 + i, cx + x0 + j, 0); px = _peak(c, cy + y0 + i, cx + x0 + j, 1)
                    ox, oy = x0 + j + px, y0 + i + py
                    a, cc = rx * q, ry * q
                    best = (float(s), (a, ox * rx + .5 * a - .5, cc, oy * ry + .5 * cc - .5, sx, sy))
        return best
    fw_, fh_ = vw / W, vh / H
    base = sorted({cover, min(fw_, fh_)})
    lo, hi = base[0] * .94, base[-1] * 1.02
    grid = np.arange(lo, hi, cover * .008)
    s, f = -1, None
    for g in grid:                                    # same scale both ways first
        r = search(q / 2, [g], [g])
        if r[0] > s: s, f = r
    if others is not None and s < .8:                 # made from a different blank? all frames share one shape
        for o in others():
            for g in grid:
                r = search(q / 2, [g], [g], o)
                if r[0] > s: s, f = r; blank_gray = o
    if f is None: return 0.0, None
    s, f = search(q, f[4] * (1 + np.arange(-6, 7) * .002), f[5] * (1 + np.arange(-6, 7) * .002), blank_gray)
    if f is None: return 0.0, None
    s2, f2 = search(q * 2, f[4] * (1 + np.arange(-2, 3) * .0008), f[5] * (1 + np.arange(-2, 3) * .0008), blank_gray)
    if f2 is not None: s, f = s2, f2
    return s, f[:4]


def _peak(c, i, j, axis):
    a, b, d = (c[i - 1, j], c[i, j], c[i + 1, j]) if axis == 0 else (c[i, j - 1], c[i, j], c[i, j + 1])
    den = a - 2 * b + d
    return float(np.clip(.5 * (a - d) / den, -.5, .5)) if den < 0 else 0.0


# --------------------------------------------------------------------------- the animated card
class VideoCard:
    """card: the finished card (PIL image). spec: its row. st: settings (see DEFAULTS).
    .n frames; .frame(k) gives frame k as an array. Thread-safe once built. Call close() when done."""

    def __init__(self, card, spec, st, cancel=None, note=lambda s: None):
        self.cancel = cancel or threading.Event()
        self.note = note
        self.st = st = dict(DEFAULTS, **st)
        self.tmp = None; self.v = None; self.aligned = False; self.align_score = 0.0
        self.card = np.asarray(card.convert("RGB").resize((W, H)), np.uint8).copy()
        blank_im = Image.open(E.blank_for(E.normalize(dict(spec)))).convert("RGB").resize((W, H))
        blank = np.asarray(blank_im, np.uint8)
        self.look = look_for(spec); self.fast = st["speed"] == "fast"; self.spec = dict(spec)
        S = self.S = masks()
        self.lk = S["lock"] > 127
        ramp, _ = holo.gem_ramp(blank, S)
        cap = .10 if self.look == "topaz" else holo.P["cap_trim"]
        self.R = holo.Renderer(S, holo.relief(blank, S), ramp, cap, max(0.0, float(st["sheen"])))
        self.R.G = self.R.G * .3          # keep the foil haze off the background; the trim carries the sheen
        self.fr = holo._l(holo.MASKS / "frame_mask_3.png") / 255.
        self.free = np.where(S["lock"] > 127, 0, 255 - S["lock"].astype(int)).astype(np.float32) / 255
        try:
            if st["source"] in ("file", "blank"): self._setup_file(np.asarray(blank_im.convert("L"), np.float32))
            elif st["source"] == "still":
                if float(st["sheen"]) <= 0: raise VideoError("Nothing would move: the background is still and the holo sheen is off. Turn the sheen on.")
                self.n = BUILTIN_N; self.sheen_turns = 1
            else: self._setup_builtin()
        except BaseException:
            self.close(); raise

    def _check(self):
        if self.cancel.is_set(): raise Cancelled()

    def _margin(self, metal, med, soft):
        S = self.S
        return (self.fr * (1 - smooth(holo._dilate(S["metal"], metal) / 255., soft)) * (1 - holo._dilate(S["med"], med) / 255.)
                * (1 - holo._dilate(S["lock"], 4) / 255.)).clip(0, 1).astype(np.float32)

    # ---- built-in animation
    def _setup_builtin(self):
        self.note("Getting the background ready...")
        self.n = BUILTIN_N; self.sheen_turns = 1
        n_st, n_sp, self.med, tint = LOOKS[self.look]; self.tint = np.array(tint, np.float32)
        self.tex = _fill(self.card.astype(np.float32) / 255, (self.S["margin"].astype(np.float32) / 255 > .97).astype(np.float32))
        self._check()
        m = self.m = self._margin(3, 5, 2.5)
        low = np.stack([smooth(self.tex[..., c], 40) for c in range(3)], -1)
        yy, xx = self.yy, self.xx = np.nonzero(m > 0)
        self.base = low[yy, xx]; self.mk = m[yy, xx][:, None]
        self.cardf = self.card.astype(np.float32) / 255
        self._check()
        # paths that run parallel to the card edge (rounded rectangle), one point every 2 px of travel
        r = 170.0
        def step(x, y, d):
            cx, cy = np.clip(x, r, W - r), np.clip(y, r, H - r); gx, gy = x - cx, y - cy; n = np.hypot(gx, gy)
            bad = n < 1e-3; gx = np.where(bad, 1, gx); n = np.where(bad, 1, n)
            return x - gy / n * d, y + gx / n * d
        flow = FAST_FLOW if self.fast else FLOW
        K = self.K = int((flow / 2 + (WOB if self.fast else 0)) / 2) + 2
        self.PX = np.empty((2 * K + 1, len(xx)), np.float32); self.PY = np.empty_like(self.PX)
        for sg in (1, -1):
            x, y = xx.astype(np.float32), yy.astype(np.float32); self.PX[K], self.PY[K] = x, y
            for i in range(1, K + 1):
                x, y = step(x, y, 2.0 * sg); self.PX[K + sg * i], self.PY[K + sg * i] = x, y
            self._check()
        rng = np.random.default_rng(7); ys, xs = np.nonzero(m > .99)
        self.stars = [(xs[j], ys[j], rng.uniform(2.2, 5), rng.random(), int(rng.integers(1, 4))) for j in rng.choice(len(xs), n_st, replace=False)]
        self.sparks = []
        if self.fast:
            self.sparks = [(xs[j], ys[j], rng.uniform(150, 330), rng.uniform(8, 26), rng.random(), rng.uniform(1.6, 3.4), int(rng.integers(1, 3)))
                           for j in rng.choice(len(xs), n_sp)]

    def _at(self, off):
        """Background colours after `off` px of travel along the frame; off is one number, or one per pixel."""
        p = off / 2 + self.K
        if np.ndim(p) == 0:
            i = min(int(math.floor(p)), 2 * self.K - 1); f = np.float32(p - i)
            return _sample(self.tex, self.PX[i] * (1 - f) + self.PX[i + 1] * f, self.PY[i] * (1 - f) + self.PY[i + 1] * f)
        i = np.clip(np.floor(p).astype(np.int32), 0, 2 * self.K - 1); f = (p - i).astype(np.float32); n = np.arange(len(i))
        return _sample(self.tex, self.PX[i, n] * (1 - f) + self.PX[i + 1, n] * f, self.PY[i, n] * (1 - f) + self.PY[i + 1, n] * f)

    def _builtin(self, k):
        t = k / self.n; yy, xx = self.yy, self.xx; acc = 0; ww = 0
        if self.fast:
            a2 = 2 * math.pi
            wob = WOB * (.6 * np.sin(a2 * (yy / 330 + xx / 410 + t)) + .4 * np.sin(a2 * (yy / 190 - xx / 230 - 2 * t)))
        for ph in (0, .5):
            u = ((FAST_CYCLES if self.fast else 1) * t + ph) % 1; w = 1 - abs(2 * u - 1); ww += w * w
            acc = acc + (self._at(-(u - .5) * FAST_FLOW + wob if self.fast else -(u - .5) * FLOW) - self.base) * w
        clouds = self.base + acc / math.sqrt(ww)
        if self.fast:                     # light rolling through the clouds, strongest in the bright veins
            roll = np.sin(2 * math.pi * (yy / 900 + xx / 700 - 2 * t)); lum = clouds @ np.array([.3, .59, .11], np.float32)
            clouds = clouds * (1 + (.3 if self.look == "topaz" else 1) * (.16 * roll + .22 * np.clip(roll, 0, 1) * np.clip((lum - .25) * 2, 0, 1)))[:, None]
        img = self.cardf.copy()
        img[yy, xx] = img[yy, xx] * (1 - self.mk) + np.clip(clouds, 0, 1) * self.mk
        glow = np.zeros((H, W), np.float32)
        for x, y, rad, p, c in self.stars:
            b = max(0, math.sin(2 * math.pi * (c * t + p))) ** 3
            if b < .02: continue
            self._blob(glow, x, y, int(rad * 5), lambda X, Y: b * (.8 * np.exp(-(X * X + Y * Y) / (rad * rad)) + .35 * np.exp(-abs(X) / (rad * 1.4) - abs(Y) / 1.1)
                                                                  + .35 * np.exp(-abs(Y) / (rad * 1.4) - abs(X) / 1.1)))
        for x, y, v, sw, p, rad, c in self.sparks:
            u = (c * t + p) % 1; b = math.sin(math.pi * u) ** 1.2; px, py = x + sw * math.sin(2 * math.pi * u + p * 9), y - v * (u - .5)
            self._blob(glow, px, py, int(rad * 6), lambda X, Y: b * (.95 * np.exp(-(X / rad) ** 2 - (Y / (rad * 1.9)) ** 2) + .22 * np.exp(-(X * X + Y * Y) / (rad * 3) ** 2)))
        glow *= self.m
        self._emblems(glow, t, ((.12, .62), (.37, .87)) if self.fast else ((.22,), (.72,)), .055 if self.fast else .10)
        img += glow[..., None] * self.tint
        return img

    @staticmethod
    def _blob(glow, x, y, q, fn, mul=None):
        x0, x1, y0, y1 = max(0, int(x) - q), min(W, int(x) + q + 1), max(0, int(y) - q), min(H, int(y) + q + 1)
        if x1 <= x0 or y1 <= y0: return
        Y, X = np.mgrid[y0:y1, x0:x1].astype(np.float32); X -= x; Y -= y
        v = fn(X, Y)
        glow[y0:y1, x0:x1] += v if mul is None else v * mul[y0:y1, x0:x1]

    def _emblems(self, glow, t, when, width):
        """The two corner emblems light up in turn."""
        for (cx, cy, cr), c in zip(self.S["icons"], when):
            b = max(_pulse(t, q, width) for q in c)
            if b < .01: continue
            def fn(X, Y):
                d = np.hypot(X, Y) / cr
                ray = np.exp(-abs(X) / (cr * .55) - abs(Y) / 2.5) + np.exp(-abs(Y) / (cr * .55) - abs(X) / 2.5)
                return self.med * b * (.42 * np.exp(-(d / .75) ** 2) + .18 * np.exp(-(d / 1.25) ** 4) + .35 * ray)
            self._blob(glow, cx, cy, int(cr * 1.9), fn, self.free)

    # ---- video file
    def _setup_file(self, blank_gray):
        st = self.st; own = st["source"] == "blank"
        if own:                           # already slow and already a loop: used as it is
            st.update(start=0.0, zoom=100, dx=0, dy=0, speed="fast"); self.fast = True
            path = blank_video(self.spec)
            if path is None: raise VideoError("This card's blank has no animated version yet. It belongs next to the still blank, with the same name and .mp4 at the end.")
        else: path = resolve_video(st.get("file"))
        if path is None:
            raise VideoError("Pick a video file first." if not st.get("file") else f"The video isn't there any more:\n{st['file']}")
        w, h, dur = probe(path); start = max(0.0, float(st.get("start") or 0))
        if dur and start > dur - 1:
            raise VideoError(f"The video is {dur:.1f} seconds long, so it can't start at {start:g}.")
        s = min(1.0, max(W / w, H / h)); vw, vh = max(16, round(w * s / 2) * 2), max(16, round(h * s / 2) * 2)
        self.note("Reading the video..." if self.fast else "Slowing the video down (this can take a few minutes the first time)...")
        clip = path if own else self._clip(path, start, vw, vh)
        for old in Path(tempfile.gettempdir()).glob("claws_video_*.raw"):    # left behind by a crash; these are big
            try:
                if time.time() - old.stat().st_mtime > 6 * 3600: old.unlink()
            except OSError: pass
        fd, raw = tempfile.mkstemp(prefix="claws_video_", suffix=".raw"); os.close(fd); self.tmp = Path(raw)
        rc, msg = _run(["-v", "error", "-y", "-i", str(clip), "-an", "-vf", f"fps={FPS},scale={vw}:{vh}:flags=lanczos", "-t", str(MAX_CLIP * 2), "-f", "rawvideo", "-pix_fmt", "rgb24", raw], self.cancel)
        size = vw * vh * 3; cnt = self.tmp.stat().st_size // size
        if rc or cnt < 12:
            raise VideoError("This video couldn't be read, or it is shorter than half a second.\n" + msg[-300:])
        self.v = np.memmap(raw, np.uint8, "r", shape=(cnt, vh, vw, 3))
        # a video that already loops is left alone; any other one gets its end melted into its start
        tiny = [np.asarray(Image.fromarray(np.asarray(self.v[i])).resize((152, 204), Image.BOX), np.int16) for i in range(cnt)]
        d = lambda i, j: float(np.abs(tiny[i] - tiny[j]).mean())
        self.loops = d(cnt - 1, 0) <= 1.4 * max(d(i, i + 1) for i in range(cnt - 1)) + .05
        self.fade = 0 if self.loops else min(13, cnt // 4); self.n = (cnt - self.fade) // 2 * 2; self.vw, self.vh = vw, vh
        self.sheen_turns = max(1, round(self.n / 144))
        self.note("Lining the video up with the card frame..."); self._check()
        gray = np.median(np.stack([np.asarray(Image.fromarray(np.asarray(self.v[i])).convert("L"), np.float32)
                                   for i in np.linspace(0, cnt - 1, 7).astype(int)]), 0)
        if own and (vw, vh) == (W, H): self.align_score, fit = 1.0, (1.0, 0.0, 1.0, 0.0)
        else: self.align_score, fit = align(gray, blank_gray, self._other_blanks)
        self.aligned = fit is not None and self.align_score >= ALIGN_MIN
        if not self.aligned:              # an ordinary video: fill the card, keep the middle
            c = min(vw / W, vh / H); fit = (c, (vw - W * c) / 2 + .5 * c - .5, c, (vh - H * c) / 2 + .5 * c - .5)
        z = 100 / max(20.0, float(st["zoom"])); a, b, c, d = fit; cx, cy = (W - 1) / 2, (H - 1) / 2
        self.fit = (a * z, a * (cx * (1 - z) - float(st["dx"]) * z) + b, c * z, c * (cy * (1 - z) - float(st["dy"]) * z) + d)
        self.m = self._margin(1, 4, 1)[..., None]; self.cardf = self.card.astype(np.float32) / 255
        _, _, self.med, tint = LOOKS[self.look]; self.tint = np.array(tint, np.float32)
        self._check()
        if self.aligned:                  # the video lights the emblems: keep what it adds to their darkest moment
            self.rest = np.min(np.stack([self._warp(k) for k in range(0, cnt, max(1, cnt // 24))]), 0)
            near = np.zeros((H, W), np.float32); yy, xx = np.mgrid[0:H, 0:W]
            for cx, cy, cr in self.S["icons"]: near = np.maximum(near, np.clip((1.9 * cr - np.hypot(xx - cx, yy - cy)) / (.6 * cr), 0, 1))
            self.glow = ((near * self.free)[..., None] * (1 - self.m)).astype(np.float32) * (1.0 if self.fast else .65)

    @staticmethod
    def _other_blanks():
        """The gem blanks: a video made from one of them can also go on another card, because all frames share one shape."""
        for p in sorted(Path(E.GEMS).glob("*.jpg")):
            yield np.asarray(Image.open(p).convert("L").resize((W, H)), np.float32)

    def _clip(self, path, start, vw, vh):
        """The part of the video that is used, at 24 frames a second; slow = half speed with drawn in-between frames.
        Kept in _cache/video, because the slow version takes a while to make."""
        s = path.stat(); key = hashlib.sha256(f"2|{path}|{s.st_size}|{s.st_mtime_ns}|{start:g}|{self.st['speed']}|{vw}x{vh}".encode()).hexdigest()[:16]
        cache = Path(E.ROOT).parent / "_cache" / "video"; dest = cache / f"{E.safe_filename(path.stem)[:40]}_{self.st['speed']}_{key}.mkv"
        if dest.is_file(): return dest
        cache.mkdir(parents=True, exist_ok=True)
        vf = f"fps={FPS},scale={vw}:{vh}:flags=lanczos"
        if not self.fast: vf += f",minterpolate=fps={FPS * 2}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir,setpts=2*PTS"
        part = cache / f"part_{os.getpid()}_{key}.mkv"
        try:
            rc, msg = _run(["-v", "error", "-y", "-ss", f"{start:g}", "-t", f"{MAX_CLIP:g}", "-i", str(path), "-an", "-sn", "-vf", vf, "-r", str(FPS),
                            "-c:v", "libx264", "-preset", "veryfast", "-qp", "4", "-pix_fmt", "yuv444p", str(part)], self.cancel)
            if rc: raise VideoError("This video couldn't be read.\n" + msg[-300:])
            os.replace(part, dest)
        finally:
            if part.exists(): part.unlink()
        return dest

    def _warp(self, i):
        """Video frame i on the card's pixel grid (bicubic; short edges are mirrored)."""
        a, b, c, d = self.fit
        px = int(min(self.vw - 1, max(12, math.ceil(max(-b, a * (W - 1) + b - self.vw + 1)) + 3)))
        py = int(min(self.vh - 1, max(12, math.ceil(max(-d, c * (H - 1) + d - self.vh + 1)) + 3)))
        im = Image.fromarray(np.pad(np.asarray(self.v[i]), ((py, py), (px, px), (0, 0)), "reflect"))
        return np.asarray(im.transform((W, H), Image.AFFINE, (a, 0, b + px + .5 - .5 * a, 0, c, d + py + .5 - .5 * c), Image.BICUBIC), np.float32) / 255

    def _file(self, k):
        f = self._warp(k + self.fade); j = k - (self.n - self.fade)
        if j >= 0:                        # the last frames melt into the run-up to the first one
            w = (j + 1) / (self.fade + 1); f = f * (1 - w) + self._warp(j) * w
        img = self.cardf * (1 - self.m) + f * self.m
        if self.aligned:
            img += np.clip(f - self.rest - .02, 0, 1) * self.glow
        else:
            glow = np.zeros((H, W), np.float32); self._emblems(glow, k / self.n, ((.22,), (.72,)), .10)
            img += glow[..., None] * self.tint
        return img

    # ---- both
    def frame(self, k):
        self._check()
        if self.st["source"] == "still": img = self.card
        else: img = np.clip(np.round((self._file(k) if self.v is not None else self._builtin(k)) * 255), 0, 255).astype(np.uint8)
        out = self.R.frame(img, *holo.loop_tilt(k * self.sheen_turns, self.n))
        out[self.lk] = self.card[self.lk]
        return out

    def close(self):
        self.v = None
        for _ in range(10):               # Windows can take a moment to let go of the file
            if self.tmp is None: return
            try: self.tmp.unlink(missing_ok=True); self.tmp = None
            except OSError: gc.collect(); time.sleep(.1)


def workers():
    return max(1, min(6, (os.cpu_count() or 2) - 1))


def export(vc: VideoCard, dest, progress=lambda i, n: None):
    """Write the whole loop to dest (H.264, no sound). Goes to a temporary name first, so a stopped export leaves nothing half done."""
    dest = Path(dest); dest.parent.mkdir(parents=True, exist_ok=True); part = dest.with_name("~" + dest.name)
    with tempfile.TemporaryFile() as err:
        pr = subprocess.Popen([_ffmpeg(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                               "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-f", "mp4", str(part)],
                              stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err, **_NOWIN)
        ok = False
        try:
            with ThreadPoolExecutor(workers()) as ex:
                todo = iter(range(vc.n)); wait = deque(); done = 0
                try:
                    for k in todo:
                        wait.append(ex.submit(vc.frame, k))
                        if len(wait) >= workers() + 2:
                            pr.stdin.write(wait.popleft().result().tobytes()); done += 1; progress(done, vc.n)
                    while wait:
                        pr.stdin.write(wait.popleft().result().tobytes()); done += 1; progress(done, vc.n)
                finally:
                    for f in wait: f.cancel()
            pr.stdin.close(); ok = pr.wait() == 0
            if not ok: raise OSError
        except OSError:
            err.seek(0); raise VideoError("The video couldn't be written.\n" + err.read().decode("utf-8", "replace")[-400:]) from None
        finally:
            if not ok:
                pr.kill(); pr.wait()
                if part.exists(): part.unlink()
    return part


def out_name(spec) -> str:
    return Path(E.out_name(spec)).stem + ".mp4"


def resolve_video(p):
    """Stored paths are relative to assets (video/clip.mp4)."""
    if not p: return None
    q = Path(p) if Path(p).is_absolute() else Path(E.ROOT) / p
    return q if q.is_file() else None

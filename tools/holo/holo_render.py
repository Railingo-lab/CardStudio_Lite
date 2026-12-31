"""Holo sheen for the card trim: a band of coloured light that sweeps over the frame in a seamless loop.

Card Studio's Video window uses it through engine/claws_video.py. The art window and the five text panels never
change; only the trim, filigree outlines, outer margin and the two corner medallions get the foil. Added light is
capped (trim +18 %, medallions +10 %, margin +6 % at strength 1) and simply added, so nothing can wash out.
"""
from __future__ import annotations

import colorsys
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

STUDIO = Path(__file__).resolve().parents[2]
MASKS = STUDIO / "assets" / "art" / "masks"
SECT = MASKS / "sections" / "psychic"
W, H = 1216, 1632


# Every number the look depends on.
P = {
    "theta": 50.0,          # direction the shine band travels (deg, 0 = left->right)
    "band_w": 0.06,         # band width, fraction of card width
    "band_rest": 0.06,      # band strength with no tilt
    "band_gain": 0.12,      # extra strength at full tilt (0.06 + 0.12 = 0.18)
    "band_travel": 0.55,    # band centre = 0.5 + travel * (tx + ty) / 2
    "ambient": 0.035,       # faint foil colour over the whole trim
    "cap_trim": 0.18,
    "fil": 0.6,             # filigree outlines get 60 % of the trim shine
    "cap_med": 0.10,
    "cap_margin": 0.06,
    "margin_rest": 0.015,
    "margin_w": 0.22,       # wide, soft margin sweep
    "parallax": 3.0,        # px the margin background shifts against the tilt
    "hue_walk": 0.15,       # ramp walk with tilt (+-30 % of the ramp over the full tilt range)
    "facing_rest": 0.7,
    "facing_gain": 1.5,
    "spec_offset": 0.45,    # medallion glint travel, fraction of the medallion radius
    "spec_size": 0.28,
    "normal_k": 6.0,
    "loop_frames": 144,
    "fps": 24,
    "loop_amp": 1.0,        # baked loop: tilt amplitude, so the band crosses the whole card
    "loop_ty_scale": 0.85,
    "loop_ty_phase": 0.5,
    "band_lift": 0.3,       # the moving band uses the lighter end of the ramp
    "strength": 1.0,        # multiplies every amount and cap; 1.0 = the caps above
}


# --------------------------------------------------------------------------- masks
def _l(p: Path) -> np.ndarray:
    return np.asarray(Image.open(p).convert("L").resize((W, H)), dtype=np.uint8)


def _dilate(a8: np.ndarray, r: int) -> np.ndarray:
    return np.asarray(Image.fromarray(a8).filter(ImageFilter.MaxFilter(2 * r + 1)), dtype=np.uint8)


def _blur(a8: np.ndarray, s: float) -> np.ndarray:
    return np.asarray(Image.fromarray(a8).filter(ImageFilter.GaussianBlur(s)), dtype=np.float32)


def shared_masks() -> dict:
    """Shared by all seven gems (they all use Lilly's geometry). uint8 arrays."""
    lock = np.max(np.stack([_l(MASKS / f"{n}_mask.png") for n in
                            ("art", "title", "banner", "type", "power", "description")]), 0)
    free = np.where(lock > 127, 0, 255 - lock.astype(np.int32))   # locked panels: exactly zero effect
    trim = (_l(MASKS / "psychic_trim_mask_3.png").astype(np.int32) * free // 255)
    outl = _l(SECT / "outlines_mask_3.png").astype(np.int32)
    fil = (np.clip(outl - trim, 0, 255) * free // 255)
    icl, icr = _l(MASKS / "icon_left_mask.png"), _l(MASKS / "icon_right_mask.png")
    med = np.where(lock > 127, 0, np.maximum(icl, icr)).astype(np.uint8)
    metal = np.maximum(trim, outl).astype(np.uint8)
    frame = _l(MASKS / "frame_mask_3.png").astype(np.float32) / 255
    margin = frame * (1 - _dilate(metal, 7) / 255) * (1 - _dilate(med, 6) / 255) * (1 - _dilate(lock, 4) / 255)
    icons = []
    for m in (icl, icr):
        ys, xs = np.nonzero(m > 127)
        icons.append((float(xs.mean()) + 0.5, float(ys.mean()) + 0.5, math.sqrt(len(xs) / math.pi)))
    return {"trim": trim.astype(np.uint8), "fil": fil.astype(np.uint8), "med": med,
            "margin": np.round(margin * 255).astype(np.uint8), "metal": metal, "lock": lock, "icons": icons}


def relief(blank: np.ndarray, S: dict) -> np.ndarray:
    """Normals (nx, ny) packed to uint8 from the gem's own trim brightness plus the trim's bevel."""
    lum = blank.astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    metal = S["metal"].astype(np.float32) / 255
    h = _blur(np.clip(lum * metal, 0, 255).astype(np.uint8), 1.2) / 255 + 0.5 * _blur(S["trim"], 2.5) / 255
    gy, gx = np.gradient(h)
    k = P["normal_k"]
    nz = 1.0 / np.sqrt(1 + (k * gx) ** 2 + (k * gy) ** 2)
    nx, ny = -k * gx * nz * metal, -k * gy * nz * metal
    return np.round(np.stack([nx, ny], -1) * 127.5 + 127.5).clip(0, 255).astype(np.uint8)


# --------------------------------------------------------------------------- ramps
def gem_ramp(blank: np.ndarray, S: dict) -> tuple[np.ndarray, list[str]]:
    """256x3 foil ramp sampled from the blank's own trim (dark -> mid -> light)."""
    sel = (S["trim"] > 230)
    px = blank[sel].astype(np.float32) / 255
    lum = px @ np.array([0.299, 0.587, 0.114], np.float32)
    order = np.argsort(lum)
    n = len(order)

    def win(a, b):
        return px[order[int(n * a):max(int(n * b), int(n * a) + 1)]].mean(0)

    dark, mid, light = win(0.05, 0.25), win(0.45, 0.65), win(0.88, 0.99)
    dark = dark * 0.7 + mid * 0.3
    light = light * 0.65 + 0.35

    def rot(c, deg):
        h, l, s = colorsys.rgb_to_hls(*c)
        return np.array(colorsys.hls_to_rgb((h + deg / 360) % 1, l, min(1, s * 1.15)), np.float32)

    stops = [rot(dark, -12), rot(mid, 0), rot(light, 12)]
    t = np.linspace(0, 1, 256)[:, None]
    ramp = np.where(t < 0.5, stops[0] + (stops[1] - stops[0]) * (t / 0.5), stops[1] + (stops[2] - stops[1]) * ((t - 0.5) / 0.5))
    hexes = ["#%02X%02X%02X" % tuple(int(round(v * 255)) for v in s) for s in stops]
    return np.clip(ramp, 0, 1).astype(np.float32), hexes


# --------------------------------------------------------------------------- frame
class Renderer:
    def __init__(self, S: dict, normals: np.ndarray, ramp: np.ndarray, cap_trim: float, k: float = 1.0):
        self.k = k
        T = S["trim"].astype(np.float32) / 255
        F = S["fil"].astype(np.float32) / 255
        M = S["med"].astype(np.float32) / 255
        G = S["margin"].astype(np.float32) / 255
        act = np.flatnonzero(((T > 0) | (F > 0) | (M > 0) | (G > 0)).ravel())
        self.act = act
        y, x = np.divmod(act, W)
        self.x, self.y = x.astype(np.float32) + 0.5, y.astype(np.float32) + 0.5
        th = math.radians(P["theta"])
        span = W * math.cos(th) + H * math.sin(th)
        self.d = (self.x * math.cos(th) + self.y * math.sin(th)) / span
        self.bw = P["band_w"] * W / span
        self.T, self.F, self.M, self.G = T.ravel()[act], F.ravel()[act], M.ravel()[act], G.ravel()[act]
        n = normals.reshape(-1, 2)[act].astype(np.float32) / 127.5 - 1
        self.nx, self.ny = n[:, 0], n[:, 1]
        left = self.x < W / 2
        (lx, ly, lr), (rx, ry, rr) = S["icons"]
        self.icx = np.where(left, lx, rx).astype(np.float32)
        self.icy = np.where(left, ly, ry).astype(np.float32)
        self.icr = np.where(left, lr, rr).astype(np.float32)
        self.ramp, self.cap_trim = ramp, cap_trim
        self.gsel = np.flatnonzero(self.G > 0)

    def _ramp(self, i):
        return self.ramp[np.clip(np.round(np.clip(i, 0, 1) * 255).astype(np.int32), 0, 255)]

    def frame(self, base: np.ndarray, tx: float, ty: float) -> np.ndarray:
        """base: HxWx3 uint8 card. Returns the lit card (uint8)."""
        flat = base.reshape(-1, 3)
        b = flat[self.act].astype(np.float32) / 255
        mag = min(1.0, math.hypot(tx, ty))
        # margin parallax: sample the card behind the frame, shifted against the tilt (bilinear)
        g = self.gsel
        if len(g):
            sx = np.clip(self.x[g] - 0.5 - P["parallax"] * tx, 0, W - 1.001)
            sy = np.clip(self.y[g] - 0.5 - P["parallax"] * ty, 0, H - 1.001)
            x0, y0 = sx.astype(np.int32), sy.astype(np.int32)
            fx, fy = (sx - x0)[:, None], (sy - y0)[:, None]
            img = base.astype(np.float32) / 255
            s = (img[y0, x0] * (1 - fx) * (1 - fy) + img[y0, x0 + 1] * fx * (1 - fy)
                 + img[y0 + 1, x0] * (1 - fx) * fy + img[y0 + 1, x0 + 1] * fx * fy)
            gw = self.G[g][:, None]
            b[g] = b[g] * (1 - gw) + s * gw
        # shine band over the trim and filigree, lit where the relief faces the tilt
        c = 0.5 + P["band_travel"] * (tx + ty) / 2
        band = np.exp(-(((self.d - c) / self.bw) ** 2))
        ll = (tx / max(math.hypot(tx, ty), 1e-3) * mag, ty / max(math.hypot(tx, ty), 1e-3) * mag)
        facing = np.clip(P["facing_rest"] + P["facing_gain"] * (self.nx * ll[0] + self.ny * ll[1]), 0, 1)
        strength = P["band_rest"] + P["band_gain"] * mag
        walk = P["hue_walk"] * (tx - ty)
        idx = 0.5 + 0.2 * np.sin(2 * math.pi * (1.7 * self.d + 0.25 * (tx - ty))) + walk
        k = self.k
        amb = P["ambient"] * k
        tot = np.minimum(self.cap_trim * k, amb + strength * k * band * facing)
        wgt = np.clip(self.T + P["fil"] * self.F, 0, 1)[:, None]
        add = wgt * (amb * self._ramp(idx) + (tot - amb)[:, None] * self._ramp(idx + P["band_lift"]))
        # medallions: one soft glint per dome, both identical and in sync
        sx = self.icx + P["spec_offset"] * self.icr * tx
        sy = self.icy + P["spec_offset"] * self.icr * ty
        spec = np.exp(-(((self.x - sx) ** 2 + (self.y - sy) ** 2) / (P["spec_size"] * self.icr) ** 2))
        a_med = k * np.minimum(P["cap_med"], 0.02 + 0.08 * spec * (0.5 + 0.5 * mag)) * self.M
        add += a_med[:, None] * (0.5 + 0.5 * self.ramp[217])
        # margin: wide faint holographic sweep
        wide = np.exp(-(((self.d - c) / P["margin_w"]) ** 2))
        idx2 = 0.5 + 0.35 * np.sin(2 * math.pi * (1.2 * self.d + 0.8 * self.y / H + 0.2 * (tx + ty))) + walk
        a_m = k * np.minimum(P["cap_margin"], P["margin_rest"] + (P["cap_margin"] - P["margin_rest"]) * wide) * self.G
        add += a_m[:, None] * self._ramp(idx2)
        out = b + add   # plain added light, already capped per layer (no screen/dodge, no white-out)
        res = flat.copy()
        res[self.act] = np.clip(np.round(out * 255), 0, 255).astype(np.uint8)
        return res.reshape(H, W, 3)


def loop_tilt(k: int, n: int) -> tuple[float, float]:
    ph = 2 * math.pi * k / n
    a = P["loop_amp"]
    return a * math.sin(ph), a * P["loop_ty_scale"] * math.sin(ph - P["loop_ty_phase"])

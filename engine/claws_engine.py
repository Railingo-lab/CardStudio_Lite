# -*- coding: utf-8 -*-
"""Claws of the Eagle card engine (CardStudio).

One module for every card: characters (gag + chronicle), gems, Blood rarity,
German/Soviet equipment, items, occult, named allies.

Merged from cards/_render_lilly_pool.py (live compositor), cards/build_cards.py
(power bands, rarity ladder) and the 9-24 equipment rebake script.

Locks kept exactly as the live line:
  * art clipped to the hard *_art-well_mask; frame/trim always on top
  * face-first cover fit: pin the top, crop only from the bottom
  * isolated cutouts sit on the dark period wash (no white pad)
  * type label on *_Type_Mask; shared gold fist + number on *_Power_Mask
    (equipment: Helben seat. Other types, Samuel 2026-10-03: fist dy 0,
    number centred on its own ink)
  * blood drops at 1.5x body size, bottom right of the description
  * description inset to *_discription_mask; deck banner stretched in the top bar
  * gem blanks with real texture wash: 36% title, ~20% description
  * Blood rarity: blood.jpg wash at 36% (explicit desc_wash wins)
Per-card art controls (new): art_zoom (1.0), art_dx / art_dy (pixels).
At zoom 1 and 0/0 the output is identical to the old line.
Text position (Samuel 9-25): per-element nudges, blank level (blank_offsets.json
in ROOT) + card level (row "text_offsets"). All 0 = identical to the old line.
"""
from __future__ import annotations
import json, os, re
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont
import numpy as np

ENGINE_DIR = Path(__file__).resolve().parent
STUDIO = ENGINE_DIR.parent
_LEGACY = STUDIO / "assets"  # R\cards retired 2026-10-01; never fall back outside CardStudio


def _pick_root() -> Path:
    env = os.environ.get("CLAWS_ROOT")
    if env:
        return Path(env)
    if (STUDIO / "assets" / "blanks").exists():
        return STUDIO / "assets"
    return _LEGACY


BASE = ROOT = _pick_root()
_FONT_NAMES = ("pala.ttf", "palab.ttf", "georgiab.ttf")


def _font_dir():
    local = ROOT / "fonts"
    if all((local / n).exists() for n in _FONT_NAMES):
        return local
    if os.name == "nt":
        return Path(r"C:\Windows\Fonts")
    return _FontFinder(local)


# Linux / macOS (CardStudio_Linux, 2026-12-03). Windows is unchanged (above).
# The card fonts are Windows fonts. Copy pala.ttf, palab.ttf and georgiab.ttf from C:\Windows\Fonts into
# assets/fonts and bakes match Windows exactly. Without them each font is looked for in this order:
#   1. the Windows file (any capitalisation) in assets/fonts or the system font folders
#      (the ttf-mscorefonts-installer package puts Georgia there);
#   2. the closest free font: Palatino -> URW P052 / TeX Gyre Pagella, Georgia -> Gelasio, last DejaVu Serif;
#   3. whatever fontconfig (fc-match) offers for the family.
# FONTS.substitutes lists every font that was swapped, so Card Studio can say the bakes won't match Windows.
_FONT_ALIASES = {
    "pala.ttf": (("pala.ttf", "palatino linotype.ttf"), "Palatino Linotype:regular",
                 ("p052-roman.otf", "p052-roman.ttf", "p052-roman.t1", "texgyrepagella-regular.otf",
                  "urwpalladiol-roma.otf", "gelasio-regular.ttf", "dejavuserif.ttf")),
    "palab.ttf": (("palab.ttf", "palatino linotype bold.ttf"), "Palatino Linotype:bold",
                  ("p052-bold.otf", "p052-bold.ttf", "texgyrepagella-bold.otf",
                   "urwpalladiol-bold.otf", "gelasio-bold.ttf", "dejavuserif-bold.ttf")),
    "georgiab.ttf": (("georgiab.ttf", "georgia_bold.ttf", "georgia bold.ttf"), "Georgia:bold",
                     ("gelasio-bold.ttf", "p052-bold.otf", "texgyrepagella-bold.otf", "dejavuserif-bold.ttf")),
}
_SYSTEM_FONT_DIRS = (Path.home() / ".fonts", Path.home() / ".local/share/fonts", Path("/usr/local/share/fonts"),
                     Path("/usr/share/fonts"), Path("/Library/Fonts"), Path.home() / "Library/Fonts",
                     Path("/System/Library/Fonts"))


class _FontFinder:
    """Stands in for the fonts folder: FONTS / "pala.ttf" gives the best font file this computer has."""

    def __init__(self, local: Path):
        self.local = local
        self.substitutes = {}  # "pala.ttf" -> the file used instead
        self._cache, self._index = {}, None

    def _files(self) -> dict:
        if self._index is None:
            self._index = {}
            for d in (self.local,) + _SYSTEM_FONT_DIRS:  # earlier folders win
                if not d.is_dir():
                    continue
                for dirpath, _dirs, names in os.walk(d):
                    for n in names:
                        self._index.setdefault(n.lower(), Path(dirpath) / n)
        return self._index

    def _resolve(self, name: str) -> Path:
        same, family, close = _FONT_ALIASES.get(name.lower(), ((name.lower(),), "", ()))
        files = self._files()
        for n in same:
            if n in files:
                return files[n]
        for n in close:
            if n in files:
                self.substitutes[name] = files[n]
                return files[n]
        if family:
            import subprocess
            try:
                out = subprocess.run(["fc-match", "-f", "%{file}", family], capture_output=True, text=True, timeout=5)
                if out.returncode == 0 and out.stdout.strip() and Path(out.stdout.strip()).is_file():
                    self.substitutes[name] = Path(out.stdout.strip())
                    return self.substitutes[name]
            except (OSError, subprocess.SubprocessError):
                pass
        return self.local / name  # not found: the bake fails with the usual "cannot open resource"

    def __truediv__(self, name) -> Path:
        name = str(name)
        if name not in self._cache:
            self._cache[name] = self._resolve(name)
        return self._cache[name]

    def __str__(self) -> str:
        used = {n: str(self / n) for n in _FONT_NAMES}
        return "; ".join(f"{n} -> {p}" for n, p in used.items())


def font_substitutes() -> dict:
    """{windows font name: file used instead} when this computer lacks the Windows card fonts; {} otherwise."""
    if isinstance(FONTS, _FontFinder):
        for n in _FONT_NAMES:
            FONTS / n
        return dict(FONTS.substitutes)
    return {}


OUT = STUDIO / "exports"
BLANKS = BASE / "blanks"
GEMS = BLANKS / "gems"
TEXTURES = BASE / "art" / "textures"
# Interim texture map (Samuel/Jackson/Helben): amethyst/tanzanite JPGs TBD → sapphire
GEM_TEXTURE_FOR = {
    "amethyst_isabella.jpg": "Amethyst.jpg",
    "diamond_andreas.jpg": "diamond.jpg",
    "ruby_lilly.jpg": "ruby.jpg",
    "tanzanite_ida.jpg": "Tanzanite.jpg",
    # "peridot_damian.jpg": "Peridot.jpg",  # not wired (damian rename 2026-10-04): turning it on changes damian_chr_10's description wash from diamond to Peridot.
    "topaz_grigori.jpg": "Topaz.jpg",
    "emerald_chadovsky.jpg": "emerald.jpg",
}
TYPE_TEXTURE_FOR = {
    "PSYCHIC": "ruby.jpg",
    "MAGIC": "Amethyst.jpg",
    "SHADOW": "Tanzanite.jpg",
    "PHYSICAL": "diamond.jpg",
}
MASKS = BASE / "art" / "masks"
FONTS = _font_dir()

# Calibrated for 1216x1632 blanks (art bottom kisses type bar ~y 1105)
ART_BOX = (126, 221, 1090, 1104)  # full Magic well from hard PNG
SUBJECT_BOX = (126, 271, 1090, 1104)  # purple face frame; pocket above is overflow
DECK_BOX = (362, 58, 862, 122)  # exact maroon bar; stretch edge-to-edge

# Top-bar deck titles — ALL CAPS, fit to fill DECK_BOX
DECK_NAMES = {
    "IDA": "IDA'S DIPLO DECK",
    "ANDREAS": "ANDREAS DECK POLE",
    "CHADOVSKY": "CHADS WIFE DECK",
    "GRIGORI": "GRIGORI'S SATIN DECK",
    "ISABELLA": "BELLA'S HYPNO DECK",
    "DAMIAN": "DAMIAN BLOOD DECK",
    "LILLY": "THE LILLY CARE DECK",
}
DEFAULT_DECK = DECK_NAMES["LILLY"]

TITLE_BOX = (207, 149, 1009, 259)
TYPE_BOX = (108, 1100, 732, 1224)  # green left pocket only
POWER_BOX = (806, 1096, 1109, 1224)  # purple power pocket only
TEXT_BOX = (175, 1265, 1045, 1542)  # cream only; inset off chrome

INK = (42, 28, 18)
METAL = (214, 176, 74)
# Samuel 2026-12-01: chrome and icons moved out of art/ to assets/chrome and assets/icons (old place still read if present).
CHROME_DIR = next((p for p in (BASE / "chrome", BASE / "art" / "chrome") if (p / "physical_type_bar_final.png").exists()), BASE / "chrome")
ICONS_DIR = next((p for p in (BASE / "icons", BASE / "art" / "icons") if (p / "cut").is_dir()), BASE / "icons")
PSYCHIC_TYPE_BAR = CHROME_DIR / "psychic_type_bar.png"
# Type bars (Samuel 2026-11-29): one gold Cooper Black bar per type, chrome/<type>_type_bar_final.png
# (psychic, physical, magic, shadow, religion, chivalry, german, soviet). Drawn in the type plate in
# place of the plain type text. A type with no bar file keeps the text; PSYCHIC falls back to the old bar.
TYPE_BAR_DY = 7  # Samuel 2026-11-28 21:45: the bar sits ~7 px below the plate centre
TYPE_BAR_DY_BY_TYPE = {"RELIGION": 2}  # Samuel 2026-11-29: RELIGION "up a tad" (5 px higher)
TYPE_BAR_AIR = 0.92  # bar size in the plate (Samuel 2026-11-29: "a little bigger"; was 0.78; old PSYCHIC bar keeps 0.78)


def type_bar_for(typ):
    """The type plate bar for this type, or None (then the plain type text is drawn)."""
    p = CHROME_DIR / f"{str(typ).lower()}_type_bar_final.png"
    if p.exists():
        return p
    if str(typ).upper() == "PSYCHIC" and PSYCHIC_TYPE_BAR.exists():
        return PSYCHIC_TYPE_BAR
    return None


_TYPE_BAR_TRIM = {}


def type_bar_image(path):
    """The bar trimmed left/right to its lettering, so the lettering centres in the plate.
    Full height is kept, so every type keeps the same letter size."""
    k = str(path)
    if k not in _TYPE_BAR_TRIM:
        im = Image.open(path).convert("RGBA")
        bb = im.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
        _TYPE_BAR_TRIM[k] = im.crop((bb[0], 0, bb[2], im.height)) if bb else im
    return _TYPE_BAR_TRIM[k]


def type_word_centre_y(img) -> float:
    """Vertical centre of the WORD in a trimmed type bar (the icon on its left is ignored): split at the
    widest empty column run, then the word's letter rows (alpha > 128). Fraction of the image height."""
    k = ("word_y", id(img))
    if k not in _TYPE_BAR_TRIM:
        a = np.asarray(img.getchannel("A")) > 128
        cols = a.any(0)
        xs = np.nonzero(cols)[0]
        best, gap_at, run = 0, None, 0
        for x in range(int(xs.min()), int(xs.max()) + 1) if len(xs) else ():
            if not cols[x]:
                run += 1
            else:
                if run > best:
                    best, gap_at = run, x
                run = 0
        word = a[:, gap_at:] if gap_at else a
        ys = np.nonzero(word.any(1))[0]
        _TYPE_BAR_TRIM[k] = ((ys.min() + ys.max() + 1) / 2 / img.height) if len(ys) else 0.5
    return _TYPE_BAR_TRIM[k]


def type_bar_dy(img, bbox, air, pad=10) -> int:
    """Samuel 2026-12-03 (option B): the icon+word group stays centred left/right, and the word's letters
    sit on the tray's vertical centre. Replaces the fixed TYPE_BAR_DY nudges in the unified layout."""
    x0, y0, x1, y1 = bbox
    max_w, max_h = max(8, x1 - x0 - 2 * pad), max(8, y1 - y0 - 2 * pad)
    nh = min(max(1, int(round(img.height * min(max_w / img.width, max_h / img.height) * air))), max_h)
    py = y0 + (y1 - y0 - nh) // 2
    return int(round((y0 + y1) / 2 - (py + type_word_centre_y(img) * nh)))


PSYCHIC_POWER_FIST = CHROME_DIR / "psychic_power_fist.png"  # retired purple-outline clip (kept on disk)
SHARED_POWER_FIST = next((p for p in (ICONS_DIR / "power_fist.png", CHROME_DIR / "power_fist_shared.png") if p.exists()),
                         ICONS_DIR / "power_fist.png")  # one fist for everyone, incl. Lilly/Psychic (same file, now icons/power_fist.png)
# Type icons (Samuel 2026-10-09, cut by Overlay / QC): drawn in the power pocket in place of the fist
# (same slot and size), only on cards whose card_kind (or equipment status) names one. Units, characters
# and every other card keep the fist.
TYPE_ICON_DIR = ICONS_DIR / "cut"
TYPE_ICON_FOR_KIND = {
    "spell": "icon_spell.png",
    "trap": "icon_trap.png",
    "land": "icon_location.png",
    "location": "icon_location.png",
    "equipment": "icon_equipment.png",
    "one-shot equipment": "icon_equipment.png",
    "magical equipment": "icon_equipment.png",
}
# Card types (Samuel 2026-11-28): five types, card_kind = spell / trap / equipment / power / land.
# The older kind names still work everywhere (other tools may write them): they map onto the five.
CARD_TYPES = ("spell", "trap", "equipment", "power", "land")
KIND_ALIASES = {"location": "land", "unit": "power", "character": "power",
                "one-shot equipment": "equipment", "magical equipment": "equipment"}


def card_type(spec) -> str:
    """The card's type (one of CARD_TYPES), from card_kind old or new; "" when it has none."""
    k = str(spec.get("card_kind") or "").strip().lower()
    return KIND_ALIASES.get(k, k)

MASK_FOR = {
    "MAGIC": MASKS / "Magic_mask.jpg",
    "PHYSICAL": MASKS / "Physical_mask.jpg",
    "PSYCHIC": MASKS / "Psychic_mask.jpg",
    "SHADOW": MASKS / "Shadow_mask.jpg",
    "RELIGION": MASKS / "Religion_mask.jpg",
    "CHIVALRY": MASKS / "Chivalry_mask.jpg",
}

ART_WELL_FOR = {
    "MAGIC": MASKS / "Magic_art-well_mask.png",
    "PHYSICAL": MASKS / "Physical_art-well_mask.png",
    "PSYCHIC": MASKS / "Psychic_art-well_mask.png",
    "SHADOW": MASKS / "Shadow_art-well_mask.png",
    "RELIGION": MASKS / "Religion_art-well_mask.png",
    "CHIVALRY": MASKS / "Chivalry_art-well_mask.png",
    "GERMAN": MASKS / "German_art-well_mask.png",
    "SOVIET": MASKS / "Soviet_art-well_mask.png",
}

# Samuel Type_Mask = type-bar left pocket (was Name_Mask) (brain+TYPE), NOT title parchment.
TYPE_MASK_FOR = {
    "MAGIC": MASKS / "Magic_Type_Mask.png",
    "PHYSICAL": MASKS / "Physical_Type_Mask.png",
    "PSYCHIC": MASKS / "Psychic_Type_Mask.png",
    "SHADOW": MASKS / "Shadow_Type_Mask.png",
    "RELIGION": MASKS / "Religion_Type_Mask.png",
    "CHIVALRY": MASKS / "Chivalry_Type_Mask.png",
    "GERMAN": MASKS / "German_Type_Mask.png",
    "SOVIET": MASKS / "Soviet_Type_Mask.png",
}

# Aya Power_Mask = purple right pocket (fist + number).
POWER_MASK_FOR = {
    "MAGIC": MASKS / "Magic_Power_Mask.png",
    "PHYSICAL": MASKS / "Physical_Power_Mask.png",
    "PSYCHIC": MASKS / "Psychic_Power_Mask.png",
    "SHADOW": MASKS / "Shadow_Power_Mask.png",
    "RELIGION": MASKS / "Religion_Power_Mask.png",
    "CHIVALRY": MASKS / "Chivalry_Power_Mask.png",
    "GERMAN": MASKS / "German_Power_Mask.png",
    "SOVIET": MASKS / "Soviet_Power_Mask.png",
}

# Samuel discription_mask = parchment DESCRIPTION/Flavor/blood pocket (filename spelling locked).
DESCRIPTION_MASK_FOR = {
    "MAGIC": MASKS / "Magic_discription_mask.png",
    "PHYSICAL": MASKS / "Physical_discription_mask.png",
    "PSYCHIC": MASKS / "Psychic_discription_mask.png",
    "SHADOW": MASKS / "Shadow_discription_mask.png",
    "RELIGION": MASKS / "Religion_discription_mask.png",
    "CHIVALRY": MASKS / "Chivalry_discription_mask.png",
    "GERMAN": MASKS / "German_discription_mask.png",
    "SOVIET": MASKS / "Soviet_discription_mask.png",
}

# Samuel title_mask = name parchment under deck banner.
TITLE_MASK_FOR = {
    "MAGIC": MASKS / "Magic_title_mask.png",
    "PHYSICAL": MASKS / "Physical_title_mask.png",
    "PSYCHIC": MASKS / "Psychic_title_mask.png",
    "SHADOW": MASKS / "Shadow_title_mask.png",
    "RELIGION": MASKS / "Religion_title_mask.png",
    "CHIVALRY": MASKS / "Chivalry_title_mask.png",
    "GERMAN": MASKS / "German_title_mask.png",
    "SOVIET": MASKS / "Soviet_title_mask.png",
}



# Legacy combined mask (fallback only).
NAME_POWER_MASK_FOR = {
    "MAGIC": MASKS / "Magic_Name_&_Power_Mask.png",
    "PHYSICAL": MASKS / "Physical_Name_&_Power_Mask.png",
    "PSYCHIC": MASKS / "Psychic_Name_&_Power_Mask.png",
    "SHADOW": MASKS / "Shadow_Name_&_Power_Mask.png",
    "RELIGION": MASKS / "Religion_Name_&_Power_Mask.png",
    "CHIVALRY": MASKS / "Chivalry_Name_&_Power_Mask.png",
    "GERMAN": MASKS / "German_Name_&_Power_Mask.png",
    "SOVIET": MASKS / "Soviet_Name_&_Power_Mask.png",
}








# Samuel 2026-12-01: the blanks made by tools/blank_builder all share Lilly's card dimensions (PSYCHIC geometry),
# so every type uses the same new masks (art well, trim chrome, title, type, power, description). Samuel keeps
# copies at the front of assets/art/masks (art_mask.png, psychic_trim_mask_3.png, title_mask.png, type_mask.png,
# power_mask.png, description_mask.png); the originals are in assets/art/masks/sections/psychic (fallback).
# The old per-type masks are in assets/art/masks/old/ and the old blanks in
# assets/blanks/_older_versions/before_blank_builder_20261201/: going back means moving both back and setting False.
UNIFIED_LAYOUT = True
if UNIFIED_LAYOUT:
    SECTION_MASKS = MASKS / "sections" / "psychic"
    for _d, _name in ((MASK_FOR, "psychic_trim_mask_3.png"), (ART_WELL_FOR, "art_mask.png"),
                      (TYPE_MASK_FOR, "type_mask.png"), (POWER_MASK_FOR, "power_mask.png"),
                      (DESCRIPTION_MASK_FOR, "description_mask.png"), (TITLE_MASK_FOR, "title_mask.png"),
                      (NAME_POWER_MASK_FOR, None)):
        _p = _d["PSYCHIC"]
        if _name:
            _p = next((p for p in (MASKS / _name, SECTION_MASKS / _name) if p.exists()), _p)
        for _k in ("MAGIC", "PHYSICAL", "PSYCHIC", "SHADOW", "RELIGION", "CHIVALRY", "GERMAN", "SOVIET"):
            _d[_k] = _p
    del _d, _name, _p, _k


def deck_box():
    """Samuel 2026-12-03 (option C): in the unified layout the deck name is centred on the banner mask's flat part,
    inset 10 px at the sides and 9 px top and bottom. The old layout keeps DECK_BOX."""
    if UNIFIED_LAYOUT:
        bm = next((q for q in (MASKS / "banner_mask.png", MASKS / "sections" / "psychic" / "banner_mask.png") if q.exists()), None)
        fb = power_flat_box(bm) if bm else None
        if fb:
            return (fb[0] + 10, fb[1] + 9, fb[2] - 10, fb[3] - 9)
    return DECK_BOX


# ---------------------------------------------------------------- CardStudio API
_CUR: dict = {}
LAST_INFO: dict = {}  # filled by render_image: overflow, body_size, offsets, family, boxes, ink, clipped

# ---------------------------------------------------------------- text position (Samuel 9-25)
# Elements the studio can nudge. Offsets only ADD to coordinates; 0/0 = old pixels.
TEXT_ELEMS = ("deck", "title", "type", "power", "desc", "flavor", "blood")
_BO_CACHE: dict = {"key": None, "data": {}}


def _off_pair(v):
    """[dx, dy] -> (int, int) or None when bad / all zero."""
    try:
        dx, dy = int(round(float(v[0]))), int(round(float(v[1])))
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    return (dx, dy) if (dx or dy) else None


def clean_offsets(d) -> dict:
    """Keep only known elements with nonzero int pairs: {elem: [dx, dy]}."""
    out = {}
    if isinstance(d, dict):
        for k in TEXT_ELEMS:
            p = _off_pair(d.get(k)) if k in d else None
            if p:
                out[k] = [p[0], p[1]]
    return out


def blank_family(spec):
    """Geometry family of the blank: gem blank stem, <nation>_equipment, or the type (rarity ignored).
    None when the row can't name one yet (no type)."""
    try:
        if spec.get("gem") and (GEMS / spec["gem"]).exists():
            return Path(spec["gem"]).stem
        if spec.get("equipment"):
            return f"{str(spec['equipment']).lower()}_equipment"
        t = str(spec.get("type") or "").strip().lower()
        return t or None
    except Exception:
        return None


def blank_offsets_path() -> Path:
    return ROOT / "blank_offsets.json"


def load_blank_offsets() -> dict:
    """{"version": 1, "blanks": {family: {elem: [dx, dy]}}}; missing/corrupt file = empty. Cached by mtime."""
    p = blank_offsets_path()
    try:
        st = p.stat(); key = (str(p), st.st_mtime_ns, st.st_size)
    except OSError:
        key = (str(p), None, None)
    if key != _BO_CACHE["key"]:
        blanks = {}
        if key[1] is not None:
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                for fam, d in ((raw.get("blanks") or {}) if isinstance(raw, dict) else {}).items():
                    c = clean_offsets(d)
                    if c:
                        blanks[str(fam)] = c
            except Exception:
                blanks = {}
        _BO_CACHE.update(key=key, data=blanks)
    return {"version": 1, "blanks": {f: {e: list(v) for e, v in d.items()} for f, d in _BO_CACHE["data"].items()}}


def save_blank_offsets(data) -> Path:
    """Atomic write (tmp + os.replace), indent 1, zero entries dropped. Accepts the full doc or a bare {family: {...}}."""
    blanks = data.get("blanks", data) if isinstance(data, dict) else {}
    clean = {}
    for fam, d in (blanks or {}).items():
        c = clean_offsets(d)
        if c:
            clean[str(fam)] = c
    p = blank_offsets_path()
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "blanks": clean}, f, indent=1, ensure_ascii=False)
    os.replace(tmp, p)
    _BO_CACHE["key"] = None  # re-read on next load
    return p


def blank_offsets_for(family) -> dict:
    """{elem: (dx, dy)} blank-level nudges for one family (only nonzero ones)."""
    d = load_blank_offsets()["blanks"].get(family or "", {})
    return {e: (int(v[0]), int(v[1])) for e, v in d.items()}


def offsets_for(spec) -> dict:
    """Total nudge per element (blank + card), every element present, (0, 0) = none."""
    b = blank_offsets_for(blank_family(spec))
    c = clean_offsets(spec.get("text_offsets"))
    out = {}
    for e in TEXT_ELEMS:
        bx, by = b.get(e, (0, 0)); cx, cy = c.get(e, (0, 0))
        out[e] = (bx + cx, by + cy)
    return out


def _shift(box, off):
    """Box moved by (dx, dy); (0, 0) gives the same ints back."""
    dx, dy = off
    return (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy)


def _union(a, b):
    if not a: return b
    if not b: return a
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _overshoot(ink, area):
    """Pixels the ink sticks out past each side of area (0 when inside)."""
    return (max(0, area[0] - ink[0]), max(0, area[1] - ink[1]), max(0, ink[2] - area[2]), max(0, ink[3] - area[3]))


_FLAT_CACHE: dict = {}


def power_flat_box(mask_path, size=(1216, 1632)):
    """Helben 9-25: the power pocket has pointed ends, so centre on its flat part.
    x-range = columns (within the middle 50% of rows) whose white count >= 90% of the max column;
    y-range = full mask bbox. None when there is no mask."""
    if not mask_path or not Path(mask_path).exists():
        return None
    mask_path = Path(mask_path)
    key = (str(mask_path), mask_path.stat().st_mtime_ns, size)
    if key in _FLAT_CACHE:
        return _FLAT_CACHE[key]
    m = np.array(Image.open(mask_path).convert("L")) >= 128
    ys, xs = np.where(m)
    res = None
    if len(xs):
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        h = y1 - y0
        band = m[y0 + h // 4: y1 - h // 4] if h >= 4 else m[y0:y1]
        cols = band.sum(axis=0)
        good = np.where(cols >= 0.9 * cols.max())[0]
        fx0, fx1 = int(good.min()), int(good.max()) + 1
        mh, mw = m.shape[:2]
        tw, th = size
        if (mw, mh) != (tw, th):
            sx, sy = tw / mw, th / mh
            fx0, y0, fx1, y1 = int(fx0 * sx), int(y0 * sy), int(fx1 * sx), int(y1 * sy)
        res = (fx0, y0, fx1, y1)
    _FLAT_CACHE[key] = res
    return res


def _center_deltas(spec, axes: dict) -> tuple:
    """Render once with the current offsets; per element the (dx, dy) that puts the ink centre on the
    area centre for axis 'h' / 'v' / 'both'. Elements are independent, so one render serves all.
    Blood is vertical only (Mecan: the drops stay in the bottom-right corner)."""
    render_image(spec)
    boxes, ink = LAST_INFO.get("boxes", {}), LAST_INFO.get("ink", {})
    out = {}
    for e, axis in axes.items():
        if axis not in ("h", "v", "both"):
            raise ValueError(f"axis must be h, v or both, not {axis!r}")
        if e not in TEXT_ELEMS:
            raise ValueError(f"unknown text element {e!r}")
        if e == "blood":
            axis = "v"
        b, k = boxes.get(e), ink.get(e)
        if not b or not k:
            out[e] = (0, 0); continue
        dx = int(round((b[0] + b[2]) / 2 - (k[0] + k[2]) / 2)) if axis in ("h", "both") else 0
        dy = int(round((b[1] + b[3]) / 2 - (k[1] + k[3]) / 2)) if axis in ("v", "both") else 0
        out[e] = (dx, dy)
    return out, dict(LAST_INFO.get("offsets", {}))


def center_offsets(spec, elem, axis="both"):
    """New CARD-TOTAL offset (dx, dy) for elem so its ink is centred in its area on axis
    ('h', 'v', 'both'); the other axis keeps its current value. Blood: vertical only
    ('h'/'both' act as 'v'). The caller splits the total into blank / card level."""
    deltas, cur = _center_deltas(spec, {elem: axis})
    cx, cy = cur.get(elem, (0, 0)); dx, dy = deltas[elem]
    return (cx + dx, cy + dy)


def center_all_for_family(rows, family):
    """Blank-level offsets that centre every element on a representative card (first ok row of
    the family): desc/flavor horizontal only (Helben: short text must not float mid-parchment),
    others both ways. Blood is skipped (Mecan: its blank offset stays as it is).
    Returns {elem: (dx, dy)} blank-level values; {} when the family has no ok row."""
    rep = None
    for r in rows:
        if r.get("status", "ok") != "ok":
            continue
        try:
            if blank_family(normalize(r)) == family:
                rep = r; break
        except Exception:
            continue
    if rep is None:
        return {}
    axes = {e: ("h" if e in ("desc", "flavor") else "both") for e in TEXT_ELEMS if e != "blood"}
    deltas, cur = _center_deltas(rep, axes)
    card = clean_offsets(normalize(rep).get("text_offsets"))
    out = {}
    for e, (dx, dy) in deltas.items():
        tx, ty = cur.get(e, (0, 0))
        cx, cy = card.get(e, (0, 0))
        if e in ("desc", "flavor"):
            # Samuel 9-25: the wrap column is already centred in the mask (14 px each side), so the
            # blank level centres the column, not one card's short lines: x back to 0, y unchanged.
            out[e] = (0, ty - cy)
        else:
            out[e] = (tx + dx - cx, ty + dy - cy)
    return out


def _zoom() -> float:
    try:
        z = float(_CUR.get("art_zoom", 1.0) or 1.0)
    except (TypeError, ValueError):
        z = 1.0
    return max(0.2, min(z, 6.0))


def _dx() -> int:
    return int(round(float(_CUR.get("art_dx", 0) or 0)))


def _dy() -> int:
    return int(round(float(_CUR.get("art_dy", 0) or 0)))


def fit_cover_adj(art: Image.Image, w: int, h: int) -> Image.Image:
    """fit_cover plus zoom / x-y nudge. Zoom 1 and 0/0 calls fit_cover unchanged.
    Positive dx moves the art right, positive dy moves it down. The window is
    clamped so the well is always fully covered."""
    z, dx, dy = _zoom(), _dx(), _dy()
    if z == 1.0 and dx == 0 and dy == 0:
        return fit_cover(art, w, h)
    src = art.convert("RGBA") if art.mode == "RGBA" else art.convert("RGB")
    scale = max(w / src.width, h / src.height) * max(z, 1.0)
    nw = max(w, int(round(src.width * scale)))
    nh = max(h, int(round(src.height * scale)))
    src = src.resize((nw, nh), Image.Resampling.LANCZOS)
    left = (nw - w) // 2 - dx
    top = 0 - dy
    left = max(0, min(left, nw - w))
    top = max(0, min(top, nh - h))
    return src.crop((left, top, left + w, top + h))


def resolve(p) -> Path:
    """Card paths are stored relative to ROOT (assets folder); absolute paths still work."""
    p = Path(str(p))
    return p if p.is_absolute() else (ROOT / p)


def art_path_for(spec):
    """The card's art file, or None when the row has no art or the file isn't there."""
    a = spec.get("art")
    if not a:
        return None
    try:
        p = resolve(a)
        return p if p.is_file() else None
    except Exception:
        return None


def is_equipment(spec) -> bool:
    # Jackson 2026-10-11 (option 2): locations are never equipment-style; group decides, id prefix only if group missing
    if card_type(spec) == "land":  # land (old name: location)
        return False
    if spec.get("group"):
        return bool(spec.get("equipment")) or spec.get("group") == "equipment"
    return bool(spec.get("equipment")) or str(spec.get("id", "")).startswith("equip_")


def normalize(row: dict) -> dict:
    """Studio row (text=...) to engine spec (desc=...)."""
    s = dict(row)
    if "desc" not in s:
        s["desc"] = s.get("text", "")
    s.setdefault("flavor", "")
    s.setdefault("deck", DEFAULT_DECK)
    s["type"] = str(s.get("type", "MAGIC")).upper()
    s["rarity"] = str(s.get("rarity", "wood")).lower()
    if s.get("equipment") in ("", None):
        s.pop("equipment", None)
    for k in ("gem", "wash_tex"):
        if s.get(k) in ("", None):
            s.pop(k, None)
    if s.get("desc_wash") in ("", None):
        s.pop("desc_wash", None)
    # Test wash (Samuel 9-24): None/"" = off, existing auto wash untouched.
    if str(s.get("test_wash") or "").strip().lower() in ("", "none"):
        s.pop("test_wash", None)
    # Font size % for deck banner / type word / power number (100 = locked default).
    for k in ("deck_font_pct", "type_font_pct", "power_font_pct"):
        try:
            v = float(s.get(k) if s.get(k) not in ("", None) else 100)
        except (TypeError, ValueError):
            v = 100.0
        s[k] = max(50.0, min(200.0, v))
    # Text position (Samuel 9-25): card-level nudges; empty = key dropped (old rows untouched).
    to = clean_offsets(s.get("text_offsets"))
    if to:
        s["text_offsets"] = to
    else:
        s.pop("text_offsets", None)
    return s


def list_textures():
    """Every image in art/textures (for the studio's test-wash dropdown)."""
    if not TEXTURES.exists():
        return []
    return sorted(p.name for p in TEXTURES.iterdir()
                  if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"))


# Old power ladder (Mecan 0-15; Helben): Wood 0-2, Stone 3-4, Iron 5-6,
# Silver 7-8, Gold 9-11, Blood 12-14, Gemstone 15. rarity_for_power still
# answers that ladder for older tools. The studio uses rarity_for_blood.
RARITIES = ["wood", "stone", "iron", "silver", "gold", "blood", "gemstone"]


def rarity_for_power(power) -> str:
    pwr = max(0, min(15, int(power)))
    if pwr <= 2:
        return "wood"
    if pwr <= 4:
        return "stone"
    if pwr <= 6:
        return "iron"
    if pwr <= 8:
        return "silver"
    if pwr <= 11:
        return "gold"
    if pwr <= 14:
        return "blood"
    return "gemstone"


def rarity_for_blood(blood) -> str:
    """Blank from blood cost. Samuel, 2026-10-05: power is the damage, not the rarity.

    0 Wood, 1 Stone, 2 Iron, 3 Silver, 4 Gold, 5 Blood, 6 Gemstone.
    A cost above 6 still maps to Gemstone. The app warns when blood is over 6.
    """
    try:
        b = int(blood)
    except (TypeError, ValueError):
        return "wood"
    if b <= 0:
        return "wood"
    if b == 1:
        return "stone"
    if b == 2:
        return "iron"
    if b == 3:
        return "silver"
    if b == 4:
        return "gold"
    if b == 5:
        return "blood"
    return "gemstone"


def contact_sheet(paths, dest, cols=5, thumb=(300, 402)):
    paths = [Path(p) for p in paths]
    if not paths:
        return None
    rows = (len(paths) + cols - 1) // cols
    sheet = Image.new("RGB", (thumb[0] * cols + 20, thumb[1] * rows + 20 + 10 * (rows - 1)), (20, 16, 14))
    for i, p in enumerate(paths):
        im = Image.open(p).convert("RGB")
        im.thumbnail(thumb)
        r, c = divmod(i, cols)
        sheet.paste(im, (10 + c * thumb[0], 10 + r * (thumb[1] + 10)))
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dest, quality=90)
    return Path(dest)


def font(path, size):
    return ImageFont.truetype(str(path), size)


def fill_bar_text(card: Image.Image, text: str, font_path, bbox, fill, stroke=1, scale=1.0):
    """ALL CAPS deck title stretched end-to-end across the top bar."""
    x0, y0, x1, y1 = bbox
    bw, bh = x1 - x0, y1 - y0
    text = text.upper()
    # Size to fill bar height first
    size = max(12, bh - 8)
    f = None
    while size >= 12:
        f = font(font_path, size)
        # measure on a temp draw
        tmp = Image.new("RGBA", (1, 1))
        d = ImageDraw.Draw(tmp)
        bb = d.textbbox((0, 0), text, font=f, stroke_width=stroke)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        if th <= bh - 4:
            break
        size -= 1
    # Render glyph strip then stretch horizontally to fill width
    pad = 2
    strip_w = max(tw + 8, 8)
    strip_h = max(th + 8, 8)
    strip = Image.new("RGBA", (strip_w, strip_h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(strip)
    ox = (strip_w - tw) // 2 - bb[0]
    oy = (strip_h - th) // 2 - bb[1]
    sd.text((ox, oy), text, font=f, fill=fill + (255,), stroke_width=stroke, stroke_fill=(20, 12, 8, 255))
    target_w = max(int((bw - 2 * pad) * 0.94), 8)  # ~6% shrink; air off the ends
    target_h = min(bh - 2, strip_h)
    if scale != 1.0:
        target_w = max(8, min(bw, int(round(target_w * scale))))
        target_h = max(8, int(round(target_h * scale)))
    stretched = strip.resize((target_w, target_h), Image.Resampling.LANCZOS)
    px = x0 + (bw - target_w) // 2
    py = y0 + (bh - target_h) // 2
    card.paste(stretched, (px, py), stretched)
    a = stretched.getchannel("A").getbbox()  # Samuel 9-25: ink box for text position (pixels unchanged)
    return (px + a[0], py + a[1], px + a[2], py + a[3]) if a else None



def flavor_display(fl: str, no_quotes: bool = False, quotes: bool = False) -> str:
    """Aya 9-26: flavor that carries its own quotes is not wrapped again; straight quotes become curly.
    Aya 10-02 (Samuel): plain flavor is NOT wrapped by default any more. Row flag flavor_quotes=true
    opts in to the outer \u201c \u201d wrap (verified dialogue). flavor_no_quotes is kept but is now a no-op."""
    fl = fl or ""
    if '"' in fl or "\u201c" in fl:
        out, open_q = [], True
        for i, ch in enumerate(fl):
            if ch == '"':
                out.append("\u201c" if open_q else "\u201d"); open_q = not open_q
            elif ch == "'":
                prev = fl[i-1] if i else " "
                out.append("\u2018" if prev in " \n(\u201c\u2014" else "\u2019")
            else:
                out.append(ch)
        return "".join(out)
    if quotes and not no_quotes:
        return f"\u201c{fl}\u201d"
    return fl


def title_fit_box(typ, off):
    """Aya 9-26: fit the title to the visible parchment (title mask, inset 16 px), not the wider TITLE_BOX,
    so long titles shrink instead of running under the corner medallions."""
    x0, y0, x1, y1 = TITLE_BOX
    try:
        wb = white_bbox(TITLE_MASK_FOR.get(typ))
        if wb:
            x0, x1 = max(x0, wb[0] + 16), min(x1, wb[2] - 16)
    except Exception:
        pass
    return _shift((x0, y0, x1, y1), off)

def fit_text(draw, text, font_path, bbox, fill, max_size=36, min_size=12, stroke=0, scale=1.0):
    x0,y0,x1,y1 = bbox
    for size in range(max_size, min_size-1, -1):
        f = font(font_path, size)
        bb = draw.textbbox((0,0), text, font=f, stroke_width=stroke)
        tw, th = bb[2]-bb[0], bb[3]-bb[1]
        if tw <= (x1-x0-8) and th <= (y1-y0-4):
            if scale != 1.0:
                # Studio font %: take the fitted size, then scale it (may overhang; masks clip).
                f = font(font_path, max(6, int(round(size * scale))))
                bb = draw.textbbox((0,0), text, font=f, stroke_width=stroke)
                tw, th = bb[2]-bb[0], bb[3]-bb[1]
            xy = ((x0+x1-tw)//2, (y0+y1-th)//2)
            draw.text(xy, text, font=f, fill=fill,
                      stroke_width=stroke, stroke_fill=(20,12,8))
            return draw.textbbox(xy, text, font=f, stroke_width=stroke)  # Samuel 9-25: ink box
    f = font(font_path, min_size)
    draw.text((x0+4, y0+2), text, font=f, fill=fill)
    return draw.textbbox((x0+4, y0+2), text, font=f)

def fit_cover(art: Image.Image, w: int, h: int) -> Image.Image:
    """Cover-fill a rect. Face-first: pin top, crop excess from the bottom."""
    src = art.convert("RGBA") if art.mode == "RGBA" else art.convert("RGB")
    scale = max(w / src.width, h / src.height)
    nw = max(1, int(round(src.width * scale)))
    nh = max(1, int(round(src.height * scale)))
    src = src.resize((nw, nh), Image.Resampling.LANCZOS)
    left = (src.width - w) // 2
    top = 0
    return src.crop((left, top, left + w, top + h))


def fit_cover_top(art: Image.Image, w: int, h: int, top_bias: float = 0.0) -> Image.Image:
    """Cover-fit then crop from the top (optionally skip top_bias fraction)."""
    im = art.convert("RGBA") if art.mode == "RGBA" else art.convert("RGB")
    scale = max(w / im.width, h / im.height)
    nw, nh = max(1, int(round(im.width * scale))), max(1, int(round(im.height * scale)))
    im = im.resize((nw, nh), Image.Resampling.LANCZOS)
    # crop window pinned near top
    max_y0 = max(0, nh - h)
    y0 = int(round(max_y0 * min(max(top_bias, 0.0), 1.0)))
    x0 = max(0, (nw - w) // 2)
    return im.crop((x0, y0, x0 + w, y0 + h))


def blank_for(spec):
    if spec.get("gem"):
        g = GEMS / spec["gem"]
        if g.exists():
            return g
    # Nation equipment: blanks are german_equipment_{rarity}.jpg / soviet_equipment_{rarity}.jpg
    # Chrome type stays GERMAN/SOVIET via spec["type"].
    if spec.get("equipment"):
        nation = str(spec["equipment"]).lower()
        p = BLANKS / f"{nation}_equipment_{spec['rarity']}.jpg"
        if p.exists():
            return p
        raise FileNotFoundError(p)
    # Per-owner blank set (e.g. physical_damian_<rarity>.jpg, the "Physical-Damian" set) wins over the shared one.
    owner = str(spec.get("owner") or "").strip().lower()
    if owner and owner != "none":
        p = BLANKS / f"{spec['type'].lower()}_{owner}_{spec['rarity']}.jpg"
        if p.exists():
            return p
    p = BLANKS / f"{spec['type'].lower()}_{spec['rarity']}.jpg"
    if p.exists():
        return p
    raise FileNotFoundError(spec)


def period_wash(w: int, h: int) -> Image.Image:
    """Dark tobacco/olive wash — pocket + empty well behind isolated cutouts."""
    from PIL import ImageFilter
    yy, xx = np.mgrid[0:h, 0:w]
    nx = (xx - w / 2) / max(w / 2, 1)
    ny = (yy - h * 0.42) / max(h / 2, 1)
    rad = np.sqrt(nx * nx + ny * ny)
    center = np.clip(1 - rad, 0, 1)
    rng = np.random.default_rng(1944)
    small = rng.normal(0, 1, (max(2, h // 24), max(2, w // 24)))
    nrm = (small - small.min()) / max(float(small.max() - small.min()), 1e-6)
    cloud = np.array(
        Image.fromarray(np.uint8(np.clip(nrm * 255, 0, 255)))
        .resize((w, h), Image.Resampling.BICUBIC)
        .filter(ImageFilter.GaussianBlur(18)),
        dtype=np.float32,
    )
    cloud = (cloud - 128) / 128
    fine = rng.normal(0, 1, (h, w)).astype(np.float32)
    base = np.zeros((h, w, 3), dtype=np.float32)
    base[:, :, 0] = 42 + 20 * center + 10 * cloud + 3 * fine
    base[:, :, 1] = 34 + 16 * center + 8 * cloud + 2 * fine
    base[:, :, 2] = 27 + 10 * center + 5 * cloud + 2 * fine
    base -= np.clip((rad - 0.48) * 24, 0, 25)[:, :, None]
    return Image.fromarray(np.uint8(np.clip(base, 0, 255)), "RGB")


def is_cutout(im: Image.Image) -> bool:
    if "A" not in im.getbands():
        return False
    a = np.array(im.getchannel("A"))
    return bool(a.min() < 16 and (a < 16).mean() > 0.04)


def well_geometry(type_name: str):
    """Hard lossless PNG well. Returns (well_weight 0/1, full_box, subject_box).

    White = art allowed. Black = no art. JPEG soft edges are never used.
    Purple subject starts where the well opens fully; pocket above is overflow.
    """
    well_path = ART_WELL_FOR.get(type_name.upper())
    well_w = np.zeros((1632, 1216), dtype=np.float32)
    if well_path and well_path.exists():
        well_img = Image.open(well_path).convert("L")
        if well_img.size != (1216, 1632):
            well_img = well_img.resize((1216, 1632), Image.Resampling.NEAREST)
        well = np.array(well_img)
        # Hard threshold — no JPEG gray leakage
        well_w = (well >= 128).astype(np.float32)
        ys, xs = np.where(well_w > 0.5)
        if len(xs):
            x0, x1 = int(xs.min()), int(xs.max()) + 1
            y0, y1 = int(ys.min()), int(ys.max()) + 1
            full = (x0, y0, x1, y1)
            # Subject top: first row with a solid mid-width well (below nameplate pocket)
            subj_y0 = y0
            for y in range(y0, min(y0 + 120, y1)):
                if well_w[y, x0:x1].mean() > 0.85:
                    subj_y0 = y
                    break
            subject = (x0, subj_y0, x1, y1)
            return well_w, full, subject
    return well_w, ART_BOX, SUBJECT_BOX



def composite_layers(blank: Image.Image, art_path: Path, type_name: str, isolated: bool = False) -> Image.Image:
    """blank -> (wash) -> art in two rects -> frame/trim on top.

    Full well covers the nameplate pocket + purple so art can tuck under
    the title and still kiss MAGIC. Faces pin inside the purple subject
    frame. Isolated cutouts seat in purple; wash fills the pocket.
    """
    blank_rgb = blank.convert("RGB")
    if blank_rgb.size != (1216, 1632):
        blank_rgb = blank_rgb.resize((1216, 1632), Image.Resampling.LANCZOS)

    well_w, full, subject = well_geometry(type_name)
    fx0, fy0, fx1, fy1 = full
    sx0, sy0, sx1, sy1 = subject
    sw, sh = sx1 - sx0, sy1 - sy0
    fw, fh = fx1 - fx0, fy1 - fy0

    if art_path is None or not Path(art_path).is_file():
        # Missing art: dark empty well (same wash as behind cutouts), never a crash.
        src = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
        isolated = True
    else:
        src = Image.open(art_path)
    cut = is_cutout(src) or isolated
    under = blank_rgb.copy()

    if cut:
        wash = period_wash(fw, fh)
        under.paste(wash, (fx0, fy0))
        bias = float(_CUR.get("art_top_bias", 0.0))
        if _CUR.get("art_fit") == "top":
            # contain-ish: leave bottom air so speech bubbles clear MAGIC bar
            air = float(_CUR.get("art_air", 0.88))
            seated = src.convert("RGBA")
            scale = min(sw / seated.width, sh / seated.height) * air * _zoom()
            nw = max(1, int(round(seated.width * scale)))
            nh = max(1, int(round(seated.height * scale)))
            seated = seated.resize((nw, nh), Image.Resampling.LANCZOS)
            px = sx0 + (sw - nw) // 2 + _dx()
            py = sy0 + int(round((sh - nh) * bias)) + _dy()  # 0=top
            under.paste(seated, (px, py), seated)
        else:
            seated = fit_cover_adj(src.convert("RGBA"), sw, sh)
            if seated.mode != "RGBA":
                seated = seated.convert("RGBA")
            under.paste(seated, (sx0, sy0), seated)
    else:
        if _CUR.get("art_fit") == "top":
            air = float(_CUR.get("art_air", 0.88))
            bias = float(_CUR.get("art_top_bias", 0.0))
            art = src.convert("RGB")
            scale = min(sw / art.width, sh / art.height) * air * _zoom()
            nw = max(1, int(round(art.width * scale)))
            nh = max(1, int(round(art.height * scale)))
            art = art.resize((nw, nh), Image.Resampling.LANCZOS)
            px = sx0 + (sw - nw) // 2 + _dx()
            py = sy0 + int(round((sh - nh) * bias)) + _dy()
            under.paste(art, (px, py))
        else:
            art = fit_cover_adj(src.convert("RGB"), sw, sh)
            under.paste(art, (sx0, sy0))
        # pocket: expendable sky/background tucks under the nameplate
        if sy0 > fy0:
            band = min(16, sh)
            pocket = art.crop((0, 0, sw, band)).resize((sw, sy0 - fy0), Image.Resampling.BICUBIC)
            under.paste(pocket, (fx0, fy0))

    # Hard intersect: art may only exist inside the well. Wipe leakage first.
    ua = np.array(under.convert("RGBA"))
    blank_rgba = np.array(blank_rgb.convert("RGBA"))
    inside = well_w[:, :, None] > 0.5
    ua = np.where(inside, ua, blank_rgba)
    under_rgba = Image.fromarray(ua, "RGBA")

    frame = blank_rgb.convert("RGBA")
    alpha = 1.0 - well_w  # already hard 0/1

    mask_path = MASK_FOR.get(type_name.upper())
    if mask_path and mask_path.exists():
        mask = Image.open(mask_path).convert("L")
        if mask.size != (1216, 1632):
            mask = mask.resize((1216, 1632), Image.Resampling.LANCZOS)
        # Expand chrome by 4 px so art cannot bleed through MAGIC/0 curls.
        mask = mask.filter(ImageFilter.MaxFilter(9))
        m = np.array(mask).astype(np.float32) / 255.0
        m = np.clip((m - 0.08) / 0.42, 0.0, 1.0)
        alpha = np.maximum(alpha, m)
        # Type/power plate and text parchment are always frame, never art.
        alpha[1103:, :] = 1.0

    fa = np.array(frame)
    fa[:, :, 3] = (np.clip(alpha, 0, 1) * 255).astype(np.uint8)
    frame = Image.fromarray(fa, "RGBA")
    return Image.alpha_composite(under_rgba, frame).convert("RGB")


def paste_fit(card: Image.Image, path: Path, bbox, pad=6, air=0.94, align="center", dx=0, dy=0, halo=0):
    """Paste PNG fully inside bbox; width/height constrained, then air shrink.
    align: center | left (left keeps pad from the left rail).
    dx/dy nudge after align, clamped so the paste stays inside bbox.
    path may also be an already-open PIL image (type bars).
    """
    if isinstance(path, Image.Image):
        im = path.convert("RGBA")
    elif not path.exists():
        return False
    else:
        im = Image.open(path).convert("RGBA")
    x0,y0,x1,y1 = bbox
    bw, bh = x1-x0, y1-y0
    max_w = max(8, bw - 2*pad)
    max_h = max(8, bh - 2*pad)
    scale = min(max_w / im.width, max_h / im.height) * air
    nw = max(1, int(round(im.width * scale)))
    nh = max(1, int(round(im.height * scale)))
    # never spill
    nw = min(nw, max_w)
    nh = min(nh, max_h)
    im = im.resize((nw, nh), Image.Resampling.LANCZOS)
    if align == "left":
        px = x0 + pad
    else:
        px = x0 + (bw - nw)//2
    py = y0 + (bh - nh)//2
    px += int(dx)
    py += int(dy)
    # clamp inside bbox
    px = max(x0, min(px, x1 - nw))
    py = max(y0, min(py, y1 - nh))
    if halo:
        # Helben 9-24: dark outline so a gold fist reads on a gold pocket.
        a = im.split()[3].point(lambda v: 255 if v > 40 else 0)
        a = a.filter(ImageFilter.MaxFilter(2 * int(halo) + 1)).filter(ImageFilter.GaussianBlur(1))
        dark = Image.new("RGBA", im.size, (28, 16, 4, 0))
        dark.putalpha(a.point(lambda v: int(v * 0.9)))
        card.alpha_composite(dark, (px, py)) if card.mode == "RGBA" else card.paste(dark, (px, py), dark)
    card.paste(im, (px, py), im)
    return True


def pocket_is_gold(card: Image.Image, bbox) -> bool:
    """True when the power pocket itself is gold, so the gold fist would vanish into it."""
    x0, y0, x1, y1 = bbox
    w, h = x1 - x0, y1 - y0
    reg = np.asarray(card.convert("RGB").crop((x0 + w // 10, y0 + h // 4, x0 + w // 2, y1 - h // 4)), dtype=np.float32)
    r, g, b = reg[..., 0].mean(), reg[..., 1].mean(), reg[..., 2].mean()
    return r > 140 and g > 95 and (r - b) > 70 and (g - b) > 35


def power_mask_for(spec):
    """Power_Mask for this card. A blank-specific <Type>_Power_Mask__<blank stem>.png wins when its
    drawn pocket sits elsewhere (Overlay / QC 2026-10-03: peridot_damian), else the type mask."""
    base = POWER_MASK_FOR.get(str(spec.get("type", "")).upper())
    if base is None:
        return None
    try:
        p = base.with_name(f"{base.stem}__{Path(blank_for(spec)).stem}.png")
        if p.exists():
            return p
    except Exception:
        pass
    return base


def type_icon_for(spec):
    """Type icon PNG for this card, or None (then nothing changes on the card).
    card_kind wins; symbol bear_trap = trap; otherwise equipment cards (equip_ id / equipment key) get the pack,
    except places whose text starts "Location." (they have no card_kind yet)."""
    kind = str(spec.get("card_kind") or "").strip().lower()
    name = TYPE_ICON_FOR_KIND.get(kind)
    if name is None and str(spec.get("symbol") or "").strip().lower() == "bear_trap":
        name = TYPE_ICON_FOR_KIND["trap"]
    # Places filed under equipment (equip_chr5_* with "Location." text) are not equipment: no pack.
    if name is None and not kind and is_equipment(spec) and not str(spec.get("text") or spec.get("desc") or "").startswith("Location."):
        name = TYPE_ICON_FOR_KIND["equipment"]
    if name is None:
        return None
    p = TYPE_ICON_DIR / name
    return p if p.exists() else None


def power_fist_for(type_name: str) -> Path:
    """One cleaner gold fist for every type (Psychic included). Purple-outline retired."""
    return SHARED_POWER_FIST


def paste_power_chrome(card: Image.Image, power: int, bbox, type_name: str = "PSYCHIC", halo: int = 0, num_scale: float = 1.0, icon=None):
    """Fist icon left + gold power number right inside Power_Mask pocket.
    Samuel 2026-10-09 01:05: a type icon (icon=Path) takes the fist's slot and size; power 0 draws no number."""
    x0,y0,x1,y1 = bbox
    bw, bh = x1-x0, y1-y0
    # leave ~45% width for number
    icon_box = (x0, y0, x0 + int(bw*0.52), y1)
    num_box = (x0 + int(bw*0.48), y0, x1, y1)
    fist = icon if icon is not None else power_fist_for(type_name)
    if UNIFIED_LAYOUT and fist.exists():
        # Samuel 2026-12-03 (option C): every type's icon at the same size (pad 4, air 0.94; German/Soviet were 0.78),
        # and with no number (power 0) the icon is centred on the pocket's flat part.
        if int(power) == 0:
            pm = POWER_MASK_FOR.get("PSYCHIC")
            fb, wb = power_flat_box(pm), white_bbox(pm)
            # flat-part centre, carried along with any power nudge (bbox is the shifted mask box)
            cx = (fb[0] + fb[2]) // 2 + (x0 - wb[0]) if (fb and wb) else (x0 + x1) // 2
            w = int(bw * 0.52)
            paste_fit(card, fist, (cx - w // 2, y0, cx - w // 2 + w, y1), pad=4, dx=0, dy=0, halo=halo)
            return True
        paste_fit(card, fist, icon_box, pad=4, dx=14, dy=0, halo=halo)
    elif fist.exists():
        # Overlay / QC 2026-10-03 (Samuel): every Power_Mask is now drawn on its blank's pocket
        # (the drawn inner outline grown evenly), so the fist centres on the mask alone.
        # The rightward nudge stays (dx=14, was 16 against the old mask): the pocket's left end is a
        # point (flat side starts ~21 px in), so the fist sits 15 px right of the left-half centre.
        # Equipment keeps Helben's smaller fist (pad 8, air 0.78) but drops the old seat nudge
        # (dx=6, dy=-4) and uses the same centring.
        if str(type_name).upper() in ("GERMAN", "SOVIET"):
            paste_fit(card, fist, icon_box, pad=8, air=0.78, dx=14, dy=0, halo=halo)  # Helben 9-24 size
        else:
            paste_fit(card, fist, icon_box, pad=4, dx=14, dy=0, halo=halo)
    if int(power) == 0:
        return True  # Samuel 2026-10-09: power 0 shows no number
    draw = ImageDraw.Draw(card)
    if str(type_name).upper() in ("GERMAN", "SOVIET"):
        # Helben 9-24: center by ink box (Georgia old-style 3/5/7/9 dip), lift 6.
        fit_text_ink(draw, str(power), FONTS/"georgiab.ttf", num_box, METAL, 56, 20, 2, dy=-6, scale=num_scale)
    else:
        # Samuel 2026-10-03: the font box left the digit low. Center on its ink.
        fit_text_ink(draw, str(power), FONTS/"georgiab.ttf", num_box, METAL, 56, 20, 2, dy=0, scale=num_scale)
    return True


def fit_text_ink(draw, text, font_path, bbox, fill, max_size=36, min_size=12, stroke=0, dy=0, scale=1.0):
    """Center by the glyphs' own ink box, not the baseline. Size from '8's so digits match."""
    x0,y0,x1,y1 = bbox
    ref = "8" * max(1, len(text))
    f = font(font_path, min_size)
    for size in range(max_size, min_size-1, -1):
        f = font(font_path, size)
        rb = draw.textbbox((0,0), ref, font=f, stroke_width=stroke)
        if (rb[2]-rb[0]) <= (x1-x0-8) and (rb[3]-rb[1]) <= (y1-y0-4):
            break
    if scale != 1.0:
        f = font(font_path, max(6, int(round(f.size * scale))))
    bb = draw.textbbox((0,0), text, font=f, stroke_width=stroke)
    tw, th = bb[2]-bb[0], bb[3]-bb[1]
    x = (x0+x1)//2 - tw//2 - bb[0]
    y = (y0+y1)//2 - th//2 - bb[1] + int(dy)
    draw.text((x, y), text, font=f, fill=fill, stroke_width=stroke, stroke_fill=(20,12,8))



DESC_MIN_SIZE = 20  # smallest description size before a card is reported as overflowing


def blood_pad_box(bbox=TEXT_BOX, body_size=28, cost=6):
    """Bottom-right clear zone reserved for blood drops (text wraps fully above)."""
    x0, y0, x1, y1 = bbox
    drop_h = max(18, int(round(body_size * 1.5)))
    drop_w = max(12, int(round(drop_h * 0.72)))
    gap = max(3, drop_w // 5)
    n = max(1, min(int(cost or 1), 6))
    need = n * drop_w + (n - 1) * gap + 36
    # taller than drop row so flavor never shares the drop baseline
    pad_h = drop_h + 36
    return (x1 - need, y1 - pad_h, x1, y1)


def draw_blood_cost(card: Image.Image, cost, bbox=TEXT_BOX, body_size=28):
    """Mecan/Jackson: blood cost bottom-right. Drops at 1.5× body font.
    Repeated drops default; compact xN only if too tight.
    """
    if cost is None:
        return
    cost = int(cost)
    if cost <= 0:
        return
    x0, y0, x1, y1 = bbox
    draw = ImageDraw.Draw(card)
    # drop size from body font (1.5×)
    drop_h = max(18, int(round(body_size * 1.5)))
    drop_w = max(12, int(round(drop_h * 0.72)))
    gap = max(3, drop_w // 5)
    blood = (160, 18, 28)
    edge = (90, 8, 14)

    def one_drop(cx, cy):
        # teardrop
        draw.ellipse((cx - drop_w//2, cy - drop_h//2 + drop_h//5, cx + drop_w//2, cy + drop_h//2), fill=blood, outline=edge)
        tip = drop_h//2 + 2
        draw.polygon([(cx, cy - tip), (cx - drop_w//3, cy - drop_h//6), (cx + drop_w//3, cy - drop_h//6)], fill=blood)

    max_w = (x1 - x0) - 36
    need = cost * drop_w + (cost - 1) * gap
    cy = y1 - 10 - drop_h // 2
    if need <= max_w and cost <= 6:
        start_x = x1 - 16 - need
        for i in range(cost):
            one_drop(start_x + i * (drop_w + gap) + drop_w // 2, cy)
    else:
        # compact: one drop + xN
        try:
            f = ImageFont.truetype(str(FONTS / "georgiab.ttf"), max(16, int(body_size * 1.1)))
        except Exception:
            f = ImageFont.load_default()
        label = f"x{cost}"
        try:
            bb = draw.textbbox((0, 0), label, font=f)
            tw = bb[2] - bb[0]
        except Exception:
            tw = 24
        cx = x1 - 16 - tw - gap - drop_w // 2
        one_drop(cx, cy)
        draw.text((cx + drop_w // 2 + gap, cy - body_size // 2), label, font=f, fill=blood)


def white_bbox(mask_path: Path, thr: int = 128, size=(1216, 1632)):
    """Tight bbox of hard-white region on a B/W mask PNG.
    Masks that are not the blank size (Chivalry is 1200x1600) get scaled
    into blank space so the first text line is not clipped off the parchment.
    """
    if not mask_path or not mask_path.exists():
        return None
    m = np.array(Image.open(mask_path).convert("L"))
    ys, xs = np.where(m >= thr)
    if len(xs) == 0:
        return None
    x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    mh, mw = m.shape[:2]
    tw, th = size
    if (mw, mh) != (tw, th):
        sx, sy = tw / mw, th / mh
        x0, y0, x1, y1 = int(x0 * sx), int(y0 * sy), int(x1 * sx), int(y1 * sy)
    return (x0, y0, x1, y1)


def apply_hard_mask(overlay: Image.Image, mask_path: Path, thr: int = 128) -> Image.Image:
    """Hard-clip overlay alpha to white of mask (black kills)."""
    if not mask_path or not mask_path.exists():
        return overlay
    mask = Image.open(mask_path).convert("L")
    if mask.size != overlay.size:
        mask = mask.resize(overlay.size, Image.Resampling.NEAREST)
    m = np.where(np.array(mask) >= thr, 255, 0).astype(np.uint8)
    oa = np.array(overlay)
    oa[:, :, 3] = (oa[:, :, 3].astype(np.float32) * (m.astype(np.float32) / 255.0)).astype(np.uint8)
    return Image.fromarray(oa, "RGBA")


def apply_name_power_mask(overlay: Image.Image, type_name: str) -> Image.Image:
    """Legacy fallback: hard-clip to combined Name_&_Power_Mask."""
    path = NAME_POWER_MASK_FOR.get(type_name.upper())
    if not path or not path.exists():
        return overlay
    return apply_hard_mask(overlay, path, thr=100)


def description_gem_wash(card: Image.Image, type_name: str, gem_name: str | None, strength: float = 0.36, desc_strength: float | None = None) -> Image.Image:
    """Gem wash: real texture overlay through title_mask ~strength + discription_mask ~0.55x; full desc wash incl. blood drops."""
    if not gem_name or (strength <= 0 and not desc_strength):
        return card
    # wash_tex / direct texture filename (e.g. blood.jpg) wins; else gem→texture map; else gem blank
    tex_path = None
    if gem_name and (TEXTURES / gem_name).exists():
        tex_path = TEXTURES / gem_name
    else:
        tex_name = GEM_TEXTURE_FOR.get(gem_name) or TYPE_TEXTURE_FOR.get(type_name.upper()) if gem_name else None
        if not tex_name and gem_name:
            tex_name = gem_name
        tex_path = (TEXTURES / tex_name) if tex_name else None
        if (not tex_path or not tex_path.exists()) and gem_name:
            tex_path = GEMS / gem_name
    if not tex_path or not tex_path.exists():
        return card
    ca = np.array(card.convert("RGB")).astype(np.float32)
    ga = np.array(Image.open(tex_path).convert("RGB").resize(card.size, Image.Resampling.LANCZOS)).astype(np.float32)
    title_sel = np.zeros(ca.shape[:2], dtype=bool)
    desc_sel = np.zeros(ca.shape[:2], dtype=bool)
    tm = TITLE_MASK_FOR.get(type_name.upper())
    if tm and Path(tm).exists():
        mask = Image.open(tm).convert("L")
        if mask.size != card.size:
            mask = mask.resize(card.size, Image.Resampling.NEAREST)
        title_sel |= np.array(mask) >= 128
    else:
        tx0, ty0, tx1, ty1 = TITLE_BOX
        title_sel[ty0:ty1, tx0:tx1] = True
    dm = DESCRIPTION_MASK_FOR.get(type_name.upper())
    if dm and Path(dm).exists():
        mask = Image.open(dm).convert("L")
        if mask.size != card.size:
            mask = mask.resize(card.size, Image.Resampling.NEAREST)
        desc_sel |= np.array(mask) >= 128

    def apply(sel, s):
        nonlocal ca
        if not sel.any() or s <= 0:
            return
        # Per-pixel texture overlay (not flat mean tint) — crystal grain reads through parchment
        blend = np.clip(ca * (1.0 - s) + ga * s, 0, 255)
        out = ca.copy()
        out[sel] = blend[sel]
        ca = out

    apply(title_sel, strength)
    apply(desc_sel, max(0.18, strength * 0.55) if desc_strength is None else desc_strength)
    return Image.fromarray(ca.astype(np.uint8), "RGB")


DESC_SIDE_GAP = 14  # text starts x0 + 14; the top clearance matches it
_TOP_CLEAR = {}
def desc_top_clear(desc_mask, text_bbox):
    """Lowest top edge of the description mask across the text columns (the gilding curl dips ~10 px)."""
    x0, y0, x1, y1 = [int(v) for v in text_bbox]
    key = (str(desc_mask), x0, y0, x1, y1)
    if key not in _TOP_CLEAR:
        v = y0
        try:
            if desc_mask and Path(desc_mask).exists():
                m = Image.open(desc_mask).convert("L")
                if m.size != (1216, 1632):  # 2026-10-01: Chivalry masks are 1200x1600; text_bbox is in blank space (see white_bbox)
                    m = m.resize((1216, 1632), Image.Resampling.NEAREST)
                a = np.array(m) > 128
                sub = a[y0:y1, x0 + DESC_SIDE_GAP:x1 - DESC_SIDE_GAP]
                has = sub.any(axis=0)
                if has.any():
                    v = y0 + int(sub.argmax(axis=0)[has].max())
        except Exception:
            v = y0
        _TOP_CLEAR[key] = v
    return _TOP_CLEAR[key]


def render_image(spec):
    """Build one card and return the PIL image (no file written). Used by preview and bake."""
    global _CUR
    spec = normalize(spec)
    LAST_INFO.clear(); LAST_INFO.update(overflow=False, body_size=None)
    # Text position (Samuel 9-25): blank + card nudges; (0, 0) everywhere = old pixels.
    off = offsets_for(spec)
    fam = blank_family(spec)
    LAST_INFO.update(offsets=off, family=fam)
    boxes, ink = {}, {}
    _CUR = {k: spec[k] for k in ("art_fit", "art_air", "art_top_bias", "art_zoom", "art_dx", "art_dy") if spec.get(k) is not None}
    blank = Image.open(blank_for(spec))
    ap = art_path_for(spec)
    LAST_INFO["art_missing"] = ap is None
    card = composite_layers(blank, ap, spec["type"], isolated=bool(spec.get("isolated")))
    draw = ImageDraw.Draw(card)
    _dbox = deck_box()
    ink["deck"] = fill_bar_text(card, spec.get("deck", DEFAULT_DECK), FONTS/"palab.ttf", _shift(_dbox, off["deck"]), METAL, 1, scale=spec["deck_font_pct"] / 100.0)
    # Title sits on parchment TITLE_BOX (Type_Mask is the type pocket, not title).
    ink["title"] = fit_text(ImageDraw.Draw(card), spec["title"], FONTS/"palab.ttf", title_fit_box(str(spec.get("type","")).upper(), off["title"]), INK, 34, 14, 0)
    typ = spec["type"].upper()
    boxes["deck"] = _dbox
    try: boxes["title"] = white_bbox(TITLE_MASK_FOR.get(typ)) or TITLE_BOX
    except Exception: boxes["title"] = TITLE_BOX  # info only; never break a render
    type_mask = TYPE_MASK_FOR.get(typ)
    power_mask = power_mask_for(spec)
    type_bbox = white_bbox(type_mask) or TYPE_BOX
    power_bbox = white_bbox(power_mask) or POWER_BOX

    # Type chrome: center in Name_Mask pocket only, then hard-clip.
    type_ov = Image.new("RGBA", card.size, (0, 0, 0, 0))
    tb = _shift(type_bbox, off["type"])  # placement only; the mask below still clips where it is
    bar = type_bar_for(typ)
    LAST_INFO["type_bar"] = bar.name if bar else None
    if bar == PSYCHIC_TYPE_BAR:
        paste_fit(type_ov, bar, tb, pad=10, air=0.78 * spec["type_font_pct"] / 100.0, align="center")  # old bar, old pixels
    elif bar:
        _bar_im = type_bar_image(bar)
        _air = TYPE_BAR_AIR * spec["type_font_pct"] / 100.0
        _dy = type_bar_dy(_bar_im, tb, _air) if UNIFIED_LAYOUT else TYPE_BAR_DY_BY_TYPE.get(typ, TYPE_BAR_DY)
        paste_fit(type_ov, _bar_im, tb, pad=10, air=_air, align="center", dy=_dy)
    else:
        fit_text(ImageDraw.Draw(type_ov), spec["type"], FONTS/"georgiab.ttf", tb, METAL + (255,), 40, 18, 1, scale=spec["type_font_pct"] / 100.0)
    boxes["type"] = type_bbox; ink["type"] = type_ov.getchannel("A").getbbox()
    if type_mask and type_mask.exists():
        type_ov = apply_hard_mask(type_ov, type_mask, thr=128)
    else:
        type_ov = apply_name_power_mask(type_ov, typ)
    card = Image.alpha_composite(card.convert("RGBA"), type_ov).convert("RGB")

    # Power chrome: fist + number on Power_Mask pocket only (size/pos still Samuel's call).
    power_ov = Image.new("RGBA", card.size, (0, 0, 0, 0))
    pb = _shift(power_bbox, off["power"])  # fist + number move as one group; gold test stays on the pocket
    if power_fist_for(typ).exists():
        halo = 3 if pocket_is_gold(card, power_bbox) else 0  # Helben 9-24: outline fist on gold pockets only
        LAST_INFO["fist_halo"] = bool(halo)
        icon = type_icon_for(spec)  # Samuel 2026-10-09 01:05: the type icon replaces the fist
        LAST_INFO["type_icon"] = icon.name if icon else None
        paste_power_chrome(power_ov, int(spec["power"]), pb, ("GERMAN" if is_equipment(spec) else typ), halo=halo, num_scale=spec["power_font_pct"] / 100.0, icon=icon)  # Helben 9-24: one equipment pocket style
    elif int(spec["power"]) != 0:  # Samuel 2026-10-09: power 0 shows no number
        fit_text(ImageDraw.Draw(power_ov), str(spec["power"]), FONTS/"georgiab.ttf", pb, METAL + (255,), 60, 24, 2, scale=spec["power_font_pct"] / 100.0)
    try: boxes["power"] = power_flat_box(power_mask) or power_bbox
    except Exception: boxes["power"] = power_bbox
    ink["power"] = power_ov.getchannel("A").getbbox()
    if power_mask and power_mask.exists():
        power_ov = apply_hard_mask(power_ov, power_mask, thr=128)
    else:
        power_ov = apply_name_power_mask(power_ov, typ)
    card = Image.alpha_composite(card.convert("RGBA"), power_ov).convert("RGB")
    draw = ImageDraw.Draw(card)
    desc_mask = DESCRIPTION_MASK_FOR.get(typ)
    text_bbox = white_bbox(desc_mask) or TEXT_BOX
    x0,y0,x1,y1 = text_bbox
    # Samuel 9-25: no Power/Type/rarity line in the description box (the pockets already show them).
    # spec["show_stats"]=True brings the old line back (used for parity checks).
    stats = (f"Power: {spec['power']}  |  Type: {spec['type'].title()}  |  {spec['rarity'].title()}\n\n"
             if spec.get("show_stats") else "")
    body = (
        stats +
        f"DESCRIPTION: {spec['desc']}\n\n"
        f"Flavor: {flavor_display(spec['flavor'], bool(spec.get('flavor_no_quotes')), bool(spec.get('flavor_quotes')))}"
    )
    # Samuel 9-25: paragraphs from here on are the Flavor paragraph (desc may hold newlines).
    n_para = len(body.split("\n")); flav_para = n_para - len(f"Flavor: {flavor_display(spec['flavor'], bool(spec.get('flavor_no_quotes')), bool(spec.get('flavor_quotes')))}".split("\n"))
    fstart = 0
    blood_cost = spec.get("blood")
    pad = blood_pad_box(text_bbox, body_size=28, cost=blood_cost or 0) if blood_cost else None
    # Samuel 9-26: first line clears the gilding (incl. the curl by the power pocket) by the side gap.
    top_clear = desc_top_clear(desc_mask, text_bbox)
    text_bottom = pad[1] if pad else (y1 - 16)
    def _start_y(fnt):
        return max(y0 + 8, top_clear + DESC_SIDE_GAP - fnt.getbbox("H")[1])
    max_w = (x1 - x0) - 28
    max_h = (y1 - y0) - 24
    if pad:
        # keep all text above the blood pad; last lines also clear the pad width
        max_h = max(40, pad[1] - y0 - 8)
    chosen = None
    body_size = 32
    # Samuel 2026-12-01 (KV-2): keep shrinking below 25 (full-width wrap) before giving up; sizes 25+ unchanged.
    for size in range(40, DESC_MIN_SIZE - 1, -1):
        f = font(FONTS/"pala.ttf", size)
        line_h = max(30, int(size * 1.18)) if size >= 25 else int(size * 1.18)
        gap = max(8, int(size * 0.35))
        lines = []
        for pi, para in enumerate(body.split("\n")):
            if pi == flav_para:
                fstart = len(lines)
            if not para:
                lines.append(("", gap))
                continue
            # wrap by measured pixel width
            words = para.split()
            cur = ""
            for w in words:
                trial = (cur + " " + w).strip()
                if draw.textlength(trial, font=f) <= max_w:
                    cur = trial
                else:
                    if cur:
                        lines.append((cur, line_h))
                    cur = w
            if cur:
                lines.append((cur, line_h))
        total = sum(h for _, h in lines)
        if total <= text_bottom - _start_y(f):
            chosen = (f, lines, line_h)
            body_size = size
            break
    if chosen is None:
        # Still too long at the smallest size: draw it anyway at that size, wrapped to the full width.
        LAST_INFO["overflow"] = True
        body_size = DESC_MIN_SIZE
        chosen = (f, lines, line_h)
    f, lines, _ = chosen
    LAST_INFO["body_size"] = body_size
    text_ov = Image.new("RGBA", card.size, (0, 0, 0, 0))
    tdraw = ImageDraw.Draw(text_ov)
    y = _start_y(f)
    LAST_INFO["desc_top"] = int(y)
    for li, (line, h) in enumerate(lines):
        if line:
            if pad and (y + h) > pad[1]:
                if y >= pad[1]:
                    LAST_INFO["overflow"] = True
                    break
            el = "flavor" if li >= fstart else "desc"
            ox, oy = off[el]
            tdraw.text((x0 + 14 + ox, y + oy), line, font=f, fill=INK + (255,))
            ink[el] = _union(ink.get(el), tdraw.textbbox((x0 + 14 + ox, y + oy), line, font=f))
        y += h
    boxes["desc"] = boxes["flavor"] = text_bbox
    # draw blood onto overlay via temp RGB then alpha
    blood_layer = Image.new("RGBA", card.size, (0, 0, 0, 0))
    blood_rgb = Image.new("RGB", card.size, (255, 255, 255))
    draw_blood_cost(blood_rgb, spec.get("blood"), bbox=_shift(text_bbox, off["blood"]), body_size=body_size)
    br = np.array(blood_rgb)
    # red drops on white -> keep non-white
    mask_px = (br[:, :, 0] < 250) | (br[:, :, 1] < 250) | (br[:, :, 2] < 250)
    if pad:
        boxes["blood"] = pad
        rows_, cols_ = np.where(mask_px.any(axis=1))[0], np.where(mask_px.any(axis=0))[0]
        if len(rows_):
            ink["blood"] = (int(cols_[0]), int(rows_[0]), int(cols_[-1]) + 1, int(rows_[-1]) + 1)
    ba = np.zeros((card.size[1], card.size[0], 4), dtype=np.uint8)
    ba[mask_px, :3] = br[mask_px]
    ba[mask_px, 3] = 255
    blood_layer = Image.fromarray(ba, "RGBA")
    text_ov = Image.alpha_composite(text_ov, blood_layer)
    if desc_mask and Path(desc_mask).exists():
        text_ov = apply_hard_mask(text_ov, Path(desc_mask), thr=128)
    card = Image.alpha_composite(card.convert("RGBA"), text_ov).convert("RGB")
    # Samuel 9-25: centring areas, drawn ink, and what a nudge pushed out of its clip area.
    clip_area = {"deck": _dbox, "title": TITLE_BOX, "type": type_bbox, "power": power_bbox,
                 "desc": text_bbox, "flavor": text_bbox, "blood": text_bbox}
    clipped = []
    for e in TEXT_ELEMS:
        k, (dx, dy) = ink.get(e), off[e]
        if (dx or dy) and not k and (e != "blood" or pad):
            clipped.append(e)  # nudged clean off the card
        elif k and (dx or dy):
            if any(a > b for a, b in zip(_overshoot(k, clip_area[e]), _overshoot(_shift(k, (-dx, -dy)), clip_area[e]))):
                clipped.append(e)
    LAST_INFO.update(boxes={e: tuple(int(v) for v in b) for e, b in boxes.items() if b},
                     ink={e: tuple(int(v) for v in b) for e, b in ink.items() if b}, clipped=clipped)
    # Explicit desc_wash wins (0 = off). If omitted: gemstone→0.36, blood→0.36 with blood.jpg.
    if spec.get("test_wash"):
        # Studio test wash on any card: explicit texture + separate title/description strengths.
        t = float(spec.get("test_wash_title", 36) if spec.get("test_wash_title") not in ("", None) else 36) / 100.0
        d = float(spec.get("test_wash_desc", 20) if spec.get("test_wash_desc") not in ("", None) else 20) / 100.0
        tex = spec["test_wash"]
        if (TEXTURES / tex).exists():
            card = description_gem_wash(card, typ, tex, strength=max(0.0, t), desc_strength=max(0.0, d))
        LAST_INFO["test_wash"] = tex
        return card
    if "desc_wash" in spec:
        strength = float(spec.get("desc_wash") or 0)
    elif str(spec.get("rarity", "")).lower() in ("gemstone", "gem") and (spec.get("gem") or spec.get("wash_tex")):
        strength = 0.36
    elif str(spec.get("rarity", "")).lower() == "blood":
        strength = 0.36
    else:
        strength = 0.0
    if strength > 0:
        wash_src = spec.get("wash_tex") or spec.get("gem")
        if not wash_src and str(spec.get("rarity", "")).lower() == "blood":
            wash_src = "blood.jpg"
        card = description_gem_wash(card, typ, wash_src, strength=strength)
    return card


_ILLEGAL_FN = re.compile(r'[?:*"<>|/\\\x00-\x1f]')


def safe_filename(name: str) -> str:
    """File-name-only cleanup (2026-10-04): drop Windows-illegal characters
    ? : * " < > | / \\ (and control chars), collapse the double underscore or
    space a removal leaves behind, and strip trailing dots and spaces.
    Names without illegal characters come back unchanged (except a trailing
    dot or space at the very end of the whole name). Never used for the
    title drawn on the card."""
    s = _ILLEGAL_FN.sub("\x00", str(name))
    s = re.sub(r"([_ ]*)\x00+([_ ]*)", lambda m: (m.group(1) + m.group(2))[:1], s)
    s = s.rstrip(". ")
    return s or "card"


def out_name(spec) -> str:
    """<id>_<title slug>.jpg; every output file name built from a title goes through safe_filename."""
    stem = f"{spec['id']}_{spec['title'].lower().replace(' ', '_').replace('-','_')[:40]}"
    return safe_filename(stem + ".jpg")


def render(spec, out_dir=None):
    """Bake one card to <out_dir>/<id>_<title>.jpg (quality 92, same as the old line)."""
    out = Path(out_dir) if out_dir else OUT
    out.mkdir(parents=True, exist_ok=True)
    card = render_image(spec)
    dest = out / out_name(spec)
    card.save(dest, quality=92)
    return dest

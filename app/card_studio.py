# -*- coding: utf-8 -*-
"""Claws Card Studio: desktop card editor for In the Claws of the Eagle.

Double-click "Start Card Studio.bat". Everything is saved to cards.json next to
this app. Bakes go to the output folder you pick (remembered in
studio_settings.json), in <character>/... subfolders. No internet, no AI.
"""
import json, os, sys, shutil, threading, time, traceback, queue, hashlib
from pathlib import Path
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, filedialog, messagebox

if getattr(sys, "frozen", False):
    # Packaged build: "<studio>/Card Studio/Card Studio.exe"
    _exe_dir = Path(sys.executable).resolve().parent
    STUDIO = _exe_dir.parent if (_exe_dir.parent / "cards.json").exists() else _exe_dir
else:
    STUDIO = Path(__file__).resolve().parents[1]
if (STUDIO / "assets" / "blanks").exists():
    os.environ.setdefault("CLAWS_ROOT", str(STUDIO / "assets"))
sys.path.insert(0, str(STUDIO / "engine"))
LOG = STUDIO / "studio_log.txt"


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S  ") + msg + "\n")
    except Exception:
        pass


try:
    from PIL import Image, ImageTk
    import claws_engine as E
except Exception:
    log(traceback.format_exc())
    _r = tk.Tk(); _r.withdraw()
    messagebox.showerror("Card Studio", "Could not load the card engine.\n\n" + traceback.format_exc()[-900:])
    sys.exit(1)

CARDS_JSON = STUDIO / "cards.json"
RETIRED_JSON = STUDIO / "cards_RETIRED.json"  # Delete moves cards here (2026-11-28)
SETTINGS_JSON = STUDIO / "studio_settings.json"
RENDER_LOCK = threading.Lock()
APP_TITLE = "Claws Card Studio"
IS_WIN = os.name == "nt"
# Window fonts (CardStudio_Linux): Windows keeps Segoe UI / Palatino Linotype exactly as before; elsewhere the
# first installed family in each list is used (picked in Studio._style, once Tk is running).
UI_FONT, UI_SEMI, TEXT_FONT = "Segoe UI", ("Segoe UI Semibold",), "Palatino Linotype"
_UI_FAMILIES = ("Segoe UI", "Noto Sans", "Ubuntu", "Cantarell", "DejaVu Sans", "Liberation Sans")
_TEXT_FAMILIES = ("Palatino Linotype", "P052", "TeX Gyre Pagella", "URW Palladio L", "Gelasio", "DejaVu Serif")


def pick_window_fonts(root):
    global UI_FONT, UI_SEMI, TEXT_FONT
    if IS_WIN:
        return
    have = set(tkfont.families(root))
    UI_FONT = next((f for f in _UI_FAMILIES if f in have), "TkDefaultFont")
    UI_SEMI = (UI_FONT,)  # used as UI_SEMI + (size, "bold") below
    TEXT_FONT = next((f for f in _TEXT_FAMILIES if f in have), "TkTextFont")


def semi(size):
    """The semibold heading font: Segoe UI Semibold on Windows, the bold UI font elsewhere."""
    return UI_SEMI + (size,) if IS_WIN else (UI_FONT, size, "bold")


def open_path(p):
    """Open a file or folder in the system viewer (Explorer, Finder, or xdg-open on Linux)."""
    if IS_WIN:
        os.startfile(str(p))
    else:
        import subprocess
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(p)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

CHAR_GROUPS = [("lilly", "Lilly"), ("bella", "Bella / Isabella"), ("ida", "Ida"), ("andreas", "Andreas"),
               ("damian", "Damian"), ("grigori", "Grigori"), ("chad", "Chadovsky")]
GEM_FOR_GROUP = {"lilly": "ruby_lilly.jpg", "bella": "amethyst_isabella.jpg", "ida": "tanzanite_ida.jpg",
                 "andreas": "diamond_andreas.jpg", "damian": "peridot_damian.jpg", "grigori": "topaz_grigori.jpg",
                 "chad": "emerald_chadovsky.jpg"}
DECK_FOR_GROUP = {"lilly": "THE LILI CARE DECK",  # Samuel 2026-11-28: LILI, matching the live cards
                  "bella": "BELLA'S HYPNO DECK", "ida": "IDA'S DIPLO DECK",
                  "andreas": "ANDREAS DECK POLE", "damian": "DAMIAN BLOOD DECK", "grigori": "GRIGORI'S SATIN DECK",
                  "chad": "CHADS WIFE DECK", "equipment": "GERMAN EQUIPMENT"}
TYPES = ["MAGIC", "PSYCHIC", "PHYSICAL", "SHADOW", "RELIGION", "CHIVALRY", "GERMAN", "SOVIET"]
# Card details the form edits since Phase 2 (2026-11-28). Values are the ones already in cards.json; no new kinds or owners.
# Card types (Samuel 2026-11-28): five types, stored in card_kind. Equipment and Power have a subtype.
# Older kind names (location, unit, character, one-shot equipment, magical equipment) still read correctly.
CARD_TYPE_NAMES = ["Spell", "Trap", "Equipment", "Power", "Land"]
SUBTYPES = {"equipment": ["", "one-shot", "magical"], "power": ["unit", "character"]}
OLD_KIND_SUBTYPE = {"one-shot equipment": "one-shot", "magical equipment": "magical", "unit": "unit", "character": "character"}
OWNERS = ["Lilly", "Isabella", "Ida", "Andreas", "Damian", "Grigori", "Chad", "none"]
OWNER_FOR_GROUP = {"lilly": "Lilly", "bella": "Isabella", "ida": "Ida", "andreas": "Andreas", "damian": "Damian",
                   "grigori": "Grigori", "chad": "Chad", "equipment": "none"}
META_KEYS = ("support", "owner", "rule_source", "tags")
STATUS_FILTERS = ["All cards", "Complete", "Needs spec", "Stub text", "Art missing", "Stale bake", "On hold"]
IMG_TYPES = [("Images", "*.png *.jpg *.jpeg *.webp"), ("All files", "*.*")]


# ------------------------------------------------------------------ helpers
LOOK_KEYS = ("test_wash", "test_wash_title", "test_wash_desc", "deck_font_pct", "type_font_pct", "power_font_pct")
# Text position (Samuel 9-25): engine element key -> name in the dropdown / warnings.
TP_NAMES = [("deck", "Deck banner"), ("title", "Title"), ("type", "Type"), ("power", "Power (fist + number)"),
            ("desc", "Description"), ("flavor", "Flavor"), ("blood", "Blood drops")]
TP_KEY = {n: k for k, n in TP_NAMES}
TP_NAME = dict(TP_NAMES)


def is_equip(row):
    """Equipment for the rarity rules. Bug B6 (2026-11-28): asks the engine, so the app and the bake never disagree
    (the app used to also count any GERMAN or SOVIET type as equipment)."""
    return E.is_equipment(row)


def type_text(row):
    """The Card type box: Spell / Trap / Equipment / Power / Land, or "" (old kind names map onto these)."""
    t = E.card_type(row)
    return t.capitalize() if t in E.CARD_TYPES else ""


def subtype_text(row):
    """The Subtype box: the stored subtype, or the one an old kind name implies (unit, one-shot ...)."""
    if row.get("subtype"):
        return str(row["subtype"])
    return OLD_KIND_SUBTYPE.get(str(row.get("card_kind") or "").strip().lower(), "")


def to_int(v, default=None):
    try:
        if v is None or str(v).strip() == "":
            return default
        return int(float(v))
    except (TypeError, ValueError):
        return default


def to_float(v, default=None):
    try:
        if v is None or str(v).strip() == "":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def resolve_any(p):
    """Bake paths may live under the studio (exports/...) or the asset root (out/test/...)."""
    if not p:
        return None
    p = Path(p)
    if p.is_absolute():
        return p if p.exists() else None
    for base in (STUDIO, E.ROOT):
        q = base / p
        if q.exists():
            return q
    return None


def rel_to_root(path: Path) -> str:
    path = Path(path).resolve()
    try:
        return path.relative_to(Path(E.ROOT).resolve()).as_posix()
    except ValueError:
        pass
    # outside the asset root: copy in so the card list keeps relative paths only
    dest_dir = Path(E.ROOT) / "art" / "_imported"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / path.name
    n = 1
    # bug B4: reuse an imported file only if it's the same picture (same bytes), not just the same size
    while dest.exists() and sha(dest.read_bytes()) != sha(path.read_bytes()):
        dest = dest_dir / f"{path.stem}_{n}{path.suffix}"; n += 1
    if not dest.exists():
        shutil.copy2(path, dest)
    return dest.relative_to(E.ROOT).as_posix()


def load_settings():
    try:
        d = json.loads(SETTINGS_JSON.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_settings(d):
    try:
        SETTINGS_JSON.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    except Exception:
        log("settings " + traceback.format_exc())


def canon(row):
    """One card as a stable string, to tell whether it changed."""
    return json.dumps(row, sort_keys=True, ensure_ascii=False, default=str)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def art_missing(row):
    """True when the row has no art or its art file isn't on this computer."""
    a = row.get("art")
    if not a:
        return True
    try:
        return not E.resolve(a).is_file()
    except Exception:
        return True


def meta_text(row, k):
    """How one card detail shows in the form."""
    v = row.get(k)
    if k == "support":
        return "" if v is None else ("yes" if v else "no")
    if k == "tags":
        return ", ".join(str(t) for t in v) if isinstance(v, list) else ("" if v is None else str(v))
    return "" if v is None else str(v)


def meta_value(k, text):
    """Form text back to the stored value. None means: leave the key off the card."""
    t = (text or "").strip()
    if not t:
        return None
    if k == "support":
        return {"yes": True, "no": False}.get(t.lower())
    if k == "tags":
        tags = [x.strip() for x in t.split(",") if x.strip()]
        return tags or None
    return t


def art_change(row):
    """Has this card's art changed since its last bake? Returns None, or a short reason.
    Studio bakes record which art they used ("bake_art"). For older bakes, made before that record
    existed or by another tool, the fallback is: the art file is newer than the bake JPG."""
    bake = resolve_any(row.get("current_bake"))
    if bake is None or not Path(bake).is_file():
        return None  # never baked here: nothing to compare with
    art = row.get("art") or ""
    rec = row.get("bake_art")
    if isinstance(rec, dict) and rec.get("bake") == row.get("current_bake"):
        old = rec.get("art") or ""
        if old != art:
            return f"art changed: was {old or '(no art)'}"
        return None
    try:
        a = E.resolve(art) if art else None
        if a is not None and a.is_file() and a.stat().st_mtime > Path(bake).stat().st_mtime + 1:
            return "the art file is newer than the last bake"
    except Exception:
        pass
    return None


def bake_has_art(row):
    """True when the card has a bake on disk that shows art (so an empty-art bake must not replace it).
    A bake the studio made with no art is recorded as bake_art.art == ""."""
    bake = resolve_any(row.get("current_bake"))
    if bake is None or not Path(bake).is_file():
        return False
    rec = row.get("bake_art")
    if isinstance(rec, dict) and rec.get("bake") == row.get("current_bake"):
        return bool(rec.get("art"))
    return True  # unknown older bake: assume it shows art


def placeholder(lines, size=(1216, 1632)):
    """Plain dark card-sized image with centered text, for rows we can't show."""
    from PIL import ImageDraw, ImageFont
    im = Image.new("RGB", size, (34, 26, 23))
    d = ImageDraw.Draw(im)
    d.rectangle((40, 40, size[0] - 40, size[1] - 40), outline=(120, 96, 60), width=6)
    try: f = ImageFont.truetype(str(E.FONTS / "georgiab.ttf"), 64); f2 = ImageFont.truetype(str(E.FONTS / "pala.ttf"), 40)
    except Exception: f = f2 = ImageFont.load_default()
    y = size[1] // 2 - 40 * len(lines)
    for i, t in enumerate(lines):
        ff = f if i == 0 else f2
        w = d.textlength(t, font=ff)
        d.text(((size[0] - w) / 2, y), t, font=ff, fill=(214, 176, 74) if i == 0 else (234, 223, 200))
        y += 100 if i == 0 else 60
    return im


def stamp_art_missing(img):
    """Preview only: label the empty art well."""
    from PIL import ImageDraw, ImageFont
    im = img.copy(); d = ImageDraw.Draw(im)
    try: f = ImageFont.truetype(str(E.FONTS / "georgiab.ttf"), 70); f2 = ImageFont.truetype(str(E.FONTS / "pala.ttf"), 38)
    except Exception: f = f2 = ImageFont.load_default()
    for t, ff, y in (("ART MISSING", f, 600), ("Pick art with Browse...", f2, 700)):
        w = d.textlength(t, font=ff)
        d.text(((im.width - w) / 2, y), t, font=ff, fill=(214, 176, 74), stroke_width=2, stroke_fill=(20, 14, 10))
    return im


def missing_fields(row):
    miss = []
    if not str(row.get("title", "")).strip(): miss.append("title")
    if not str(row.get("type", "")).strip(): miss.append("type")
    if to_int(row.get("power")) is None: miss.append("power")
    if not str(row.get("rarity", "")).strip(): miss.append("rarity")
    if not miss:
        try:
            if not Path(E.blank_for(E.normalize(row))).exists():
                miss.append("blank for this type/rarity")
        except Exception:
            miss.append("blank for this type/rarity")
    return miss


def warnings_for(row, rows, overflow=None):
    w = []
    eq = is_equip(row)
    rar = str(row.get("rarity", "")).lower()
    gemmy = bool(row.get("gem")) or rar == "gemstone"
    if gemmy and eq:
        w.append("Gem on equipment. Equipment tops out at Blood rarity.")
    if gemmy and not eq:
        others = [r for r in rows if r is not row and r.get("id") != row.get("id") and r.get("group") == row.get("group")
                  and not is_equip(r) and (r.get("gem") or str(r.get("rarity", "")).lower() == "gemstone")]
        if others:
            w.append("Second Gem for this character: " + ", ".join(o.get("title") or o["id"] for o in others) + " is also a Gem.")
        want = GEM_FOR_GROUP.get(row.get("group"))
        if row.get("gem") and want and row["gem"] != want:
            w.append(f"Wrong gem for this character: {row['gem']} (this character's gem is {want}).")
    if rar == "gemstone" and not row.get("gem"):
        w.append("Gemstone rarity needs a gem blank.")
    b = to_int(row.get("blood"))
    if b is not None and b > 6:
        w.append(f"Blood {b} is over the cap of 6.")
    if overflow:
        w.append("Text overflow. The description and flavor don't fit the text box, so shorten them.")
    p = to_int(row.get("power"))
    if b is not None and rar:
        band = E.rarity_for_blood(b)
        if eq and band == "gemstone":
            band = "blood"
        if band != rar:
            w.append(f"Rarity {rar} doesn't match blood cost {b} ({band}). Power is the damage, and it does not set the rarity.")
    if p is not None and not 0 <= p <= 15:
        w.append("Power must be 0 to 15.")
    return w


def badge(row):
    s = row.get("status", "ok")
    parts = [{"ok": "OK", "needs_spec": "NEEDS SPEC", "stub_text": "STUB TEXT"}.get(s, s.upper())]
    if art_missing(row): parts.append("ART MISSING")
    if row.get("hold"): parts.append("HOLD")
    elif row.get("stale"): parts.append("STALE")
    return " · ".join(parts)


# ------------------------------------------------------------------ app
class Studio:
    def __init__(self, root, selftest=False):
        self.root = root
        self.selftest = selftest
        self.cur = None            # the row being edited (dict in self.rows)
        self._form_base = None     # set when the open form was started from an older copy of its card
        self._outside_note = False
        raw = CARDS_JSON.read_bytes()
        self._adopt(raw, json.loads(raw.decode("utf-8")))
        self.dirty = False
        self.loading = False
        self.preview_job = None
        self.req_q = queue.Queue()
        self.res_q = queue.Queue()
        self.photo = None
        self.preview_scale = 0.45
        self.last_overflow = None
        self.busy = False
        self.text_offsets = {}      # card-level text nudges {elem: [dx, dy]} (Samuel 9-25)
        self._last_info = {}; self._img_left = 0
        self.show_bake = tk.BooleanVar(value=False)
        self.settings = load_settings()
        if not selftest: self._backup_json()  # the self-test works on temporary copies (bug B1)
        root.title(APP_TITLE)
        root.geometry("1500x920")
        root.minsize(1100, 700)
        try: root.state("zoomed")
        except tk.TclError:
            try: root.attributes("-zoomed", True)  # Linux (X11) spelling of "fill the screen"
            except tk.TclError: pass
        self._style()
        self._build()
        self.refresh_list()
        threading.Thread(target=self._preview_worker, daemon=True).start()
        root.after(80, self._poll_results)
        root.after(3000, self._watch_disk)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.bind_all("<Control-s>", lambda e: self.save_card())
        root.bind_all("<Control-b>", lambda e: self.bake_one())
        kids = self.tree.get_children()
        if kids:
            self.tree.selection_set(kids[0]); self.tree.focus(kids[0])

    # ---------------- setup
    def _backup_json(self):
        d = STUDIO / "_backup" / "cards_json"
        d.mkdir(parents=True, exist_ok=True)
        shutil.copy2(CARDS_JSON, d / f"cards_{time.strftime('%Y%m%d_%H%M%S')}.json")
        olds = sorted(d.glob("cards_*.json"))
        for o in olds[:-30]:
            o.unlink()

    def _style(self):
        pick_window_fonts(self.root)
        st = ttk.Style()
        try: st.theme_use("clam")
        except tk.TclError: pass
        bg = "#221a17"; fg = "#eadfc8"
        self.root.configure(bg=bg)
        st.configure(".", background=bg, foreground=fg, fieldbackground="#f3ead6", font=(UI_FONT, 10))
        st.configure("TLabel", background=bg, foreground=fg)
        st.configure("Head.TLabel", font=semi(11), foreground="#d6b04a")
        st.configure("Warn.TLabel", foreground="#ff9a7a")
        st.configure("Dim.TLabel", foreground="#a99a86")
        st.configure("TFrame", background=bg)
        st.configure("TLabelframe", background=bg, foreground="#d6b04a")
        st.configure("TLabelframe.Label", background=bg, foreground="#d6b04a", font=semi(10))
        st.configure("TCheckbutton", background=bg, foreground=fg)
        st.configure("TRadiobutton", background=bg, foreground=fg)
        st.map("TRadiobutton", background=[("active", bg)], foreground=[("disabled", "#6f6254")],
               indicatorbackground=[("selected", "#d6b04a"), ("!selected", "#f3ead6")])
        st.map("TCheckbutton", background=[("active", bg)],
               indicatorbackground=[("selected", "#d6b04a"), ("!selected", "#f3ead6")],
               indicatorforeground=[("selected", "#2a1c12")])
        st.configure("TButton", padding=(8, 4))
        st.configure("Accent.TButton", font=semi(10))
        st.configure("Treeview", background="#f3ead6", fieldbackground="#f3ead6", foreground="#2a1c12", rowheight=int(tkfont.Font(root=self.root, family=UI_FONT, size=10).metrics("linespace") * 1.45))
        st.configure("Treeview.Heading", font=semi(9))
        st.configure("TCombobox", fieldbackground="#f3ead6", foreground="#2a1c12")
        st.configure("TEntry", foreground="#2a1c12")
        st.configure("TSpinbox", foreground="#2a1c12", fieldbackground="#f3ead6")

    def _build(self):
        main = ttk.Frame(self.root, padding=6)
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=2, minsize=320)
        main.columnconfigure(1, weight=3, minsize=440)
        main.columnconfigure(2, weight=3, minsize=380)
        main.rowconfigure(0, weight=1)
        self._build_list(main)
        self._build_form(main)
        self._build_preview(main)
        od = self.settings.get("output_dir")
        self.status = tk.StringVar(value=f"{len(self.rows)} cards loaded from cards.json  |  output folder: {od or 'not chosen yet (asked on first bake)'}")
        bar = ttk.Frame(self.root, padding=(8, 2))
        bar.pack(fill="x", side="bottom")
        self.prog = ttk.Progressbar(bar, length=220, mode="determinate")
        self.prog.pack(side="right")
        ttk.Label(bar, textvariable=self.status, style="Dim.TLabel", width=1).pack(side="left", fill="x", expand=True)

    def _build_list(self, main):
        f = ttk.Frame(main); f.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        f.rowconfigure(4, weight=1); f.columnconfigure(0, weight=1)
        ttk.Label(f, text="Cards", style="Head.TLabel").grid(row=0, column=0, sticky="w")
        self.deck_filter = tk.StringVar(value="All decks")
        self.deck_cb = ttk.Combobox(f, textvariable=self.deck_filter, state="readonly", values=self._deck_choices())
        self.deck_cb.grid(row=1, column=0, sticky="ew", pady=2)
        self.deck_cb.bind("<<ComboboxSelected>>", lambda e: self.refresh_list())
        self.status_filter = tk.StringVar(value="All cards")
        sc = ttk.Combobox(f, textvariable=self.status_filter, state="readonly", values=STATUS_FILTERS)
        sc.grid(row=2, column=0, sticky="ew", pady=2)
        sc.bind("<<ComboboxSelected>>", lambda e: self.refresh_list())
        self.search = tk.StringVar()
        se = ttk.Entry(f, textvariable=self.search); se.grid(row=3, column=0, sticky="ew", pady=2)
        se.insert(0, ""); self.search.trace_add("write", lambda *a: self.refresh_list())
        cols = ("status", "title", "pwr")
        self.tree = ttk.Treeview(f, columns=cols, show="headings", selectmode="browse")
        for c, t, w in (("status", "Status", 200), ("title", "Title", 190), ("pwr", "Pwr", 40)):
            self.tree.heading(c, text=t); self.tree.column(c, width=w, anchor="w" if c != "pwr" else "center", stretch=(c == "title"))
        self.tree.tag_configure("needs_spec", background="#f2c2b8")
        self.tree.tag_configure("stub_text", background="#f4e0a8")
        self.tree.tag_configure("stale", foreground="#1f4f9a")
        self.tree.tag_configure("hold", background="#dcc8ee")
        self.tree.tag_configure("artmissing", foreground="#a3261a")
        self.tree.grid(row=4, column=0, sticky="nsew")
        sb = ttk.Scrollbar(f, orient="vertical", command=self.tree.yview); sb.grid(row=4, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.count_lbl = ttk.Label(f, text="", style="Dim.TLabel"); self.count_lbl.grid(row=5, column=0, sticky="w")
        bf = ttk.Frame(f); bf.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        ttk.Button(bf, text="New card", command=self.new_card).pack(side="left")
        ttk.Button(bf, text="Duplicate", command=self.duplicate).pack(side="left", padx=4)
        ttk.Button(bf, text="Delete", command=self.delete_card).pack(side="left")
        bf2 = ttk.Frame(f); bf2.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        ttk.Button(bf2, text="Bake deck", command=self.bake_deck, style="Accent.TButton").pack(side="left")
        ttk.Button(bf2, text="Contact sheet", command=self.contact_sheet).pack(side="left", padx=4)
        ttk.Button(bf2, text="Open exports", command=self.open_exports).pack(side="left")
        bf2b = ttk.Frame(f); bf2b.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        ttk.Button(bf2b, text="Bake stale only", command=lambda: self.bake_deck(stale_only=True)).pack(side="left")
        ttk.Button(bf2b, text="Bake list to review", command=self.review_list).pack(side="left", padx=4)
        bf3 = ttk.Frame(f); bf3.grid(row=9, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        ttk.Button(bf3, text="Output folder...", command=self.choose_output_dir).pack(side="left")
        self.out_lbl = ttk.Label(bf3, text="", style="Dim.TLabel"); self.out_lbl.pack(side="left", padx=6)
        self._show_out()

    def _deck_choices(self):
        out = ["All decks"] + [n for _, n in CHAR_GROUPS] + ["Land", "Equipment (all)"]
        decks = sorted({r.get("deck") for r in self.rows if r.get("group") == "equipment" and r.get("deck")})
        out += ["Equipment: " + d for d in decks] + ["Equipment: Chronicle", "Equipment: Meme"]
        return out

    def _build_form(self, main):
        outer = ttk.Frame(main); outer.grid(row=0, column=1, sticky="nsew", padx=6)
        outer.columnconfigure(0, weight=1); outer.rowconfigure(1, weight=1)
        top = ttk.Frame(outer); top.grid(row=0, column=0, sticky="ew")
        self.head_lbl = ttk.Label(top, text="", style="Head.TLabel"); self.head_lbl.pack(side="left")
        self.dirty_lbl = ttk.Label(top, text="", style="Warn.TLabel"); self.dirty_lbl.pack(side="right")
        canvas = tk.Canvas(outer, bg="#221a17", highlightthickness=0)
        canvas.grid(row=1, column=0, sticky="nsew")
        vs = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview); vs.grid(row=1, column=1, sticky="ns")
        canvas.configure(yscrollcommand=vs.set)
        form = ttk.Frame(canvas, padding=(2, 4))
        win = canvas.create_window((0, 0), window=form, anchor="nw")
        form.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win, width=e.width))
        form.columnconfigure(1, weight=1); form.columnconfigure(3, weight=1)
        self.v = {}
        def var(name, kind=tk.StringVar, **kw):
            v = kind(**kw); self.v[name] = v
            v.trace_add("write", lambda *a, n=name: self.on_field(n))
            return v
        r = 0
        def lab(text, row, col=0):
            ttk.Label(form, text=text).grid(row=row, column=col, sticky="w", padx=(0, 6), pady=3)
        # identity
        card = ttk.LabelFrame(form, text="Card", padding=6); card.grid(row=r, column=0, columnspan=4, sticky="ew", pady=(0, 6)); r += 1
        card.columnconfigure(1, weight=1); card.columnconfigure(3, weight=1)
        def clab(text, row, col=0): ttk.Label(card, text=text).grid(row=row, column=col, sticky="w", padx=(0, 6), pady=3)
        clab("Title", 0); ttk.Entry(card, textvariable=var("title")).grid(row=0, column=1, columnspan=3, sticky="ew")
        clab("Deck banner", 1); self.deck_entry = ttk.Combobox(card, textvariable=var("deck"), values=sorted(set(DECK_FOR_GROUP.values()) | {"SOVIET EQUIPMENT"} | {r_.get("deck", "") for r_ in self.rows if r_.get("deck")}))
        self.deck_entry.grid(row=1, column=1, columnspan=3, sticky="ew")
        clab("Type", 2); self.type_cb = ttk.Combobox(card, textvariable=var("type"), values=TYPES, state="readonly", width=12); self.type_cb.grid(row=2, column=1, sticky="w")
        clab("Nation (equipment)", 2, 2); ttk.Combobox(card, textvariable=var("equipment"), values=["", "german", "soviet"], state="readonly", width=10).grid(row=2, column=3, sticky="w")
        clab("Power (0-15)", 3); ttk.Spinbox(card, from_=0, to=15, textvariable=var("power"), width=6).grid(row=3, column=1, sticky="w")
        clab("Blood (0-6)", 3, 2); ttk.Spinbox(card, from_=0, to=6, textvariable=var("blood"), width=6).grid(row=3, column=3, sticky="w")
        clab("Rarity", 4)
        rf = ttk.Frame(card); rf.grid(row=4, column=1, columnspan=3, sticky="w")
        self.rarity_cb = ttk.Combobox(rf, textvariable=var("rarity"), values=E.RARITIES, state="disabled", width=11); self.rarity_cb.pack(side="left")
        self.rar_override = var("rarity_override", tk.BooleanVar, value=False)
        ttk.Checkbutton(rf, text="set by hand", variable=self.rar_override, command=self._rar_mode).pack(side="left", padx=8)
        clab("Gem blank", 5); ttk.Combobox(card, textvariable=var("gem"), values=[""] + sorted(p.name for p in E.GEMS.glob("*.jpg")), state="readonly", width=24).grid(row=5, column=1, sticky="w")
        cf = ttk.Frame(card); cf.grid(row=5, column=2, columnspan=2, sticky="w")
        # Samuel 2026-11-28: Card type replaces the old Attacker tick box (the engine never read attacker;
        # Mecan's rules superseded it). The stored attacker value is kept on the card, just not shown.
        ttk.Label(cf, text="Card type").pack(side="left")
        ttk.Combobox(cf, textvariable=var("card_type"), values=[""] + CARD_TYPE_NAMES, state="readonly", width=11).pack(side="left", padx=(6, 0))
        ttk.Checkbutton(cf, text="Cut-out art (dark wash)", variable=var("isolated", tk.BooleanVar)).pack(side="left", padx=8)
        # bug 8 (Samuel 2026-11-28): Nation stays german/soviet. The engine uses it to pick the frame, and only those two frames exist.
        ttk.Label(card, text="Nation picks the German or Soviet equipment frame. Leave it blank for occult and religion equipment; "
                             "their deck banner files them (list them with 'Equipment: OCCULT EQUIPMENT' and so on).",
                  style="Dim.TLabel", wraplength=440, justify="left").grid(row=6, column=0, columnspan=4, sticky="w", pady=(4, 0))
        # text
        tf = ttk.LabelFrame(form, text="Text", padding=6); tf.grid(row=r, column=0, columnspan=4, sticky="ew", pady=(0, 6)); r += 1
        tf.columnconfigure(0, weight=1)
        ttk.Label(tf, text="Description").grid(row=0, column=0, sticky="w")
        self.text_w = tk.Text(tf, height=5, wrap="word", font=(TEXT_FONT, 11), bg="#f3ead6", fg="#2a1c12", insertbackground="#2a1c12")
        self.text_w.grid(row=1, column=0, sticky="ew")
        ttk.Label(tf, text="Flavor (no quote marks needed)").grid(row=2, column=0, sticky="w", pady=(4, 0))
        self.flavor_w = tk.Text(tf, height=2, wrap="word", font=(TEXT_FONT, 11, "italic"), bg="#f3ead6", fg="#2a1c12", insertbackground="#2a1c12")
        self.flavor_w.grid(row=3, column=0, sticky="ew")
        for w in (self.text_w, self.flavor_w):
            w.bind("<<Modified>>", self._text_modified)
        # art
        af = ttk.LabelFrame(form, text="Art", padding=6); af.grid(row=r, column=0, columnspan=4, sticky="ew", pady=(0, 6)); r += 1
        af.columnconfigure(1, weight=1)
        ttk.Label(af, text="File").grid(row=0, column=0, sticky="w")
        ttk.Entry(af, textvariable=var("art")).grid(row=0, column=1, sticky="ew", padx=4)
        ttk.Button(af, text="Browse...", command=self.pick_art).grid(row=0, column=2)
        ttk.Label(af, text="Zoom").grid(row=1, column=0, sticky="w", pady=(6, 0))
        zf = ttk.Frame(af); zf.grid(row=1, column=1, columnspan=2, sticky="ew", pady=(6, 0)); zf.columnconfigure(0, weight=1)
        self.zoom_v = var("art_zoom", tk.DoubleVar, value=1.0)
        tk.Scale(zf, from_=0.5, to=3.0, resolution=0.01, orient="horizontal", variable=self.zoom_v, showvalue=True,
                 bg="#221a17", fg="#eadfc8", highlightthickness=0, troughcolor="#4a3a30").grid(row=0, column=0, sticky="ew")
        ttk.Button(zf, text="Reset art", command=self.reset_art).grid(row=0, column=1, padx=4)
        ttk.Label(af, text="Nudge").grid(row=2, column=0, sticky="w", pady=(6, 0))
        nf = ttk.Frame(af); nf.grid(row=2, column=1, columnspan=2, sticky="w", pady=(6, 0))
        self.step = tk.IntVar(value=10)
        ttk.Button(nf, text="◀", width=3, command=lambda: self.nudge(-1, 0)).pack(side="left")
        ttk.Button(nf, text="▲", width=3, command=lambda: self.nudge(0, -1)).pack(side="left")
        ttk.Button(nf, text="▼", width=3, command=lambda: self.nudge(0, 1)).pack(side="left")
        ttk.Button(nf, text="▶", width=3, command=lambda: self.nudge(1, 0)).pack(side="left")
        ttk.Label(nf, text="  step").pack(side="left")
        ttk.Combobox(nf, textvariable=self.step, values=[1, 5, 10, 25, 50], width=4, state="readonly").pack(side="left", padx=4)
        ttk.Label(nf, text="  x").pack(side="left"); ttk.Spinbox(nf, from_=-2000, to=2000, textvariable=var("art_dx"), width=6).pack(side="left")
        ttk.Label(nf, text=" y").pack(side="left"); ttk.Spinbox(nf, from_=-2000, to=2000, textvariable=var("art_dy"), width=6).pack(side="left")
        ttk.Label(af, text="Tip: drag the preview to move the art, and use the mouse wheel on it to zoom. The art is pinned to the top of the window (faces first), so it can move up but not down past the top edge.",
                  style="Dim.TLabel", wraplength=440, justify="left").grid(row=3, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Label(af, text="Fit").grid(row=4, column=0, sticky="w", pady=(6, 0))
        ff = ttk.Frame(af); ff.grid(row=4, column=1, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Combobox(ff, textvariable=var("art_fit"), values=["cover", "top"], state="readonly", width=8).pack(side="left")
        ttk.Label(ff, text="  air (top fit only)").pack(side="left")
        ttk.Entry(ff, textvariable=var("art_air"), width=6).pack(side="left", padx=4)
        # test look: optional wash + font sizes (Samuel 9-24)
        lk = ttk.LabelFrame(form, text="Test look (optional; None and 100% keep the house look)", padding=6); lk.grid(row=r, column=0, columnspan=4, sticky="ew", pady=(0, 6)); r += 1
        lk.columnconfigure(1, weight=1)
        def slider(row, label, name, lo, hi, default, deck_key=None):
            ttk.Label(lk, text=label).grid(row=row, column=0, sticky="w", pady=2)
            v = var(name, tk.IntVar, value=default)
            tk.Scale(lk, from_=lo, to=hi, resolution=1, orient="horizontal", variable=v, showvalue=True,
                     bg="#221a17", fg="#eadfc8", highlightthickness=0, troughcolor="#4a3a30").grid(row=row, column=1, sticky="ew")
            if deck_key:
                ttk.Button(lk, text="Apply to whole deck", command=lambda k=deck_key: self.apply_to_deck(k)).grid(row=row, column=2, padx=4)
            return v
        ttk.Label(lk, text="Wash texture").grid(row=0, column=0, sticky="w", pady=2)
        # bug B5: the apply button sits in the same column as the other "Apply to whole deck" buttons, so it isn't cut off
        ttk.Combobox(lk, textvariable=var("test_wash"), values=["None"] + E.list_textures(), state="readonly", width=18).grid(row=0, column=1, sticky="w")
        ttk.Button(lk, text="Apply to whole deck", command=lambda: self.apply_to_deck("test_wash")).grid(row=0, column=2, padx=4)
        slider(1, "Title wash %", "test_wash_title", 0, 100, 36)
        slider(2, "Description wash %", "test_wash_desc", 0, 100, 20)
        slider(3, "Deck banner size %", "deck_font_pct", 50, 200, 100, "deck_font_pct")
        slider(4, "Type size %", "type_font_pct", 50, 200, 100, "type_font_pct")
        slider(5, "Power number size %", "power_font_pct", 50, 200, 100, "power_font_pct")
        ttk.Label(lk, text="The wash sliders only matter when a wash texture is picked. It overrides the automatic gem or blood wash on that card; set it back to None to return to the automatic wash.",
                  style="Dim.TLabel", wraplength=440, justify="left").grid(row=6, column=0, columnspan=3, sticky="w", pady=(4, 0))
        # text position: nudge / centre each text element, per card or per blank (Samuel 9-25)
        tp = ttk.LabelFrame(form, text="Text position", padding=6); tp.grid(row=r, column=0, columnspan=4, sticky="ew", pady=(0, 6)); r += 1
        tp.columnconfigure(1, weight=1)
        ttk.Label(tp, text="Element").grid(row=0, column=0, sticky="w", pady=2)
        self.tp_elem = tk.StringVar(value="")
        ecb = ttk.Combobox(tp, textvariable=self.tp_elem, values=[n for _, n in TP_NAMES], state="readonly", width=22)
        ecb.grid(row=0, column=1, sticky="w", padx=4); ecb.bind("<<ComboboxSelected>>", lambda e: self._tp_changed())
        ttk.Label(tp, text="Level").grid(row=1, column=0, sticky="nw", pady=2)
        lvf = ttk.Frame(tp); lvf.grid(row=1, column=1, columnspan=2, sticky="ew", padx=4)
        self.tp_level = tk.StringVar(value="card")
        ttk.Radiobutton(lvf, text="This card only", variable=self.tp_level, value="card", command=self._tp_changed).pack(anchor="w")
        # fixed char width: the family name in the label never resizes the column
        self.tp_blank_rb = ttk.Radiobutton(lvf, text="All cards on this blank", width=46, variable=self.tp_level, value="blank", command=self._tp_changed)
        self.tp_blank_rb.pack(anchor="w")
        ttk.Label(tp, text="Move").grid(row=2, column=0, sticky="w", pady=2)
        mf = ttk.Frame(tp); mf.grid(row=2, column=1, columnspan=2, sticky="w", padx=4)
        ttk.Button(mf, text="◀", width=3, command=lambda: self.tp_nudge(-1, 0)).pack(side="left")
        ttk.Button(mf, text="▲", width=3, command=lambda: self.tp_nudge(0, -1)).pack(side="left")
        ttk.Button(mf, text="▼", width=3, command=lambda: self.tp_nudge(0, 1)).pack(side="left")
        ttk.Button(mf, text="▶", width=3, command=lambda: self.tp_nudge(1, 0)).pack(side="left")
        ttk.Label(mf, text="  step").pack(side="left")
        self.tp_step = tk.IntVar(value=2)
        ttk.Combobox(mf, textvariable=self.tp_step, values=[1, 2, 5, 10, 25], width=4, state="readonly").pack(side="left", padx=4)
        self.tp_read = tk.StringVar(value="Pick an element.")
        ttk.Label(tp, textvariable=self.tp_read, style="Dim.TLabel", width=1, anchor="w").grid(row=3, column=0, columnspan=3, sticky="ew", pady=2)
        cf2 = ttk.Frame(tp); cf2.grid(row=4, column=0, columnspan=3, sticky="w", pady=(2, 0))
        self.tp_btn_h = ttk.Button(cf2, text="Center ↔", command=lambda: self.tp_center("h")); self.tp_btn_h.pack(side="left")
        self.tp_btn_v = ttk.Button(cf2, text="Center ↕", command=lambda: self.tp_center("v")); self.tp_btn_v.pack(side="left", padx=4)
        self.tp_btn_b = ttk.Button(cf2, text="Center both", command=lambda: self.tp_center("both")); self.tp_btn_b.pack(side="left")
        af2 = ttk.Frame(tp); af2.grid(row=6, column=0, columnspan=3, sticky="w", pady=(4, 0))
        self.tp_btn_all = ttk.Button(af2, text="Center all on this blank", command=self.tp_center_all)
        self.tp_btn_all.pack(side="left")
        ttk.Button(af2, text="Reset", command=self.tp_reset).pack(side="left", padx=(12, 0))  # bug B5: was cut off on the Move row
        ttk.Label(tp, text="Blank-level moves change every card that uses this blank and mark them STALE (saved at once). Card-level moves change only this card (Save to keep them). "
                           "Nothing is centred automatically; Center only happens when you press it. Blood drops stay in the bottom-right corner, so they only center up/down. "
                           "The preview shows the element's area (dashed) and its ink (dotted); the outlines never go into a bake.",
                  style="Dim.TLabel", wraplength=440, justify="left").grid(row=7, column=0, columnspan=3, sticky="w", pady=(4, 0))
        # card details (Phase 2, 2026-11-28): fields the engine and the rules read, editable at last
        md = ttk.LabelFrame(form, text="Card details", padding=6); md.grid(row=r, column=0, columnspan=4, sticky="ew", pady=(0, 6)); r += 1
        md.columnconfigure(1, weight=1); md.columnconfigure(3, weight=1)
        ttk.Label(md, text="Subtype").grid(row=0, column=0, sticky="w", pady=2)
        self.subtype_cb = ttk.Combobox(md, textvariable=var("subtype"), values=[""], state="disabled", width=12)
        self.subtype_cb.grid(row=0, column=1, sticky="w", padx=4)
        ttk.Label(md, text="Owner").grid(row=0, column=2, sticky="w")
        ttk.Combobox(md, textvariable=var("owner"), values=[""] + OWNERS, state="readonly", width=10).grid(row=0, column=3, sticky="w", padx=4)
        ttk.Label(md, text="Support").grid(row=1, column=0, sticky="w", pady=2)
        ttk.Combobox(md, textvariable=var("support"), values=["", "yes", "no"], state="readonly", width=6).grid(row=1, column=1, sticky="w", padx=4)
        ttk.Label(md, text="Tags").grid(row=1, column=2, sticky="w")
        ttk.Entry(md, textvariable=var("tags")).grid(row=1, column=3, sticky="ew", padx=4)
        ttk.Label(md, text="Rule source").grid(row=2, column=0, sticky="w", pady=2)
        ttk.Entry(md, textvariable=var("rule_source")).grid(row=2, column=1, columnspan=3, sticky="ew", padx=4)
        ttk.Label(md, text="Subtype goes with Card type: Equipment can be one-shot or magical (blank = a regular item), and Power is a unit or a character. "
                           "Tags are separated by commas (for example: priest, human). "
                           "Owner 'none' means anyone can play it at its printed price. A blank box leaves the field off the card.",
                  style="Dim.TLabel", wraplength=440, justify="left").grid(row=3, column=0, columnspan=4, sticky="w", pady=(4, 0))
        # advanced
        adv = ttk.LabelFrame(form, text="Advanced (leave blank for the house defaults)", padding=6); adv.grid(row=r, column=0, columnspan=4, sticky="ew", pady=(0, 6)); r += 1
        adv.columnconfigure(1, weight=1); adv.columnconfigure(3, weight=1)
        ttk.Label(adv, text="Card id").grid(row=0, column=0, sticky="w"); ttk.Entry(adv, textvariable=var("id")).grid(row=0, column=1, sticky="ew", padx=4)
        ttk.Label(adv, text="Character folder").grid(row=0, column=2, sticky="w"); ttk.Combobox(adv, textvariable=var("group"), values=[g for g, _ in CHAR_GROUPS] + ["equipment"], width=12).grid(row=0, column=3, sticky="w")
        ttk.Label(adv, text="Export subfolder").grid(row=1, column=0, sticky="w"); ttk.Entry(adv, textvariable=var("out")).grid(row=1, column=1, sticky="ew", padx=4)
        ttk.Label(adv, text="Wash texture").grid(row=1, column=2, sticky="w"); ttk.Combobox(adv, textvariable=var("wash_tex"), values=[""] + sorted(p.name for p in E.TEXTURES.glob("*.jpg")), state="readonly", width=14).grid(row=1, column=3, sticky="w")
        ttk.Label(adv, text="Description wash (0-1)").grid(row=2, column=0, sticky="w"); ttk.Entry(adv, textvariable=var("desc_wash"), width=8).grid(row=2, column=1, sticky="w", padx=4)
        ttk.Label(adv, text="Hold note").grid(row=2, column=2, sticky="w"); ttk.Entry(adv, textvariable=var("hold")).grid(row=2, column=3, sticky="ew")
        self.note_lbl = ttk.Label(form, text="", style="Dim.TLabel", wraplength=460, justify="left"); self.note_lbl.grid(row=r, column=0, columnspan=4, sticky="w"); r += 1
        # actions
        bf = ttk.Frame(outer, padding=(0, 6)); bf.grid(row=2, column=0, columnspan=2, sticky="ew")
        ttk.Button(bf, text="Save card  (Ctrl+S)", command=self.save_card, style="Accent.TButton").pack(side="left")
        ttk.Button(bf, text="Revert", command=self.revert).pack(side="left", padx=4)
        ttk.Button(bf, text="Reload cards.json", command=self.reload_cards).pack(side="left")
        # bake buttons on their own row, so five buttons never get cut off in a narrow window
        bf2 = ttk.Frame(outer, padding=(0, 0, 0, 6)); bf2.grid(row=3, column=0, columnspan=2, sticky="ew")
        ttk.Button(bf2, text="Bake this card  (Ctrl+B)", command=self.bake_one, style="Accent.TButton").pack(side="right")
        ttk.Button(bf2, text="Bake to review", command=self.review_one).pack(side="right", padx=4)

    def _build_preview(self, main):
        f = ttk.Frame(main); f.grid(row=0, column=2, sticky="nsew", padx=(6, 0))
        f.rowconfigure(1, weight=1); f.columnconfigure(0, weight=1)
        top = ttk.Frame(f); top.grid(row=0, column=0, sticky="ew")
        ttk.Label(top, text="Live preview", style="Head.TLabel").pack(side="left")
        ttk.Checkbutton(top, text="show the bake on disk instead", variable=self.show_bake, command=self.schedule_preview).pack(side="right")
        self.canvas = tk.Canvas(f, width=400, height=540, bg="#140f0d", highlightthickness=0)
        self.canvas.grid(row=1, column=0, sticky="nsew")
        self._last_canvas = (0, 0)
        def _resized(e):
            if abs(e.width - self._last_canvas[0]) > 8 or abs(e.height - self._last_canvas[1]) > 8:
                self._last_canvas = (e.width, e.height)
                self.prev_lbl.configure(wraplength=max(120, e.width - 8))
                self.schedule_preview()
        self.canvas.bind("<Configure>", _resized)
        self.canvas.bind("<ButtonPress-1>", self._drag_start)
        self.canvas.bind("<B1-Motion>", self._drag_move)
        self.canvas.bind("<ButtonRelease-1>", self._drag_end)
        self.canvas.bind("<MouseWheel>", self._wheel)
        # Linux (X11, Tk 8.6) reports the wheel as buttons 4 (up) and 5 (down)
        self.canvas.bind("<Button-4>", lambda e: (setattr(e, "delta", 120), self._wheel(e))[1])
        self.canvas.bind("<Button-5>", lambda e: (setattr(e, "delta", -120), self._wheel(e))[1])
        # Fixed-size message box (Samuel 9-25): width=1 so long text never widens the column,
        # height=2 lines so wrapping never changes its height. Only rewritten when the text changes.
        self.prev_lbl = tk.Label(f, text="", width=1, height=2, anchor="nw", justify="left", wraplength=380,
                                 bg="#221a17", fg="#b8a890", font=(UI_FONT, 9))
        # Samuel 9-25: the line under the preview is hidden. The widget stays (unmapped) so the
        # self-test can still read the render message; ART MISSING and errors go to Warnings.
        f.grid_propagate(True)
        ttk.Label(f, text="Warnings", style="Head.TLabel").grid(row=3, column=0, sticky="w", pady=(6, 0))
        self.warn_txt = tk.Text(f, height=5, wrap="word", bg="#2e2420", fg="#ffb49a", relief="flat", font=(UI_FONT, 10))
        self.warn_txt.grid(row=4, column=0, sticky="ew")
        self.warn_txt.configure(state="disabled")

    # ---------------- list
    def filtered_rows(self):
        d = self.deck_filter.get(); s = self.status_filter.get(); q = self.search.get().strip().lower()
        names = {n: g for g, n in CHAR_GROUPS}
        out = []
        for r in self.rows:
            if d in names and r.get("group") != names[d]: continue
            if d == "Land" and E.card_type(r) != "land": continue  # bug 9: every Land (location) card, any deck
            if d == "Equipment (all)" and r.get("group") != "equipment": continue
            if d.startswith("Equipment: "):
                sel = d[len("Equipment: "):]
                if r.get("group") != "equipment": continue
                if sel in ("Chronicle", "Meme"):
                    if r.get("out") != "equipment/" + sel: continue
                elif r.get("deck") != sel: continue
            st = r.get("status", "ok")
            if s == "Complete" and st != "ok": continue
            if s == "Needs spec" and st != "needs_spec": continue
            if s == "Stub text" and st != "stub_text": continue
            if s == "Stale bake" and not r.get("stale"): continue
            if s == "Art missing" and not art_missing(r): continue
            if s == "On hold" and not r.get("hold"): continue
            if q and q not in (r.get("title", "") + " " + r.get("id", "")).lower(): continue
            out.append(r)
        return out

    def refresh_list(self, keep=None):
        sel = keep or (self.cur["id"] if self.cur else None)
        self.tree.delete(*self.tree.get_children())
        rows = self.filtered_rows()
        shown = {id(x) for x in rows}
        for i, r in enumerate(self.rows):
            if id(r) not in shown: continue
            tags = [r.get("status", "ok")]
            if r.get("stale"): tags.append("stale")
            if r.get("hold"): tags.append("hold")
            if art_missing(r): tags.append("artmissing")
            self.tree.insert("", "end", iid=str(i), values=(badge(r), r.get("title") or r["id"], "" if r.get("power") is None else r["power"]), tags=tags)
        n_ns = sum(r.get("status") == "needs_spec" for r in self.rows); n_st = sum(bool(r.get("stale")) for r in self.rows)
        n_am = sum(art_missing(r) for r in self.rows)
        self.count_lbl.configure(text=f"{len(rows)} shown  |  {n_ns} need spec  |  {n_am} art missing  |  {n_st} stale bakes")
        if sel:
            for iid in self.tree.get_children():
                if self.rows[int(iid)]["id"] == sel:
                    self.tree.selection_set(iid); self.tree.see(iid); break

    def on_select(self, _e=None):
        s = self.tree.selection()
        if not s: return
        row = self.rows[int(s[0])]
        if row is self.cur: return
        if self.dirty and self.cur is not None:
            ans = messagebox.askyesnocancel(APP_TITLE, f"Save your changes to {self.cur.get('title') or self.cur['id']} first?")
            if ans is None:
                self.refresh_list(keep=self.cur["id"]); return
            if ans and not self.save_card(quiet=True):
                self.refresh_list(keep=self.cur["id"]); return
        self.load_row(row)

    # ---------------- form <-> row
    def load_row(self, row):
        self.loading = True
        self.cur = row
        self._form_base = None
        self.text_offsets = E.clean_offsets(row.get("text_offsets"))  # Samuel 9-25: card-level text nudges
        g = lambda k, d="": "" if row.get(k) is None else row.get(k, d)
        for k in ("title", "deck", "type", "equipment", "rarity", "gem", "art", "id", "group", "out", "wash_tex", "hold"):
            self.v[k].set(str(g(k)))
        self._meta_shown = {k: meta_text(row, k) for k in META_KEYS}
        for k in META_KEYS:
            self.v[k].set(self._meta_shown[k])
        self.v["power"].set(str(g("power")))
        self.v["blood"].set(str(g("blood")))
        self.v["desc_wash"].set(str(g("desc_wash")))
        self.v["test_wash"].set(row.get("test_wash") or "None")
        for k, d in (("test_wash_title", 36), ("test_wash_desc", 20), ("deck_font_pct", 100), ("type_font_pct", 100), ("power_font_pct", 100)):
            self.v[k].set(int(round(to_float(row.get(k), d))))
        self._kind_shown = (type_text(row), subtype_text(row))
        self.v["card_type"].set(self._kind_shown[0])
        self._subtype_choices(self._kind_shown[0])
        self.v["subtype"].set(self._kind_shown[1])
        self.v["isolated"].set(bool(row.get("isolated")))
        self.v["art_zoom"].set(float(row.get("art_zoom") or 1.0))
        self.v["art_dx"].set(str(to_int(row.get("art_dx"), 0)))
        self.v["art_dy"].set(str(to_int(row.get("art_dy"), 0)))
        self.v["art_fit"].set(row.get("art_fit") or "cover")
        self.v["art_air"].set("" if row.get("art_air") is None else str(row["art_air"]))
        b = to_int(row.get("blood")); rar = str(row.get("rarity") or "")
        auto = self._auto_rarity(row) if b is not None else rar
        self.v["rarity_override"].set(bool(rar) and rar != auto)
        self._rar_mode(load=True)
        for w, k in ((self.text_w, "text"), (self.flavor_w, "flavor")):
            w.delete("1.0", "end"); w.insert("1.0", row.get(k) or ""); w.edit_modified(False)
        self.head_lbl.configure(text=f"{row.get('title') or row['id']}   [{badge(row)}]")
        self.note_lbl.configure(text=self._notes(row))
        self.loading = False
        self._tp_refresh()
        self.set_dirty(False)
        self.schedule_preview(delay=10)

    def _notes(self, row):
        notes = []
        if row.get("status") == "needs_spec":
            notes.append("This card has no saved spec. Fill in the fields, check the preview against the old bake (tick 'show the bake on disk'), then Save.")
        if art_missing(row):
            notes.append("ART MISSING: " + (f"the art file '{row.get('art')}' isn't on this computer." if row.get("art") else "no art picked yet.")
                         + " Pick art with Browse... A bake without art gets an empty dark art well.")
        if row.get("note"): notes.append(row["note"])
        if row.get("stale"): notes.append("The bake on disk is older than the current engine. Baking this card (or its deck) refreshes it.")
        if row.get("hold"): notes.append("ON HOLD: " + row["hold"] + ". Bake deck skips this card.")
        return "\n".join(notes)

    def _auto_rarity(self, row):
        band = E.rarity_for_blood(to_int(row.get("blood"), 0))
        if band == "gemstone" and is_equip(row):
            band = "blood"
        return band

    def _rar_mode(self, load=False):
        self.rarity_cb.configure(state="readonly" if self.v["rarity_override"].get() else "disabled")
        if not load and not self.v["rarity_override"].get():
            self._apply_auto_rarity()

    def _apply_auto_rarity(self):
        if to_int(self.v["blood"].get()) is None: return
        row = self.form_row()
        band = self._auto_rarity(row)
        if self.v["rarity"].get() != band:
            self.v["rarity"].set(band)
        if band == "gemstone" and not self.v["gem"].get():
            gem = GEM_FOR_GROUP.get(self.v["group"].get())
            if gem: self.v["gem"].set(gem)

    def form_row(self):
        if self.cur is None: return {}
        r = dict(self.cur)
        for k in ("title", "deck", "type", "art", "id", "group", "out"):
            r[k] = self.v[k].get().strip()
        r["rarity"] = self.v["rarity"].get().strip().lower()
        for k in ("equipment", "gem", "wash_tex", "hold"):
            val = self.v[k].get().strip()
            if val: r[k] = val
            else: r.pop(k, None)
        r["power"] = to_int(self.v["power"].get())
        r["blood"] = to_int(self.v["blood"].get())
        dw = to_float(self.v["desc_wash"].get())
        if dw is None: r.pop("desc_wash", None)
        else: r["desc_wash"] = dw
        r.update(self._look_values())
        for k in LOOK_KEYS:
            if k not in r or r[k] is None: r.pop(k, None)
        # Card type + subtype (Samuel 2026-11-28). Untouched: the stored card_kind/subtype stay exactly as they were
        # (even an old kind name). Changed: card_kind = the type, subtype only where the type has one.
        shown_kind = getattr(self, "_kind_shown", ("", ""))
        ct, st = self.v["card_type"].get().strip(), self.v["subtype"].get().strip()
        if (ct, st) != shown_kind:
            t = ct.lower()
            if t: r["card_kind"] = t
            else: r.pop("card_kind", None)
            if t in SUBTYPES and st in SUBTYPES[t] and st: r["subtype"] = st
            else: r.pop("subtype", None)
        for k in ("isolated",):  # attacker is no longer on the form; its stored value is kept as is
            on = bool(self.v[k].get())
            if k in r and bool(r[k]) == on: continue  # untouched: keep the stored value (an explicit false stays false)
            if on: r[k] = True
            else: r.pop(k, None)
        try: r["art_zoom"] = round(float(self.v["art_zoom"].get()), 3)
        except (tk.TclError, ValueError): r["art_zoom"] = 1.0
        r["art_dx"] = to_int(self.v["art_dx"].get(), 0)
        r["art_dy"] = to_int(self.v["art_dy"].get(), 0)
        if self.v["art_fit"].get() == "top":
            r["art_fit"] = "top"
            r["art_air"] = to_float(self.v["art_air"].get(), 0.88)
            r.setdefault("art_top_bias", 0.0)
        else:
            for k in ("art_fit", "art_air", "art_top_bias"): r.pop(k, None)
        r["text"] = self.text_w.get("1.0", "end-1c").strip()
        r["flavor"] = self.flavor_w.get("1.0", "end-1c").strip()
        # an unchanged number keeps its stored form (desc_wash 0 must not turn into 0.0 on a plain save)
        for k, old in self.cur.items():
            new = r.get(k)
            if (type(old) in (int, float) and type(new) in (int, float) and type(old) is not type(new) and old == new):
                r[k] = old
        # card details: a field the user didn't touch keeps its stored value exactly as it was
        shown = getattr(self, "_meta_shown", {})
        for k in META_KEYS:
            txt = self.v[k].get()
            if txt.strip() == shown.get(k, "").strip():
                continue
            val = meta_value(k, txt)
            if val is None: r.pop(k, None)
            else: r[k] = val
        if self.text_offsets: r["text_offsets"] = {k: list(v) for k, v in self.text_offsets.items()}  # Samuel 9-25
        else: r.pop("text_offsets", None)
        return r

    def _look_values(self):
        """Test-look fields; defaults are stored as None so untouched rows stay clean."""
        def iv(k, d):
            try: return int(self.v[k].get())
            except (tk.TclError, ValueError): return d
        out = {}
        tw = self.v["test_wash"].get().strip()
        on = tw and tw.lower() != "none"
        out["test_wash"] = tw if on else None
        out["test_wash_title"] = iv("test_wash_title", 36) if on else None
        out["test_wash_desc"] = iv("test_wash_desc", 20) if on else None
        for k in ("deck_font_pct", "type_font_pct", "power_font_pct"):
            v = iv(k, 100)
            out[k] = None if v == 100 else v
        return out

    def apply_to_deck(self, key):
        """Copy one test-look setting from this card to every card with the same deck banner."""
        if self.cur is None: return
        deck = self.v["deck"].get().strip()
        if not deck: return
        look = self._look_values()
        keys = ["test_wash", "test_wash_title", "test_wash_desc"] if key == "test_wash" else [key]
        names = {"test_wash": "wash", "deck_font_pct": "deck banner size", "type_font_pct": "type size", "power_font_pct": "power number size"}
        others = [o for o in self.rows if (o.get("deck") or "") == deck and o is not self.cur]
        if not self._ask(f"Apply this card's {names[key]} to all {len(others) + 1} cards in {deck}?"):
            return
        if not self.save_card(quiet=True): return
        cnt = [0]
        def mutate():  # runs on the card list as it is on disk (after a reload, if one was needed)
            for o in self.rows:
                if (o.get("deck") or "") != deck or o is self.cur: continue
                changed = False
                for k in keys:
                    if o.get(k) != look[k]:
                        changed = True
                        if look[k] is None: o.pop(k, None)
                        else: o[k] = look[k]
                if changed:
                    o["stale"] = True; cnt[0] += 1
        if not self._commit(f"apply the {names[key]} to {deck}", mutate): return
        n = cnt[0]
        self.refresh_list(keep=self.cur.get("id"))
        self.status.set(f"Applied {names[key]} to {deck}: {n} other cards changed and marked STALE. Bake deck to refresh them.")

    def on_field(self, name):
        if self.loading: return
        if name == "blood" and not self.v["rarity_override"].get():
            self._apply_auto_rarity()
        if name == "type":
            t = self.v["type"].get()
            if t in ("GERMAN", "SOVIET"):
                self.v["equipment"].set(t.lower())
                if not self.v["rarity_override"].get(): self._apply_auto_rarity()
            elif self.v["equipment"].get():
                self.v["equipment"].set("")
        if name == "card_type":
            t = self.v["card_type"].get()
            self._subtype_choices(t)
            opts = SUBTYPES.get(t.lower())
            if not opts: self.v["subtype"].set("")
            elif self.v["subtype"].get() not in opts: self.v["subtype"].set(opts[0])  # Power: unit by default
        if name == "art" and self.cur is not None:
            self.note_lbl.configure(text=self._notes(dict(self.cur, art=self.v["art"].get().strip())))
        if name in ("type", "gem", "equipment", "rarity"):
            self._tp_refresh()  # the blank family may have changed
        self.set_dirty(True)
        self.schedule_preview()

    def _subtype_choices(self, type_name):
        """The Subtype box offers only what fits the Card type (and is greyed out for the other types)."""
        opts = SUBTYPES.get((type_name or "").lower())
        if hasattr(self, "subtype_cb"):
            self.subtype_cb.configure(values=opts or [""], state="readonly" if opts else "disabled")

    def _text_modified(self, e):
        w = e.widget
        if w.edit_modified():
            w.edit_modified(False)
            if not self.loading:
                self.set_dirty(True); self.schedule_preview(delay=600)

    def set_dirty(self, d):
        self.dirty = d
        self.dirty_lbl.configure(text="unsaved changes" if d else "")

    def save_card(self, quiet=False):
        """Save the open card. If cards.json changed on disk (another chat or tool), only this card is
        written into the disk copy; every other card keeps the outside changes. If this same card also
        changed on disk, ask instead of overwriting it."""
        if self.cur is None: return False
        r = self.form_row()
        if not r["id"]:
            messagebox.showerror(APP_TITLE, "The card needs an id (Advanced section)."); return False
        orig_id = self.cur.get("id")
        base = self._form_base if self._form_base is not None else self._synced.get(orig_id)
        raw = doc = None
        if self._disk_changed():
            try:
                raw, doc = self._read_disk()
            except Exception as ex:
                log("save read " + traceback.format_exc())
                messagebox.showerror(APP_TITLE, f"cards.json changed on disk and can't be read right now, so nothing was saved.\n\n{ex}"); return False
            d = next((o for o in doc["cards"] if o.get("id") == orig_id), None)
            disk_now = canon(d) if d is not None else None
        else:
            disk_now = self._synced.get(orig_id)
        if disk_now != base:
            name = self.cur.get("title") or orig_id
            what = "changed" if disk_now is not None else "removed from cards.json"
            ans = messagebox.askyesnocancel(APP_TITLE,
                f"{name} was {what} outside Card Studio (another chat or tool) after you started editing it.\n\n"
                "Yes: save your version of this card. Only this card's outside change is replaced; every other card keeps the outside changes.\n"
                "No: drop your edits and load the version on disk.\n"
                "Cancel: do nothing for now.", icon="warning")
            if ans is None:
                return False
            if ans is False:
                if doc is not None: self._adopt(raw, doc)
                self._after_reload(orig_id, keep_form=False)
                self.status.set(f"Loaded the outside version of {name}. Your edits were dropped.")
                return False
        if doc is not None:
            self._adopt(raw, doc, keep_form=True)
            self._refresh_deck_choices()
        target = next((o for o in self.rows if o.get("id") == orig_id), None)
        if any(o is not target and o.get("id") == r["id"] for o in self.rows):
            messagebox.showerror(APP_TITLE, f"Another card already uses the id {r['id']}."); return False
        if not r.get("out"):
            r["out"] = f"{r.get('group') or 'misc'}/Chronicle"
        miss = missing_fields(r)
        stubby = "stub" in r["text"].lower() or not r["text"]
        if miss: r["status"] = "needs_spec"
        elif stubby: r["status"] = "stub_text"
        else: r["status"] = "ok"
        r.pop("rarity_override", None)
        if target is None:  # gone from disk and the user chose to keep it
            target = {}; self.rows.append(target)
        target.clear(); target.update(r); self.cur = target
        self._meta_shown = {k: meta_text(target, k) for k in META_KEYS}  # the saved card is the new starting point
        self._kind_shown = (self.v["card_type"].get().strip(), self.v["subtype"].get().strip())
        self._write_disk()
        self._form_base = None
        self.set_dirty(False)
        self.refresh_list(keep=r["id"])
        self.head_lbl.configure(text=f"{r.get('title') or r['id']}   [{badge(r)}]")
        merged = "  (merged with outside changes to cards.json)" if doc is not None else ""
        self.status.set(f"Saved {r.get('title') or r['id']}" + (f"  (still missing: {', '.join(miss)})" if miss else "") + merged)
        return True

    # ---------------- cards.json sync (stale-write protection, 2026-11-28)
    def _read_disk(self):
        """(bytes, document) of cards.json as it is on disk right now."""
        raw = CARDS_JSON.read_bytes()
        doc = json.loads(raw.decode("utf-8"))
        if not isinstance(doc, dict) or not isinstance(doc.get("cards"), list):
            raise ValueError("cards.json has no card list")
        return raw, doc

    def _adopt(self, raw, doc, keep_form=False):
        """Use doc as the card list and remember it as what is on disk.
        keep_form: the open form keeps its edits. If its card changed on disk meanwhile, remember the
        copy the form started from, so Save asks instead of overwriting the outside change."""
        old = getattr(self, "_synced", {})
        cur_id = self.cur.get("id") if self.cur is not None else None
        self.doc = doc; self.rows = doc["cards"]
        self._disk_hash = sha(raw)
        self._synced = {o.get("id"): canon(o) for o in self.rows}
        self._outside_note = False
        if cur_id is None:
            return
        fresh = next((o for o in self.rows if o.get("id") == cur_id), None)
        if keep_form:
            started = self._form_base if self._form_base is not None else old.get(cur_id)
            if started != self._synced.get(cur_id):
                self._form_base = started
            if fresh is not None:
                self.cur = fresh  # hidden fields come from disk; the form fields stay as typed
            # else: keep the detached row so the form isn't lost; Save asks about it
        else:
            self.cur = fresh

    def _disk_changed(self):
        try:
            return sha(CARDS_JSON.read_bytes()) != self._disk_hash
        except OSError:
            return True

    def _write_disk(self):
        """The only place that writes cards.json. Callers check _disk_changed() first (see _commit)."""
        # same bytes as the old text-mode writer on Windows: indent 1, UTF-8, CRLF line ends
        # (CRLF on every system, so a save on Linux doesn't rewrite every line of cards.json)
        data = json.dumps(self.doc, ensure_ascii=False, indent=1).replace("\n", "\r\n").encode("utf-8")
        tmp = CARDS_JSON.with_suffix(".json.tmp")
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, CARDS_JSON)
        self._disk_hash = sha(data)
        self._synced = {o.get("id"): canon(o) for o in self.rows}
        self._outside_note = False

    def _commit(self, label, mutate):
        """Run mutate() on the card list and write cards.json. If cards.json changed on disk since it was
        loaded, ask first: reload it and then redo the action, or cancel. Never overwrites silently.
        mutate() may return False to cancel the write."""
        if self._disk_changed():
            ok = messagebox.askokcancel(APP_TITLE,
                "cards.json was changed outside Card Studio (maybe by a Grok chat) since it was loaded.\n\n"
                f"OK: reload the card list from disk, then {label}.\n"
                "Cancel: do nothing.", icon="warning")
            if not ok:
                self.status.set("Nothing written: cards.json changed on disk. Press Reload cards.json, then try again.")
                return False
            try:
                raw, doc = self._read_disk()
            except Exception as ex:
                log("commit read " + traceback.format_exc())
                messagebox.showerror(APP_TITLE, f"Can't read cards.json, so nothing was written.\n\n{ex}"); return False
            cid = self.cur.get("id") if self.cur is not None else None
            self._adopt(raw, doc, keep_form=self.dirty)
            self._after_reload(cid, keep_form=self.dirty)
        if mutate() is False:
            return False
        self._write_disk()
        return True

    def write_json(self):
        """Write the card list as it is in memory (guarded: asks if cards.json changed on disk)."""
        return self._commit("save", lambda: None)

    def _refresh_deck_choices(self):
        try: self.deck_cb.configure(values=self._deck_choices())
        except Exception: pass

    def _after_reload(self, cid, keep_form):
        """Redraw the list after the card list was replaced from disk."""
        self._refresh_deck_choices()
        self._last_req_key = None
        if keep_form:
            self.refresh_list(keep=cid)
            return
        row = next((o for o in self.rows if o.get("id") == cid), None) if cid else None
        self.cur = None
        self.refresh_list(keep=cid)
        if row is not None:
            self.load_row(row)
        else:
            self.set_dirty(False)
            kids = self.tree.get_children()
            if kids: self.tree.selection_set(kids[0]); self.tree.focus(kids[0])

    def reload_cards(self):
        """Reload cards.json from disk (the Reload button)."""
        if self.busy:
            messagebox.showinfo(APP_TITLE, "Wait for the bake to finish, then reload."); return False
        if self.dirty and self.cur is not None:
            ans = messagebox.askyesnocancel(APP_TITLE, f"Save your changes to {self.cur.get('title') or self.cur['id']} before reloading?\n\nNo throws them away.")
            if ans is None: return False
            if ans and not self.save_card(quiet=True): return False
        try:
            raw, doc = self._read_disk()
        except Exception as ex:
            log("reload " + traceback.format_exc())
            messagebox.showerror(APP_TITLE, f"Can't read cards.json.\n\n{ex}"); return False
        cid = self.cur.get("id") if self.cur is not None else None
        self.dirty = False
        self._adopt(raw, doc)
        self._after_reload(cid, keep_form=False)
        self.status.set(f"Reloaded cards.json: {len(self.rows)} cards.")
        return True

    def _watch_disk(self):
        """Every few seconds: if cards.json changed outside the studio, say so in the status bar."""
        try:
            if not self.busy and not self._outside_note and self._disk_changed():
                self._outside_note = True
                self.status.set("cards.json was changed outside Card Studio. Press Reload cards.json to see the changes (saving still keeps them).")
        except Exception:
            pass
        self.root.after(4000, self._watch_disk)

    def revert(self):
        if self.cur is not None: self.load_row(self.cur)

    def new_card(self):
        """A new card for the list that's showing (bug B3: it used to make a German card for every equipment list)."""
        sel = self.deck_filter.get()
        g = {n: k for k, n in CHAR_GROUPS}.get(sel)
        if not g and (sel.startswith("Equipment") or sel == "Land"): g = "equipment"
        g = g or "lilly"
        prefix = "location" if sel == "Land" else g
        n = 1
        while any(r["id"] == f"{prefix}_new_{n:02d}" for r in self.rows): n += 1
        row = dict(id=f"{prefix}_new_{n:02d}", status="needs_spec", group=g, out=f"{g}/Chronicle", deck=DECK_FOR_GROUP.get(g, ""),
                   title="NEW CARD", type="GERMAN" if g == "equipment" else "", rarity="", power=None, blood=None, text="", flavor="",
                   art="", art_zoom=1.0, art_dx=0, art_dy=0, stale=False)
        if g == "equipment": row["equipment"] = "german"
        # card details: set them, so the engine and the rules never have to guess.
        # Character decks: a support spell (the most common card there). Equipment: an equipment item, no owner.
        row["owner"] = OWNER_FOR_GROUP.get(g, "none")
        if g == "equipment":
            row["card_kind"] = "equipment"
        else:
            row["card_kind"] = "spell"; row["support"] = True
        row["rule_source"] = time.strftime("new in Card Studio %Y-%m-%d, provisional")
        if sel == "Land":
            # bug 9: a new card made while Land is shown is a Land card, set up like the 29 existing ones
            row.update(out="equipment/Location", card_kind="land", support=True, power=0)
        elif sel.startswith("Equipment: "):
            # bug B3: take the banner, type, nation and folder from the list that's showing
            pick = sel[len("Equipment: "):]
            if pick in ("Chronicle", "Meme"):
                row["out"] = "equipment/" + pick
            else:
                same = [r for r in self.rows if r.get("group") == "equipment" and r.get("deck") == pick]
                same = [r for r in same if E.card_type(r) != "land"] or same  # a folder of only Land cards (RELIGION) still counts
                if same:
                    from collections import Counter
                    typ, nat = Counter((r.get("type"), r.get("equipment")) for r in same).most_common(1)[0][0]
                    row.update(deck=pick, type=typ or row["type"])
                    if nat: row["equipment"] = nat
                    else: row.pop("equipment", None)
        self._insert_row(row)

    def duplicate(self):
        if self.cur is None: return
        row = json.loads(json.dumps(self.form_row()))
        base = row["id"] + "_copy"; nid = base; n = 2
        while any(r["id"] == nid for r in self.rows): nid = f"{base}{n}"; n += 1
        row.update(id=nid, title=(row.get("title") or "") + " (copy)", current_bake="", stale=False)
        row.pop("hold", None); row.pop("bake_art", None)
        self._insert_row(row, after=self.cur)

    def _insert_row(self, row, after=None):
        if self.dirty and self.cur is not None and not messagebox.askyesno(APP_TITLE, "Discard unsaved changes on the current card?"):
            return
        after_id = after.get("id") if after is not None else None
        def mutate():  # on the card list as it is on disk (after a reload, if one was needed)
            ids = {o.get("id") for o in self.rows}
            base, n = row["id"], 2
            while row["id"] in ids: row["id"] = f"{base}_{n}"; n += 1
            idx = next((i + 1 for i, o in enumerate(self.rows) if after_id and o.get("id") == after_id), len(self.rows))
            self.rows.insert(idx, row)
        if not self._commit("add the new card", mutate): return
        self.status_filter.set("All cards"); self.search.set("")
        self.cur = None
        self.refresh_list(keep=row["id"])
        self.load_row(row)

    def delete_card(self):
        """Delete = retire: the card moves from cards.json into cards_RETIRED.json. Bakes stay on disk."""
        if self.cur is None: return
        cid = self.cur.get("id"); name = self.cur.get("title") or cid
        if not messagebox.askyesno(APP_TITLE, f"Retire {name}?\n\nIt moves out of the card list into cards_RETIRED.json, "
                                   "so it can be brought back later. Its baked JPGs stay on disk.", icon="warning"):
            return
        gone = [False]
        def mutate():  # on the card list as it is on disk (after a reload, if one was needed)
            target = next((o for o in self.rows if o.get("id") == cid), None)
            if target is None:
                gone[0] = True; return False
            try:
                self._retire(target)
            except Exception as ex:
                log("retire " + traceback.format_exc())
                messagebox.showerror(APP_TITLE, f"Couldn't add {name} to cards_RETIRED.json, so it was not removed.\n\n{ex}")
                return False
            self.rows.remove(target)
        if not self._commit(f"retire {name}", mutate):
            if gone[0]:
                self.status.set(f"{name} is no longer in cards.json (removed outside Card Studio). Nothing to retire.")
                self.cur = None; self.set_dirty(False); self.refresh_list()
            return
        self.cur = None; self.set_dirty(False); self.refresh_list()
        self.status.set(f"Retired {name}: moved to cards_RETIRED.json. Its bakes are still on disk.")
        kids = self.tree.get_children()
        if kids: self.tree.selection_set(kids[0])

    def _retire(self, row):
        """Append a copy of row to cards_RETIRED.json, keeping its note and the cards already there."""
        if RETIRED_JSON.exists():
            d = json.loads(RETIRED_JSON.read_text(encoding="utf-8"))
            if not isinstance(d, dict) or not isinstance(d.get("cards"), list):
                raise ValueError("cards_RETIRED.json isn't in the expected format (no card list)")
        else:
            d = {"note": "Cards moved out of cards.json. Card Studio's Delete button puts cards here.", "cards": []}
        rec = json.loads(json.dumps(row))
        rec["retired"] = {"date": time.strftime("%Y-%m-%d %H:%M"), "by": "Card Studio", "how": "Delete button"}
        d["cards"].append(rec)
        tmp = RETIRED_JSON.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=4), encoding="utf-8")
        os.replace(tmp, RETIRED_JSON)

    def pick_art(self):
        start = E.ROOT / "art"
        curp = self.v["art"].get()
        if curp and E.resolve(curp).parent.exists(): start = E.resolve(curp).parent
        p = filedialog.askopenfilename(title="Pick card art", initialdir=str(start), filetypes=IMG_TYPES)
        if p:
            self.v["art"].set(rel_to_root(Path(p)))

    def reset_art(self):
        self.v["art_zoom"].set(1.0); self.v["art_dx"].set("0"); self.v["art_dy"].set("0")

    def nudge(self, sx, sy):
        st = int(self.step.get() or 10)
        self.v["art_dx"].set(str(to_int(self.v["art_dx"].get(), 0) + sx * st))
        self.v["art_dy"].set(str(to_int(self.v["art_dy"].get(), 0) + sy * st))

    def _drag_start(self, e):
        self._drag = (e.x, e.y, to_int(self.v["art_dx"].get(), 0), to_int(self.v["art_dy"].get(), 0))

    def _drag_move(self, e):
        if not getattr(self, "_drag", None) or self.show_bake.get(): return
        x0, y0, dx0, dy0 = self._drag
        s = self.preview_scale or 0.45
        self.prev_lbl.configure(text=f"moving art: x {dx0 + int((e.x - x0) / s)}, y {dy0 + int((e.y - y0) / s)}  (let go to apply)")

    def _drag_end(self, e):
        if not getattr(self, "_drag", None) or self.show_bake.get(): return
        x0, y0, dx0, dy0 = self._drag; self._drag = None
        s = self.preview_scale or 0.45
        if abs(e.x - x0) + abs(e.y - y0) < 3: return
        self.v["art_dx"].set(str(dx0 + int((e.x - x0) / s)))
        self.v["art_dy"].set(str(dy0 + int((e.y - y0) / s)))

    def _wheel(self, e):
        if self.show_bake.get(): return
        z = float(self.v["art_zoom"].get() or 1.0) + (0.05 if e.delta > 0 else -0.05)
        self.v["art_zoom"].set(round(max(0.5, min(3.0, z)), 2))

    # ---------------- text position (Samuel 9-25)
    def _tp_key(self):
        return TP_KEY.get(self.tp_elem.get())

    def _tp_family(self):
        if self.cur is None: return None
        try: return E.blank_family(E.normalize(self.form_row()))
        except Exception: return None

    def _tp_parts(self, e, fam):
        """(blank, card) offsets of one element as int pairs."""
        b = E.blank_offsets_for(fam).get(e, (0, 0)) if fam else (0, 0)
        c = tuple(self.text_offsets.get(e, (0, 0)))
        return (int(b[0]), int(b[1])), (int(c[0]), int(c[1]))

    def _tp_refresh(self):
        """Level label, readout and button states. Only rewrites what changed (no jitter)."""
        if not hasattr(self, "tp_blank_rb"): return
        fam = self._tp_family()
        txt = f"All cards on this blank ({fam})" if fam else "All cards on this blank (fill in the type first)"
        if self.tp_blank_rb.cget("text") != txt: self.tp_blank_rb.configure(text=txt)
        self.tp_blank_rb.state(["!disabled"] if fam else ["disabled"])
        if not fam and self.tp_level.get() == "blank": self.tp_level.set("card")
        e = self._tp_key()
        if e is None:
            rd = "Pick an element."
        else:
            (bx, by), (cx, cy) = self._tp_parts(e, fam)
            rd = f"blank {bx},{by} + card {cx},{cy} = total {bx + cx},{by + cy}"
        if self.tp_read.get() != rd: self.tp_read.set(rd)
        on = ["!disabled"] if e else ["disabled"]
        self.tp_btn_v.state(on)
        # Mecan: blood cost stays bottom-right, so no sideways centring for the drops
        for b in (self.tp_btn_h, self.tp_btn_b): b.state(["disabled"] if e in (None, "blood") else ["!disabled"])
        self.tp_btn_all.state(["!disabled"] if fam else ["disabled"])

    def _tp_changed(self):
        self._tp_refresh(); self._draw_outline()

    def _tp_set(self, level, e, dx, dy, fam=None):
        """Store one element's offset at one level. Card: form state (dirty). Blank: file + STALE."""
        dx, dy = int(dx), int(dy)
        if level == "card":
            if dx or dy: self.text_offsets[e] = [dx, dy]
            else: self.text_offsets.pop(e, None)
            self.set_dirty(True)
        else:
            doc = E.load_blank_offsets(); d = doc["blanks"].setdefault(fam, {})
            if dx or dy: d[e] = [dx, dy]
            else: d.pop(e, None)
            self._tp_save_blank(doc, fam)
        self._tp_refresh()
        self.schedule_preview(delay=50)

    def _tp_save_blank(self, doc, fam):
        """Blank level: write blank_offsets.json, mark the family STALE, write only the stale flags."""
        cnt = [0]
        def mutate():  # on the card list as it is on disk (after a reload, if one was needed)
            E.save_blank_offsets(doc)
            for o in self.rows:
                try: f = E.blank_family(E.normalize(o))
                except Exception: f = None
                if f == fam:
                    o["stale"] = True; cnt[0] += 1
        # saved rows only; unsaved edits on this card stay unsaved
        if not self._commit("save the text position for every card on this blank", mutate):
            self.last_tp_stale = 0
            return 0
        n = cnt[0]
        self.refresh_list(keep=self.cur.get("id") if self.cur else None)
        if self.cur is not None: self.head_lbl.configure(text=f"{self.cur.get('title') or self.cur['id']}   [{badge(self.cur)}]")
        self.last_tp_stale = n
        return n

    def _tp_level_fam(self):
        fam = self._tp_family(); level = self.tp_level.get()
        if level == "blank" and not fam: level = "card"
        return level, fam

    def tp_nudge(self, sx, sy):
        e = self._tp_key()
        if e is None or self.cur is None:
            self.status.set("Pick a text element under Text position first."); return
        st = int(self.tp_step.get() or 2)
        level, fam = self._tp_level_fam()
        b, c = self._tp_parts(e, fam)
        x, y = b if level == "blank" else c
        self._tp_set(level, e, x + sx * st, y + sy * st, fam)
        if level == "blank": self.status.set(f"{TP_NAME[e]} moved on every {fam} card ({self.last_tp_stale} marked STALE).")

    def tp_reset(self):
        e = self._tp_key()
        if e is None or self.cur is None: return
        level, fam = self._tp_level_fam()
        self._tp_set(level, e, 0, 0, fam)

    def tp_center(self, axis):
        e = self._tp_key()
        if e is None or self.cur is None: return
        if e == "blood" and axis != "v": return  # Mecan: drops stay in the corner
        r = self.form_row()
        miss = missing_fields(r)
        if miss:
            self.status.set("Can't center yet. Missing: " + ", ".join(miss)); return
        level, fam = self._tp_level_fam()
        try:
            with RENDER_LOCK:
                tx, ty = E.center_offsets(r, e, axis)
        except Exception as ex:
            log("center " + traceback.format_exc()); self.status.set(f"Can't center: {ex}"); return
        b, c = self._tp_parts(e, fam)
        if level == "blank": self._tp_set("blank", e, tx - c[0], ty - c[1], fam)
        else: self._tp_set("card", e, tx - b[0], ty - b[1], fam)
        how = {"h": "left-right", "v": "up-down", "both": "both ways"}[axis]
        self.status.set(f"{TP_NAME[e]} centered ({how}) on " + ("this card." if level == "card" else f"every {fam} card."))

    def tp_center_all(self):
        fam = self._tp_family()
        if not fam or self.cur is None: return
        n = 0
        for o in self.rows:
            try: n += E.blank_family(E.normalize(o)) == fam
            except Exception: pass
        if not self._ask(f"Center every text element on all {n} cards that use the {fam} blank?\n\n"
                         "Description and flavor center left-right only; blood drops stay where they are. The cards are marked STALE."):
            return
        try:
            with RENDER_LOCK:
                vals = E.center_all_for_family(self.rows, fam)
        except Exception as ex:
            log("center all " + traceback.format_exc()); self.status.set(f"Can't center: {ex}"); return
        if not vals:
            self.status.set(f"No complete (OK) card on the {fam} blank to measure from."); return
        doc = E.load_blank_offsets(); d = doc["blanks"].setdefault(fam, {})
        for k, (dx, dy) in vals.items():  # written to disk by _tp_save_blank, only if cards.json can be written too
            if dx or dy: d[k] = [int(dx), int(dy)]
            else: d.pop(k, None)
        m = self._tp_save_blank(doc, fam)
        self._tp_refresh(); self.schedule_preview(delay=50)
        self.status.set(f"Centered all text on the {fam} blank: {m} cards marked STALE. Bake them to refresh.")

    def _draw_outline(self):
        """Faint area (dashed) + ink (dotted) boxes of the selected element. Canvas only, never baked."""
        self.canvas.delete("outline")
        e = self._tp_key(); info = self._last_info or {}
        if e is None or self.show_bake.get(): return
        s = self.preview_scale or 0.45; L = self._img_left
        for k, col, dash in (("boxes", "#c9b27a", (4, 3)), ("ink", "#7ab8c9", (1, 2))):
            b = (info.get(k) or {}).get(e)
            if b:
                self.canvas.create_rectangle(L + b[0] * s, b[1] * s, L + b[2] * s, b[3] * s, outline=col, dash=dash, width=1, tags="outline")

    # ---------------- preview
    def schedule_preview(self, delay=300):
        if self.preview_job: self.root.after_cancel(self.preview_job)
        self.preview_job = self.root.after(delay, self._request_preview)

    def _request_preview(self):
        self.preview_job = None
        if self.cur is None: return
        r = self.form_row()
        ch = max(200, self.canvas.winfo_height() or 540); cw = max(150, self.canvas.winfo_width() or 400)
        scale = min(cw / 1216, ch / 1632)
        try: fam = E.blank_family(E.normalize(r)); bo = json.dumps(E.blank_offsets_for(fam), sort_keys=True)  # Samuel 9-25: blank nudges re-render
        except Exception: bo = ""
        key = (json.dumps(r, sort_keys=True, default=str), bo, round(scale, 4), bool(self.show_bake.get()))
        if key == getattr(self, "_last_req_key", None):
            return  # nothing changed: don't re-render or redraw
        self._last_req_key = key
        self.renders = getattr(self, "renders", 0) + 1
        self.req_q.put((r, scale, bool(self.show_bake.get()), list(self.rows)))
        # Keep the last message while rendering; a short "rendering..." swap made the box flicker.

    def _preview_worker(self):
        while True:
            job = self.req_q.get()
            while not self.req_q.empty():
                job = self.req_q.get()
            r, scale, show_bake, rows = job
            info = {"overflow": None}; msg = ""; img = None
            try:
                if show_bake:
                    p = self._open_bake(r)
                    if p is not None: img = p; msg = "bake on disk: " + str(r.get("current_bake"))
                    else: img = placeholder(["NO BAKE ON DISK", "This card hasn't been baked", "on this computer yet."]); msg = "No bake on disk for this card yet."
                else:
                    miss = missing_fields(r)
                    if miss:
                        p = self._open_bake(r)
                        img = p if p is not None else placeholder(["NEEDS SPEC", "Missing: " + ", ".join(miss)[:48], "Fill in the fields to see the card."])
                        msg = "Can't render yet. Missing: " + ", ".join(miss) + (". Showing the old bake." if p is not None else "")
                    else:
                        t0 = time.time()
                        with RENDER_LOCK:
                            img = E.render_image(r); info = dict(E.LAST_INFO)
                        msg = f"live render ({time.time() - t0:.1f}s)" + (f", text size {info.get('body_size')}" if info.get("body_size") else "")
                        if info.get("art_missing") or art_missing(r):
                            img = stamp_art_missing(img)
                            msg = "ART MISSING. Pick art with Browse... (a bake now would have an empty art well)  |  " + msg
                if img is not None:
                    img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.Resampling.LANCZOS)
            except Exception as ex:
                log("preview " + traceback.format_exc()); msg = f"Render error: {ex}"
                try:
                    img = placeholder(["CAN'T PREVIEW", str(ex)[:50], "Details are in studio_log.txt"])
                    img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.Resampling.LANCZOS)
                except Exception:
                    img = None
            self.res_q.put((r.get("id"), img, scale, msg, info, rows, r))

    def _open_bake(self, r):
        """The card's last bake as an image, or None if it's gone or unreadable."""
        p = resolve_any(r.get("current_bake"))
        if not p or not Path(p).is_file():
            return None
        try:
            return Image.open(p).convert("RGB")
        except Exception:
            log("old bake " + str(p) + " " + traceback.format_exc())
            return None

    def _set_msg(self, text):
        """Rewrite the preview message only when it actually changes."""
        if self.prev_lbl.cget("text") != text:
            self.prev_lbl.configure(text=text)
            self.msg_writes = getattr(self, "msg_writes", 0) + 1

    def _poll_results(self):
        try:
            while True:
                cid, img, scale, msg, info, rows, r = self.res_q.get_nowait()
                if self.cur is None or cid != self.v["id"].get().strip():
                    continue
                self.canvas.delete("all")
                if img is not None:
                    self.photo = ImageTk.PhotoImage(img); self.preview_scale = scale
                    cx = max(0, self.canvas.winfo_width() // 2)
                    self.canvas.create_image(cx, 0, anchor="n", image=self.photo)
                    self._img_left = cx - img.width // 2
                self._last_info = info if img is not None else {}
                self._draw_outline()  # Samuel 9-25: only on a new result or element change
                self._set_msg(msg)
                self.show_warnings(r, info.get("overflow"), err=msg if msg.startswith("Render error") else None, clipped=info.get("clipped"))
        except queue.Empty:
            pass
        self.root.after(80, self._poll_results)

    def show_warnings(self, r, overflow, err=None, clipped=None):
        w = warnings_for(r, self.rows, overflow)
        for e in clipped or []:  # Samuel 9-25: text nudged past its clip area
            w.append(f"{TP_NAME.get(e, e)} is nudged partly outside its area and gets cut off.")
        if art_missing(r):
            w.insert(0, "ART MISSING: pick art with Browse... (a bake now gets an empty dark art well).")
        if err:
            w.insert(0, err + " (details in studio_log.txt)")
        miss = missing_fields(r)
        if miss: w.insert(0, "Not ready to bake. Missing: " + ", ".join(miss) + ".")
        if r.get("status") == "stub_text" or "stub" in (r.get("text") or "").lower(): w.append("The description is still stub text.")
        text = "\n".join("• " + x for x in w) if w else "No warnings. The card follows the house locks."
        if text == getattr(self, "_last_warn", None):
            return
        self._last_warn = text
        self.warn_txt.configure(state="normal"); self.warn_txt.delete("1.0", "end")
        self.warn_txt.insert("1.0", text)
        self.warn_txt.configure(state="disabled", fg="#ffb49a" if w else "#9fd49a")

    # ---------------- bake
    def _show_out(self):
        od = self.settings.get("output_dir")
        if hasattr(self, "out_lbl"):
            self.out_lbl.configure(text=("Output: " + od) if od else "Output: not chosen yet")

    def choose_output_dir(self, path=None):
        """Ask where bakes go (or take path, for the self-test). Saved to studio_settings.json."""
        if path is None and self.selftest and getattr(self, "selftest_dir", None):
            path = self.selftest_dir; self.selftest_asked = getattr(self, "selftest_asked", 0) + 1
        if path is None:
            cur = self.settings.get("output_dir")
            start = cur if cur and Path(cur).exists() else str(Path.home() / "Documents")
            path = filedialog.askdirectory(title="Choose the folder for baked cards", initialdir=start, mustexist=False)
            if not path:
                return None
        p = Path(path)
        try:
            p.mkdir(parents=True, exist_ok=True)
        except Exception as ex:
            messagebox.showerror(APP_TITLE, f"Can't use that folder:\n{p}\n\n{ex}"); return None
        self.settings["output_dir"] = str(p)
        save_settings(self.settings)
        self._show_out()
        self.status.set(f"Output folder: {p}")
        return p

    def out_root(self, ask=True):
        """The chosen output folder. Asks for one when none is saved (or the saved one is gone)."""
        od = self.settings.get("output_dir")
        if od:
            p = Path(od)
            try:
                p.mkdir(parents=True, exist_ok=True)
                return p
            except Exception:
                log("output folder unusable " + od)
        if not ask:
            return None
        if not self.selftest:
            messagebox.showinfo(APP_TITLE, "Pick the folder where baked cards should go. Card Studio remembers it. You can change it later with Output folder...")
        return self.choose_output_dir()

    def open_exports(self):
        p = self.out_root()
        if p is not None: self._open(p)

    def _ask(self, msg):
        if self.selftest:
            self.last_prompt = msg; return True
        return messagebox.askyesno(APP_TITLE, msg)

    def export_dir(self, r):
        base = self.out_root(ask=False) or (STUDIO / "exports")
        return base / (r.get("out") or f"{r.get('group') or 'misc'}/Chronicle")

    def bake_one(self):
        if self.cur is None or self.busy: return
        if self.dirty and not self.save_card(quiet=True): return
        r = self.cur
        miss = missing_fields(r)
        if miss:
            messagebox.showwarning(APP_TITLE, "This card can't be baked yet. Missing: " + ", ".join(miss)); return
        if r.get("hold") and not self._ask(f"This card is on hold ({r['hold']}). Bake it anyway?"):
            return
        if art_missing(r):
            if bake_has_art(r):
                # Rebake rule: never bake an empty art well over a bake that shows art
                msg = ("This card's art is missing, and its bake on disk shows art. Card Studio won't replace it with an "
                       "empty art well.\n\nPick the art with Browse... first. Bake to review still works if you want a draft.")
                self.last_prompt = msg
                if not self.selftest: messagebox.showwarning(APP_TITLE, msg)
                return
            if not self._ask("This card's art is missing. Pick art with Browse... first, or bake it now with an empty dark art well?\n\nYes bakes it with the empty well."):
                return
        if self.out_root() is None: return
        if not self._check_art_changes([r], single=True): return
        self._run_bake([r], f"Baked {r.get('title')}")

    def _check_art_changes(self, rows, single=False):
        """Rebake rule: list the cards whose art changed since their last bake and ask first.
        Returns the rows to bake (all, or all but the changed ones), or None to cancel."""
        changes = [(r, why) for r in rows for why in [art_change(r)] if why]
        self.last_art_changes = [(r.get("id"), why) for r, why in changes]
        if not changes:
            return rows
        choice = self._art_change_dialog(changes, single)
        if choice == "all":
            return rows
        if choice == "skip" and not single:
            ids = {id(r) for r, _ in changes}
            rest = [r for r in rows if id(r) not in ids]
            if not rest:
                self.status.set("Nothing baked: every card in the list has changed art."); return None
            return rest
        self.status.set("Bake cancelled.")
        return None

    def _art_change_dialog(self, changes, single):
        """Before/after window: the last bake next to the art the card links to now.
        Returns "all", "skip" or None. In the self-test it answers "all" without showing."""
        if self.selftest:
            return "all"
        res = {"v": None}
        dlg = tk.Toplevel(self.root); self._art_dlg = dlg
        dlg.title("Art changed since the last bake"); dlg.configure(bg="#221a17"); dlg.transient(self.root)
        n = len(changes)
        ttk.Label(dlg, text=(f"{n} card(s) link to different art than their last bake shows. Check the before and after, then choose."
                             if not single else "This card links to different art than its last bake shows. Check the before and after."),
                  wraplength=640, justify="left").grid(row=0, column=0, columnspan=3, sticky="w", padx=10, pady=(10, 6))
        lb = tk.Listbox(dlg, width=46, height=min(14, max(4, n)), bg="#f3ead6", fg="#2a1c12", exportselection=False)
        for r, why in changes:
            lb.insert("end", f"{r.get('title') or r.get('id')}  ({why})")
        lb.grid(row=1, column=0, sticky="ns", padx=(10, 6))
        cols = []
        for c, head in ((1, "Last bake"), (2, "New art")):
            f = ttk.Frame(dlg); f.grid(row=1, column=c, sticky="n", padx=6)
            ttk.Label(f, text=head, style="Head.TLabel").pack(anchor="w")
            lab = tk.Label(f, bg="#140f0d", width=260, height=350); lab.pack()
            path = ttk.Label(f, text="", style="Dim.TLabel", wraplength=260); path.pack(anchor="w")
            cols.append((lab, path))
        dlg._photos = []
        def thumb(p, lab, plabel):
            lab.configure(image="", text="")
            try:
                im = Image.open(p).convert("RGB"); im.thumbnail((260, 350))
                ph = ImageTk.PhotoImage(im); dlg._photos.append(ph); lab.configure(image=ph, width=260, height=350)
            except Exception:
                lab.configure(text="(can't open)", fg="#eadfc8")
            plabel.configure(text=str(p))
        def show(_e=None):
            s = lb.curselection(); i = s[0] if s else 0
            r = changes[i][0]
            thumb(resolve_any(r.get("current_bake")), *cols[0])
            thumb(E.resolve(r.get("art")) if r.get("art") else "(no art)", *cols[1])
        lb.bind("<<ListboxSelect>>", show)
        bf = ttk.Frame(dlg); bf.grid(row=2, column=0, columnspan=3, sticky="e", padx=10, pady=10)
        def done(v): res["v"] = v; dlg.destroy()
        self._art_dlg_buttons = {}
        b = ttk.Button(bf, text="Bake anyway" if single else f"Bake all {n} anyway", command=lambda: done("all")); b.pack(side="left"); self._art_dlg_buttons["all"] = b
        if not single:
            b = ttk.Button(bf, text="Skip these, bake the rest", command=lambda: done("skip")); b.pack(side="left", padx=6); self._art_dlg_buttons["skip"] = b
        b = ttk.Button(bf, text="Cancel", command=lambda: done(None)); b.pack(side="left"); self._art_dlg_buttons["cancel"] = b
        dlg.protocol("WM_DELETE_WINDOW", lambda: done(None))
        lb.selection_set(0); show()
        dlg.grab_set()
        self.root.wait_window(dlg)
        self._art_dlg = None
        return res["v"]

    def review_one(self):
        """Bake this card as a draft into _REVIEW. The live bake and cards.json's bake record stay as they are."""
        if self.cur is None or self.busy: return
        if self.dirty and not self.save_card(quiet=True): return
        r = self.cur
        miss = missing_fields(r)
        if miss:
            messagebox.showwarning(APP_TITLE, "This card can't be baked yet. Missing: " + ", ".join(miss)); return
        if r.get("hold") and not self._ask(f"This card is on hold ({r['hold']}). Bake a review draft anyway?"):
            return
        if art_missing(r) and not self._ask("This card's art is missing. Bake the review draft with an empty dark art well?"):
            return
        self._run_bake([r], f"Review draft of {r.get('title')}", review_dir=self._review_dir(r.get("id") or "card"))

    def review_list(self):
        """Bake every ready card in the list as drafts into one new _REVIEW folder, with a contact sheet."""
        if self.busy: return
        if self.dirty and not self.save_card(quiet=True): return
        rows = self.filtered_rows()
        ready = [r for r in rows if not missing_fields(r) and not r.get("hold") and not art_missing(r)]
        if not ready:
            msg = "Nothing ready to bake in this list."
            self.last_prompt = msg
            if not self.selftest: messagebox.showinfo(APP_TITLE, msg)
            return
        name = self.deck_filter.get().replace(":", "").replace("/", "_").replace(" ", "_").lower()
        dest = self._review_dir(name)
        skipped = len(rows) - len(ready)
        if not self._ask(f"Bake {len(ready)} review drafts from '{self.deck_filter.get()}' into\n{dest}?\n\n"
                         "Live bakes and cards.json are not changed." + (f"\n\nSkipping {skipped} card(s) that need a spec, are on hold or have no art." if skipped else "")):
            return
        self._run_bake(ready, f"{len(ready)} review drafts", review_dir=dest)

    def _review_dir(self, name):
        """A new folder for each review bake, so a draft never replaces anything: _REVIEW/studio_<name>_<stamp>."""
        base = (self.out_root(ask=False) or (STUDIO / "exports")) / "_REVIEW"
        return base / f"studio_{E.safe_filename(str(name))}_{time.strftime('%Y%m%d_%H%M%S')}"

    def bake_deck(self, stale_only=False):
        if self.busy: return
        if self.dirty and not self.save_card(quiet=True): return
        rows = self.filtered_rows()
        if stale_only:
            rows = [r for r in rows if r.get("stale")]
            if not rows:
                msg = "No stale cards in this list. Nothing to bake."
                self.last_prompt = msg
                if not self.selftest: messagebox.showinfo(APP_TITLE, msg)
                return
        ready = [r for r in rows if not missing_fields(r) and not r.get("hold") and not art_missing(r)]
        skipped_hold = [r for r in rows if r.get("hold")]
        skipped_ns = [r for r in rows if missing_fields(r)]
        skipped_art = [r for r in rows if not missing_fields(r) and not r.get("hold") and art_missing(r)]
        self.last_deck_skips = dict(ready=len(ready), hold=len(skipped_hold), needs_spec=len(skipped_ns), art_missing=len(skipped_art))
        if not ready:
            msg = "Nothing ready to bake in this list."
            if skipped_art: msg += f"\n\n{len(skipped_art)} card(s) have no art on this computer. Pick art with Browse... and bake them one at a time, or pick art first."
            if self.selftest: self.last_prompt = msg
            else: messagebox.showinfo(APP_TITLE, msg)
            return
        if self.out_root() is None: return
        what = "stale cards" if stale_only else "cards"
        msg = f"Bake {len(ready)} {what} from '{self.deck_filter.get()}' into {self.out_root(ask=False)}?"
        if skipped_ns: msg += f"\n\nSkipping {len(skipped_ns)} card(s) that still need a spec."
        if skipped_art: msg += f"\nSkipping {len(skipped_art)} card(s) with ART MISSING."
        if skipped_hold: msg += f"\nSkipping {len(skipped_hold)} card(s) on hold: " + ", ".join(r.get('title') or r['id'] for r in skipped_hold)
        if not self._ask(msg): return
        ready = self._check_art_changes(ready)
        if not ready: return
        self._run_bake(ready, f"Baked {len(ready)} {what}")

    def _archive_root(self):
        """Where replaced bakes go: <output folder>/_older_versions (the studio's exports\\_older_versions by default)."""
        return (self.out_root(ask=False) or (STUDIO / "exports")) / "_older_versions"

    def _archive_old_bakes(self, r, dest, stamp):
        """Before a bake: move this card's older JPGs out of the way. Never deletes.
        Moves the file at the new destination, and the card's previous bake (current_bake) when it sits in
        the same folder under another name (the title changed). A previous bake in some other folder is
        left alone. Returns [(old path, archived path)] so a failed bake can put them back."""
        dest = Path(dest)
        olds = []
        if dest.is_file():
            olds.append(dest)
        prev = resolve_any(r.get("current_bake"))
        if prev is not None and Path(prev).is_file():
            prev = Path(prev).resolve()
            if prev.parent == dest.parent.resolve() and prev != dest.resolve() and prev.suffix.lower() in (".jpg", ".jpeg"):
                olds.append(prev)
        moved = []
        if not olds:
            return moved
        folder = self._archive_root() / f"{E.safe_filename(str(r.get('id') or 'card'))}_{stamp}"
        folder.mkdir(parents=True, exist_ok=True)
        for p in olds:
            to = folder / p.name
            n = 2
            while to.exists():
                to = folder / f"{p.stem}_{n}{p.suffix}"; n += 1
            shutil.move(str(p), str(to))
            moved.append((p, to))
        return moved

    def _run_bake(self, rows, done_msg, review_dir=None):
        """Bake rows in the background. review_dir: draft bakes go into that new folder, and nothing is
        moved, archived or recorded in cards.json (the live bake stays the approved one)."""
        self.busy = True
        self.prog.configure(maximum=len(rows), value=0)
        errors = []
        results = {}    # id -> (new current_bake, art it was baked with)
        made = []       # review drafts written
        archived = []   # (old path, archived path)
        jobs = [json.loads(json.dumps(r)) for r in rows]  # the worker bakes snapshots, never live rows
        def work():
            stamp = time.strftime("%Y%m%d_%H%M%S")
            for i, r in enumerate(jobs):
                moved = []
                try:
                    if review_dir is not None:
                        with RENDER_LOCK:
                            made.append(E.render(r, review_dir))
                    else:
                        out_dir = self.export_dir(r)
                        moved = self._archive_old_bakes(r, Path(out_dir) / E.out_name(r), stamp)
                        with RENDER_LOCK:
                            p = E.render(r, out_dir)
                        try: rel = Path(p).resolve().relative_to(STUDIO.resolve()).as_posix()
                        except ValueError: rel = Path(p).resolve().as_posix()
                        results[r.get("id")] = (rel, "" if art_missing(r) else (r.get("art") or ""))
                        archived.extend(moved)
                except Exception as ex:
                    log("bake " + r.get("id", "?") + " " + traceback.format_exc()); errors.append(f"{r.get('title') or r.get('id')}: {ex}")
                    for old, to in moved:  # the bake failed: put the old JPGs back where they were
                        try:
                            if not old.exists(): shutil.move(str(to), str(old))
                        except Exception:
                            log("bake restore " + traceback.format_exc())
                self.root.after(0, lambda i=i, r=r: (self.prog.configure(value=i + 1), self.status.set(f"Baking {i + 1}/{len(jobs)}: {r.get('title')}")))
            self.root.after(0, finish)
        def finish():
            self.busy = False
            self.last_bake_archived = list(archived)
            if review_dir is not None:
                self.last_review = (Path(review_dir), [Path(p) for p in made])
                sheet = ""
                if len(made) > 1:
                    try:
                        E.contact_sheet([Path(p) for p in made], Path(review_dir) / "_contact_sheet.jpg", cols=5); sheet = ", with a contact sheet"
                    except Exception:
                        log("review sheet " + traceback.format_exc())
                self.status.set(f"{done_msg}  ->  {review_dir}{sheet}" + (f"  ({len(errors)} errors, see studio_log.txt)" if errors else ""))
                if errors: messagebox.showerror(APP_TITLE, "Some cards failed:\n\n" + "\n".join(errors[:12]))
                return
            def mutate():  # on the card list as it is on disk (after a reload, if one was needed)
                for o in self.rows:
                    if o.get("id") in results:
                        bake, art = results[o["id"]]
                        o["current_bake"] = bake; o["stale"] = False
                        o["bake_art"] = {"bake": bake, "art": art}  # which art this bake shows (rebake rule)
            if results and not self._commit("record the new bakes in it", mutate):
                messagebox.showwarning(APP_TITLE, "The JPGs were baked, but cards.json was not updated with them, because it changed on disk "
                                       "and you chose not to reload. Press Reload cards.json, then bake again to record them.")
            self.refresh_list()
            if self.cur is not None: self.head_lbl.configure(text=f"{self.cur.get('title') or self.cur['id']}   [{badge(self.cur)}]")
            where = self.export_dir(rows[0]) if len(rows) == 1 else self.out_root(ask=False)
            self.status.set(done_msg + f"  ->  {where}" + (f"  ({len(archived)} older JPG(s) moved to _older_versions)" if archived else "")
                            + (f"  ({len(errors)} errors, see studio_log.txt)" if errors else ""))
            if errors: messagebox.showerror(APP_TITLE, "Some cards failed:\n\n" + "\n".join(errors[:12]))
        threading.Thread(target=work, daemon=True).start()

    def contact_sheet(self):
        base = self.out_root()
        if base is None: return
        rows = self.filtered_rows()
        paths = []
        for r in rows:
            p = self.export_dir(r) / E.out_name(E.normalize(r)) if r.get("title") else None
            if p is not None and p.is_file(): paths.append(p)
            else:
                q = resolve_any(r.get("current_bake"))
                if q: paths.append(q)
        if not paths:
            if self.selftest: self.last_prompt = "No bakes to put on a sheet yet."
            else: messagebox.showinfo(APP_TITLE, "No bakes to put on a sheet yet.")
            return
        name = E.safe_filename(self.deck_filter.get().replace(":", "").replace("/", "_").replace(" ", "_").lower())
        dest = base / "_contact_sheets" / f"{name}_{time.strftime('%Y%m%d_%H%M')}.jpg"
        E.contact_sheet(paths, dest, cols=5)
        self.status.set(f"Contact sheet with {len(paths)} cards  ->  {dest}")
        if not self.selftest: self._open(dest)
        return dest

    def _open(self, p):
        p = Path(p); p.mkdir(parents=True, exist_ok=True) if not p.suffix else None
        try: open_path(p)
        except Exception as ex: messagebox.showinfo(APP_TITLE, f"{p}\n\n{ex}")

    def on_close(self):
        if self.dirty and self.cur is not None:
            ans = messagebox.askyesnocancel(APP_TITLE, "Save your changes before closing?")
            if ans is None: return
            if ans and not self.save_card(quiet=True): return
        self.root.destroy()


def selftest_sandbox():
    """Bug B1 (2026-11-28): the self-test runs on temporary copies of cards.json, cards_RETIRED.json,
    studio_settings.json and blank_offsets.json, so it never writes the real ones (it used to write cards.json
    and then put its starting copy back, losing anything another tool saved meanwhile)."""
    global CARDS_JSON, RETIRED_JSON, SETTINGS_JSON
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="cardstudio_selftest_"))
    for src in (CARDS_JSON, RETIRED_JSON, SETTINGS_JSON):
        if src.exists(): shutil.copy2(src, tmp / src.name)
    bo = E.blank_offsets_path()
    if bo.exists(): shutil.copy2(bo, tmp / "blank_offsets.json")
    CARDS_JSON, RETIRED_JSON, SETTINGS_JSON = tmp / "cards.json", tmp / "cards_RETIRED.json", tmp / "studio_settings.json"
    E.blank_offsets_path = lambda: tmp / "blank_offsets.json"
    log("self-test sandbox " + str(tmp))
    return tmp


def main():
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    selftest = "--selftest" in sys.argv
    import socket
    guard = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        guard.bind(("127.0.0.1", 47651))
    except OSError:
        if not selftest:
            _r = tk.Tk(); _r.withdraw()
            messagebox.showinfo(APP_TITLE, "Card Studio is already open. Check the taskbar.\n\nTwo copies at once could overwrite each other's edits.")
            return
    if selftest:
        selftest_sandbox()
    root = tk.Tk()
    root._single_instance_guard = guard
    try:
        ico = STUDIO / "app" / "card_studio.ico"
        if ico.exists():
            if IS_WIN: root.iconbitmap(default=str(ico))
            else:  # .ico window icons are Windows-only; elsewhere hand Tk the picture
                root._icon = ImageTk.PhotoImage(Image.open(ico).convert("RGBA"))
                root.iconphoto(True, root._icon)
    except Exception:
        pass
    def report(exc, val, tb):
        log("".join(traceback.format_exception(exc, val, tb)))
        messagebox.showerror(APP_TITLE, f"Something went wrong:\n{val}\n\nDetails are in studio_log.txt")
    root.report_callback_exception = report
    app = Studio(root, selftest=selftest)
    subs = E.font_substitutes()
    if subs:
        log("card fonts swapped: " + "; ".join(f"{k} -> {v}" for k, v in subs.items()))
        if not selftest and not app.settings.get("font_notice_shown"):
            app.settings["font_notice_shown"] = True; save_settings(app.settings)
            root.after(600, lambda: messagebox.showinfo(APP_TITLE,
                "This computer doesn't have the Windows card fonts, so close substitutes are used:\n\n"
                + "\n".join(f"{k}  ->  {Path(v).name}" for k, v in subs.items())
                + "\n\nCards still bake, but the lettering won't match bakes made on Windows exactly. "
                "For an exact match, copy pala.ttf, palab.ttf and georgiab.ttf from C:\\Windows\\Fonts "
                "on a Windows PC into assets/fonts here (see README_LINUX.md)."))
    if selftest:
        from selftest import run
        root.after(500, lambda: run(app, sys.modules[__name__]))
    root.mainloop()


if __name__ == "__main__":
    main()

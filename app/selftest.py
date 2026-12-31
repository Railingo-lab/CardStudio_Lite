# -*- coding: utf-8 -*-
"""Automated smoke test: python app/card_studio.py --selftest (or "Card Studio.exe" --selftest).
Works on temporary copies of cards.json and the other data files (card_studio.selftest_sandbox), so the real
ones are never written. Works with or without card art."""
import json, os, shutil, tempfile, time, traceback
from pathlib import Path
CS = None


def run(app, mod):
    global CS
    CS = mod
    out = CS.STUDIO / "_selftest"; out.mkdir(exist_ok=True)
    exp = out / "exports"
    old_runs = out / "_older_runs" / time.strftime("%Y%m%d_%H%M%S")
    if exp.exists():  # bug B7: last run's test bakes are moved aside, never deleted
        old_runs.mkdir(parents=True, exist_ok=True)
        shutil.move(str(exp), str(old_runs / "exports"))
    original = CS.CARDS_JSON.read_bytes()
    settings_before = CS.SETTINGS_JSON.read_bytes() if CS.SETTINGS_JSON.exists() else None
    bo_path = CS.E.blank_offsets_path()  # Samuel 9-25: text-position blank level, restored at the end
    bo_before = bo_path.read_bytes() if bo_path.exists() else None
    def restore_bo():
        if bo_before is None:
            try: bo_path.unlink()
            except FileNotFoundError: pass
        else:
            bo_path.write_bytes(bo_before)
    report = []
    made = []  # files this test created inside the studio, removed at the end

    def shot(name):
        from PIL import ImageGrab
        app.root.attributes("-topmost", True); app.root.lift(); app.root.update(); time.sleep(0.4); app.root.update()
        x, y = app.root.winfo_rootx(), app.root.winfo_rooty()
        w, h = app.root.winfo_width(), app.root.winfo_height()
        ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(out / f"{name}.png")
        report.append(("shot " + name, [x, y, w, h]))

    def select(cid):
        app.deck_filter.set("All decks"); app.status_filter.set("All cards"); app.search.set("")
        app.refresh_list()
        for iid in app.tree.get_children():
            if app.rows[int(iid)]["id"] == cid:
                app.tree.selection_set(iid); app.tree.see(iid); app.root.update(); return True
        return False

    def row(cid):
        return next(r for r in app.rows if r["id"] == cid)

    def warn_text():
        return app.warn_txt.get("1.0", "end").strip()

    steps = []
    def step(delay):
        def deco(fn): steps.append((delay, fn)); return fn
        return deco

    @step(2500)
    def s1():
        import sys
        n_art = sum(CS.art_missing(r) for r in app.rows)
        report.append(("paths", str(CS.STUDIO), str(CS.E.ROOT), str(CS.E.FONTS), "frozen" if getattr(sys, "frozen", False) else "source"))
        report.append(("sandbox (bug B1): cards.json under test is a temporary copy", CS.CARDS_JSON.parent != CS.STUDIO, str(CS.CARDS_JSON)))
        report.append(("rows", len(app.rows), "art missing", n_art))
        # first-bake folder prompt: forget any saved folder, answer the picker with _selftest/exports
        app.settings.pop("output_dir", None)
        app.selftest_dir = str(exp)
        select("lilly_chr_09")

    @step(3500)
    def s2():
        shot("01_extra_crispy"); report.append(("preview lilly_chr_09", CS.badge(row("lilly_chr_09")), app.prev_lbl.cget("text"), warn_text()))
        select("bella_gag_10")

    @step(3500)
    def s3():
        shot("02_all_connected"); report.append(("bella_gag_10 warnings", warn_text()))
        select("met_adler")

    @step(2500)
    def s4():
        shot("03_met_adler_needs_spec"); report.append(("met_adler", CS.badge(row("met_adler")), app.prev_lbl.cget("text"), warn_text()))
        app.show_bake.set(True); app.schedule_preview(10)

    @step(2500)
    def s4b():
        report.append(("old-bake preview", app.prev_lbl.cget("text")))
        app.show_bake.set(False)
        select("equip_ger_kar98k")

    @step(3000)
    def s5():
        app.v["power"].set("13"); app.v["blood"].set("7")
        app.text_w.insert("end", " " + "Very long rules text that keeps going on and on. " * 14)

    @step(4000)
    def s6():
        shot("04_kar98k_edits"); report.append(("kar98k edited: rarity", app.v["rarity"].get(), warn_text()))
        app.revert()
        app.v["art_zoom"].set(1.4); app.v["art_dx"].set("-60")

    @step(3500)
    def s7():
        shot("05_kar98k_zoom"); report.append(("zoom", app.prev_lbl.cget("text")))
        app.revert()
        app.deck_filter.set("Grigori"); app.refresh_list()
        app.last_prompt = ""
        app.bake_deck()
        report.append(("bake deck grigori", getattr(app, "last_deck_skips", None), app.last_prompt))

    @step(9000)
    def s8():
        files = sorted(p.relative_to(exp).as_posix() for p in exp.rglob("*.jpg")) if exp.exists() else []
        report.append(("deck bake files", files, app.status.get()))
        d = app.contact_sheet(); report.append(("contact sheet", str(d), app.last_prompt if d is None else ""))
        # missing-art bake: engine must give a dark empty well, not crash
        r = dict(row("lilly_chr_09")); r["art"] = "art/__no_such_file__.png"
        with CS.RENDER_LOCK:
            im = CS.E.render_image(r); flag = CS.E.LAST_INFO.get("art_missing")
        exp.mkdir(parents=True, exist_ok=True); im.save(exp / "_empty_well_test.jpg", quality=92)
        report.append(("missing-art render", "ok", "art_missing flag", flag, list(im.size)))
        app.status_filter.set("Art missing"); app.deck_filter.set("All decks"); app.refresh_list()
        report.append(("art missing filter", app.count_lbl.cget("text")))
        app.status_filter.set("Needs spec"); app.refresh_list()
        shot("06_needs_spec_filter"); report.append(("needs spec filter count", app.count_lbl.cget("text")))

    @step(1500)
    def s9():
        # simulate Browse...: a test image from outside the studio folder
        from PIL import Image, ImageDraw
        tmp = Path(tempfile.gettempdir()) / "cardstudio_selftest_art.png"
        im = Image.new("RGB", (900, 1200))
        dr = ImageDraw.Draw(im)
        for y in range(1200):
            dr.line((0, y, 900, y), fill=(60 + y // 8, 40 + y // 12, 90))
        dr.ellipse((250, 300, 650, 700), fill=(214, 176, 74))
        im.save(tmp)
        imp = Path(CS.E.ROOT) / "art" / "_imported" / tmp.name
        existed = imp.exists()
        select("lilly_chr_09")
        app.v["art"].set(CS.rel_to_root(tmp))
        if not existed: made.append(imp)
        report.append(("picked art", app.v["art"].get()))
        app.bake_one()

    @step(6000)
    def s10():
        r = row("lilly_chr_09")
        dest = app.export_dir(r) / CS.E.out_name(CS.E.normalize(r))
        report.append(("bake one after pick", str(dest), dest.is_file(), dest.stat().st_size if dest.is_file() else 0,
                       "badge", CS.badge(r), "current_bake", r.get("current_bake"), app.status.get()))
        report.append(("settings file", CS.SETTINGS_JSON.read_text(encoding="utf-8") if CS.SETTINGS_JSON.exists() else None,
                       "folder prompts answered", getattr(app, "selftest_asked", 0)))
        shot("07_after_pick_and_bake")

    # ---- layout stability (Samuel 9-25: the message under the preview made the window jump)
    geo = {"samples": []}
    def layout():
        app.root.update_idletasks()
        return (app.root.winfo_width(), app.root.winfo_height(), app.canvas.winfo_width(), app.canvas.winfo_height(),
                app.prev_lbl.winfo_width(), app.prev_lbl.winfo_height(), app.warn_txt.winfo_width(), app.warn_txt.winfo_height())
    def sample(n=15):
        geo["samples"].append(layout())
        if n > 0: app.root.after(150, lambda: sample(n - 1))
    def counts():
        return (getattr(app, "renders", 0), getattr(app, "msg_writes", 0))
    def stable(label, start_counts, max_renders):
        ss = geo["samples"]; distinct = sorted(set(ss))
        r0, m0 = start_counts; r1, m1 = counts()
        ok = len(distinct) == 1 and (r1 - r0) <= max_renders
        report.append(("layout " + label, "STILL" if ok else "MOVED", "distinct layouts", len(distinct),
                       "renders", r1 - r0, "message rewrites", m1 - m0, "msg", app.prev_lbl.cget("text")))
        geo["samples"] = []

    @step(1500)
    def j1():
        app.dirty = False
        app.status_filter.set("All cards"); app.deck_filter.set("All decks"); app.refresh_list()
        app.new_card()
        geo["base"] = layout()

    @step(2500)
    def j2():
        # idle on a New card with no art: must render once and then sit still
        geo["c"] = counts(); geo["samples"] = []; sample()

    @step(3000)
    def j3():
        stable("new card idle (no art)", geo["c"], 0)
        shot("08_new_card_no_art")
        geo["c"] = counts()
        app.v["title"].set("JITTER TEST"); app.v["type"].set("PSYCHIC"); app.v["power"].set("4"); app.v["blood"].set("2")
        app.text_w.insert("end", "Deploy. Test text for the layout check."); app.flavor_w.insert("end", "Stay still.")
        app.root.after(1200, lambda: (geo.__setitem__("c2", counts()), sample()))

    @step(4500)
    def j4():
        stable("after typing, idle", geo["c2"], 0)
        report.append(("renders while typing", counts()[0] - geo["c"][0]))
        app.save_card(quiet=True)
        app.duplicate()
        app.root.after(1500, lambda: (geo.__setitem__("c", counts()), sample()))

    @step(4500)
    def j5():
        stable("duplicate idle (no art)", geo["c"], 0)
        app.dirty = False
        select("lilly_chr_01")
        app.root.after(2500, lambda: (geo.__setitem__("c", counts()), sample()))

    @step(5500)
    def j6():
        stable("card with art idle", geo["c"], 0)
        app.dirty = False
        select(next(r["id"] for r in app.rows if r["id"].startswith("lilly_new_")))
        app.root.after(2500, lambda: (geo.__setitem__("c", counts()), sample()))

    @step(5500)
    def j7():
        stable("back to no-art card idle", geo["c"], 0)
        tmp = Path(tempfile.gettempdir()) / "cardstudio_selftest_art.png"
        app.v["art"].set(CS.rel_to_root(tmp))  # simulate Browse...
        app.root.after(2500, lambda: (geo.__setitem__("c", counts()), sample()))

    @step(5500)
    def j8():
        stable("after Browse idle", geo["c"], 0)
        report.append(("layout same as at start", layout() == geo["base"], geo["base"], layout()))
        shot("09_after_browse")
        app.dirty = False

    # ---- text position (Samuel 9-25)
    tp = {}
    def tp_centre_miss(e):
        """(dx, dy) between the area centre and the ink centre after a fresh render of the form."""
        with CS.RENDER_LOCK:
            CS.E.render_image(app.form_row()); info = dict(CS.E.LAST_INFO)
        b, k = info.get("boxes", {}).get(e), info.get("ink", {}).get(e)
        if not b or not k: return None
        return ((b[0] + b[2]) / 2 - (k[0] + k[2]) / 2, (b[1] + b[3]) / 2 - (k[1] + k[3]) / 2)

    @step(1500)
    def tp1():
        app.dirty = False
        cid = next((r["id"] for r in app.rows if r.get("status") == "ok" and not CS.art_missing(r) and not CS.missing_fields(r)
                    and not r.get("text_offsets")), None)
        tp["cid"] = cid
        report.append(("tp card", cid))
        if not cid: return
        select(cid)
        app.tp_elem.set("Title"); app.tp_level.set("card"); app._tp_changed(); app.tp_step.set(2)
        app.tp_nudge(1, 0); app.tp_nudge(1, 0)
        got = app.form_row().get("text_offsets", {}).get("title")
        report.append(("tp nudge title ▶▶ step 2", "OK" if got == [4, 0] else "FAIL", got, "readout", app.tp_read.get(), "dirty", app.dirty))
        app.tp_reset()
        report.append(("tp reset", "OK" if "text_offsets" not in app.form_row() else "FAIL", app.form_row().get("text_offsets")))
        app.tp_elem.set("Blood drops"); app._tp_changed()
        report.append(("tp blood: center ↔ / both disabled, ↕ enabled", app.tp_btn_h.instate(["disabled"]), app.tp_btn_b.instate(["disabled"]), not app.tp_btn_v.instate(["disabled"])))
        app.tp_elem.set("Title"); app._tp_changed()
        app.tp_center("both")
        report.append(("tp center both title", app.form_row().get("text_offsets", {}).get("title"), app.status.get()))

    @step(3500)
    def tp2():
        if not tp.get("cid"): return
        miss = tp_centre_miss("title")
        good = miss is not None and abs(miss[0]) <= 1 and abs(miss[1]) <= 1
        report.append(("tp title centred after re-render (|miss| <= 1 px)", "OK" if good else "FAIL", miss))
        report.append(("tp outline on canvas", len(app.canvas.find_withtag("outline")), "items (expect 2: area + ink)"))
        shot("10_text_position_outline")
        app.tp_elem.set("Description"); app._tp_changed()
        app._tp_set("card", "desc", 0, 400)

    @step(3500)
    def tp3():
        if not tp.get("cid"): return
        w = warn_text()
        report.append(("tp desc [0,400] cut-off warning", "OK" if "cut off" in w else "FAIL", w))
        app.revert(); app.dirty = False
        # blank level: nudge ▼ once on this card's family, check file + STALE, then put everything back
        fam = app._tp_family(); tp["fam"] = fam
        tp["stale"] = {id(r): r.get("stale") for r in app.rows}
        prior = CS.E.blank_offsets_for(fam).get("title", (0, 0))
        app.tp_elem.set("Title"); app.tp_level.set("blank"); app._tp_changed(); app.tp_step.set(2)
        app.tp_nudge(0, 1)
        got = CS.E.load_blank_offsets()["blanks"].get(fam, {}).get("title")
        fam_rows = [r for r in app.rows if CS.E.blank_family(CS.E.normalize(r)) == fam]
        report.append(("tp blank ▼ on " + str(fam), "OK" if got == [prior[0], prior[1] + 2] else "FAIL", got,
                       "family rows", len(fam_rows), "all stale", all(r.get("stale") for r in fam_rows),
                       "form dirty (must be False)", app.dirty, "status", app.status.get()))

    @step(3000)
    def tp4():
        if not tp.get("cid"): return
        report.append(("tp outline after blank nudge", len(app.canvas.find_withtag("outline"))))
        restore_bo()
        for r in app.rows:
            if id(r) in tp["stale"]:
                if tp["stale"][id(r)] is None: r.pop("stale", None)
                else: r["stale"] = tp["stale"][id(r)]
        app.write_json(); app.refresh_list()
        app.tp_level.set("card"); app.tp_elem.set(""); app._tp_changed(); app.schedule_preview(10)
        report.append(("tp blank offsets restored", (bo_path.read_bytes() if bo_path.exists() else None) == bo_before))
        app.dirty = False

    # ---- Video window (2026-12-31): a 12-frame loop, so the check stays short
    vid = {}
    @step(1500)
    def vid1():
        app.dirty = False
        cid = next((r["id"] for r in app.rows if r.get("status") == "ok" and not r.get("hold") and not CS.art_missing(r) and not CS.missing_fields(r)), None)
        if not cid: report.append(("video", "SKIPPED: no card with art")); return
        select(cid); vid["before"] = CS.CARDS_JSON.read_bytes()
        app.open_video(); w = vid["w"] = app.video_win
        import claws_video as V
        report.append(("video: ffmpeg", V.find_ffmpeg()))
        V.BUILTIN_N = 12; w.v["source"].set("builtin"); w.sheen_on.set(True); w._changed(); w.export()

    def vid_wait(tries=60):
        w = vid.get("w")
        if w is not None and w.job is not None and tries: app.root.after(1000, lambda: vid_wait(tries - 1)); return
        vid["waited"] = 60 - tries
        if w is None: return
        import claws_video as V
        p = w.last_export
        report.append(("video export", "OK" if p and p.is_file() and V.probe(p)[:2] == (1216, 1632) else "FAIL", str(p), "error", w.last_error))
        w.close()
        saved = json.loads(CS.VIDEO_JSON.read_text(encoding="utf-8")) if CS.VIDEO_JSON.exists() else {}
        report.append(("video settings kept, cards.json untouched", "OK" if saved and CS.CARDS_JSON.read_bytes() == vid["before"] else "FAIL", saved))

    @step(500)
    def vid2(): vid_wait()

    @step(45000)
    def s11():
        CS.CARDS_JSON.write_bytes(original)
        restore_bo()
        if settings_before is None:
            try: CS.SETTINGS_JSON.unlink()
            except FileNotFoundError: pass
        else:
            CS.SETTINGS_JSON.write_bytes(settings_before)
        for f in made:  # bug B7: the test picture this run imported is moved out of assets, not deleted
            try:
                old_runs.mkdir(parents=True, exist_ok=True)
                shutil.move(str(f), str(old_runs / f.name))
            except Exception: pass
        report.append(("restored", CS.CARDS_JSON.read_bytes() == original, "blank_offsets.json restored",
                       (bo_path.read_bytes() if bo_path.exists() else None) == bo_before))
        (out / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
        app.dirty = False
        app.root.attributes("-topmost", False)
        app.root.destroy()

    def chain(i=0):
        if i >= len(steps): return
        delay, fn = steps[i]
        def go():
            if app.busy:  # bug B2: wait for a bake to finish before the next step
                app.root.after(300, go); return
            try: fn()
            except Exception:
                report.append(("ERROR", steps[i][1].__name__, traceback.format_exc()))
                (out / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
                CS.CARDS_JSON.write_bytes(original)
                restore_bo()
            chain(i + 1)
        app.root.after(delay, go)
    chain()

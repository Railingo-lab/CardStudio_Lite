# -*- coding: utf-8 -*-
"""Export looping videos for several cards at once, exactly as Card Studio's Video window does (same code, same folders).
    python tools/export_card_videos.py --rarity blood --sheen 0            every Blood card whose blank is animated
    python tools/export_card_videos.py --ids my_card_01,my_card_02     only these cards
    add --check to list the cards and their animated blanks without exporting
Videos go to <output folder>/_VIDEO/<character>/. An earlier video of the same card moves to _older_versions. cards.json is only read."""
import argparse, json, os, shutil, sys, time
from pathlib import Path
CS = Path(__file__).resolve().parents[1]
os.environ.setdefault("CLAWS_ROOT", str(CS / "assets")); sys.path[:0] = [str(CS / "engine"), str(CS / "app")]
import claws_engine as E, claws_video as V
import video_window as VW

p = argparse.ArgumentParser(); p.add_argument("--ids", default=""); p.add_argument("--rarity", default=""); p.add_argument("--sheen", type=float); p.add_argument("--check", action="store_true")
a = p.parse_args(); ids = [x for x in a.ids.split(",") if x]
if not ids and not a.rarity: p.error("give --ids or --rarity")
rows = [r for r in json.loads((CS / "cards.json").read_text(encoding="utf-8"))["cards"]
        if (r["id"] in ids if ids else str(r.get("rarity", "")).lower() == a.rarity.lower())]
out = Path(json.loads((CS / "studio_settings.json").read_text(encoding="utf-8")).get("output_dir") or CS / "exports")
bad = [f"{i}: no such card" for i in ids if i not in {r["id"] for r in rows}]
for r in rows:
    b = V.blank_video(r); art = r.get("art") and E.resolve(r["art"]).is_file()
    why = "on hold" if r.get("hold") else "art missing" if not art else "blank has no animated version: " + Path(E.blank_for(E.normalize(dict(r)))).name if b is None else ""
    if why: bad.append(f"{r['id']}: {why}")
    if a.check or why: print(r["id"], "|", b.name if b else "-", "|", why or "ready"); continue
    t = time.time(); st = dict(V.default_settings(r), source="blank")
    if a.sheen is not None: st["sheen"] = a.sheen
    vc = V.VideoCard(E.render_image(dict(r)), r, st)
    try:
        dest = out / "_VIDEO" / E.safe_filename(str(r.get("group") or "misc")) / V.out_name(r); part = V.export(vc, dest)
    finally: vc.close()
    if dest.exists():
        d = out / "_older_versions" / f"{E.safe_filename(r['id'])}_{time.strftime('%Y%m%d_%H%M%S')}"; d.mkdir(parents=True, exist_ok=True); shutil.move(str(dest), str(d / dest.name))
    os.replace(part, dest); VW.save_for(CS / "card_videos.json", r["id"], st)
    print(f"{r['id']} | {b.name} | loop {'ok' if vc.loops else 'NOT SEAMLESS, end melted into start'} | {vc.n} frames | {time.time() - t:.0f}s | {dest}", flush=True)
print(f"{len(rows)} cards, {len(bad)} problems"); print("\n".join(bad)); sys.exit(1 if bad else 0)

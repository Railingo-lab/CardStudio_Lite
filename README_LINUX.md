# Claws Card Studio on Linux

This is the `CardStudio_Linux` branch. It's the same Card Studio as on Windows. The Windows program in the
`Card Studio` folder (`Card Studio.exe`) doesn't run on Linux, so on Linux the studio runs straight from its
Python source in `app/` and `engine/`. Everything else works the same: `cards.json`, the bakes and the
settings file.

## 1. Install what it needs (once)

Card Studio needs Python 3 with Tkinter (the window toolkit), Pillow and numpy.

| System | Command |
|---|---|
| Ubuntu, Debian, Mint, Pop!_OS | `sudo apt install python3 python3-tk python3-pil python3-pil.imagetk python3-numpy` |
| Fedora | `sudo dnf install python3 python3-tkinter python3-pillow python3-pillow-tk python3-numpy` |
| Arch, Manjaro | `sudo pacman -S python tk python-pillow python-numpy` |

If you'd rather use pip, Tkinter still has to come from the system (the `python3-tk` line above). Then:
`python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`, and start the studio with
`PYTHON=.venv/bin/python ./start_card_studio.sh`.

## 2. Start it

From a terminal in this folder:

```
./start_card_studio.sh
```

If it says "Permission denied", run `chmod +x start_card_studio.sh` once and try again. If something is
missing, the script tells you what to install.

## 3. The card fonts (read this if your bakes must match Windows)

The cards are lettered in three Windows fonts: Palatino Linotype (`pala.ttf`, `palab.ttf`) and Georgia Bold
(`georgiab.ttf`). Linux doesn't come with them.

- **For bakes that match Windows exactly:** copy `pala.ttf`, `palab.ttf` and `georgiab.ttf` from
  `C:\Windows\Fonts` on a Windows PC into `assets/fonts/` here. Card Studio uses them first. (They're
  Microsoft's fonts, so they can't be included in this public repo.)
- **Without them,** Card Studio picks the closest free fonts it can find: URW P052 or TeX Gyre Pagella for
  Palatino, and Gelasio for Georgia (DejaVu Serif if none of those are installed). Cards still bake, but the
  lettering is slightly different from the Windows bakes. The first time this happens, Card Studio tells you
  which fonts it swapped. `studio_log.txt` also records it every time.
  On Ubuntu/Debian, `sudo apt install fonts-urw-base35 fonts-texgyre` makes sure the close matches are there.

## What's different from Windows

- No `.exe`. The launcher is `start_card_studio.sh` instead of `Start Card Studio.bat`.
- "Open exports" and the contact sheet open in your file manager or image viewer through `xdg-open`.
- The window uses whichever of Noto Sans, Ubuntu, Cantarell or DejaVu Sans is installed instead of
  Segoe UI. This only affects the editor window, not the baked cards.
- `cards.json` is still saved with Windows line endings, so a file saved on Linux and one saved on Windows
  are identical byte for byte.
- Only one copy can be open at a time, the same as on Windows.

## Self-test

`./start_card_studio.sh --selftest` runs the built-in self-test on temporary copies of the card files.
It never writes the real `cards.json`.

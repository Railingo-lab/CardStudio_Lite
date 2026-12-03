#!/usr/bin/env bash
# Claws Card Studio launcher for Linux (and macOS). Runs app/card_studio.py with the system Python.
# The "Card Studio" folder holds the Windows program; it isn't used here.
cd "$(dirname "$(readlink -f "$0" 2>/dev/null || echo "$0")")" || exit 1
PY="${PYTHON:-python3}"
if ! command -v "$PY" >/dev/null 2>&1; then
  echo "Card Studio needs Python 3. On Ubuntu/Debian: sudo apt install python3"
  exit 1
fi
if ! "$PY" -c "import tkinter, numpy; from PIL import Image, ImageTk" 2>/dev/null; then
  echo "Card Studio needs Tkinter, Pillow (with ImageTk) and numpy for $PY."
  echo "  Ubuntu/Debian: sudo apt install python3-tk python3-pil python3-pil.imagetk python3-numpy"
  echo "  Fedora:        sudo dnf install python3-tkinter python3-pillow python3-pillow-tk python3-numpy"
  echo "  Arch:          sudo pacman -S tk python-pillow python-numpy"
  echo "See README_LINUX.md for the details."
  exit 1
fi
exec "$PY" app/card_studio.py "$@"

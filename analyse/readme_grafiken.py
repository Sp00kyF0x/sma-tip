"""
readme_grafiken.py - Erzeugt die Band-Grafiken der README neu und legt sie unter docs/img/ ab.

Führt nacheinander aus (ohne dass Einstellungen in den Skripten geändert werden müssen):
  1. plateau_band.py, reine SMA-Strategie, Modell "usd" (ab 1993), ohne Steuern
       -> docs/img/band_plateau.png, docs/img/band_stabilitaet.png
  2. plateau_band.py, Hybrid SMA-TIP, Modell "backtest" (ab Dez. 2004), mit Steuern (Gegenprobe)
       -> docs/img/band_hybrid.png
  3. ereignisse_band.py, reine SMA-Strategie, Modell "usd", ohne Steuern, Schritt 0,05
       -> docs/img/band_ereignisse.png, docs/img/band_ereignis_raster.png

Die vollständigen Ausgaben (Text, CSV, Grafiken) bleiben wie gewohnt unter ergebnisse/plateau_band/ und
ergebnisse/ereignisse_band/. Zum Abgleich der Zahlen im README-Text dienen die dort abgelegten *_ergebnisse.txt;
das Skript nennt sie am Ende.

Aufruf:   python analyse/readme_grafiken.py   (aus dem Hauptverzeichnis)
Laufzeit: einige Minuten je Lauf.
"""

from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "analyse"))

import backtest as bt                                   # noqa: E402
import plateau_band as pb                               # noqa: E402

IMG_DIR = ROOT / "docs" / "img"


def newest(directory: Path, pattern: str, since: float) -> Path:
    """Jüngste Datei zu `pattern`, die in diesem Lauf entstanden ist."""
    hits = [p for p in directory.glob(pattern) if p.stat().st_mtime >= since - 1]
    if not hits:
        raise SystemExit(f"Keine neue Datei {pattern} in {directory} gefunden.")
    return max(hits, key=lambda p: p.stat().st_mtime)


def copy(src: Path, name: str, copied: list) -> None:
    dst = IMG_DIR / name
    shutil.copyfile(src, dst)
    copied.append((src.name, dst))


def run_plateau(mode: str, model: str, taxes: bool, images: dict, copied: list, texts: list) -> None:
    pb.MODE, pb.MODEL, pb.APPLY_TAXES = mode, model, taxes
    pb.EVAL_RANGE = (None, None)
    pb.STEP = 0.1
    pb.MARK_CELLS = ()
    label = f"{mode}, Modell {model}, {'mit' if taxes else 'ohne'} Steuern"
    print("\n" + "#" * 100 + f"\n# plateau_band.py: {label}\n" + "#" * 100)
    t0 = time.time()
    pb.main()
    tax_tag = "mitSteuern" if taxes else "ohneSteuern"
    stem = f"plateau_band_{mode}_{model}_*_{tax_tag}_*"
    for suffix, name in images.items():
        copy(newest(pb.OUTPUT_DIR, f"{stem}{suffix}", t0), name, copied)
    texts.append(newest(pb.OUTPUT_DIR, f"{stem}_ergebnisse.txt", t0))


def main() -> None:
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    copied: list = []
    texts: list = []
    run_plateau("sma", "usd", False, {"_1_rendite.png": "band_plateau.png",
                                      "_2_stabilitaet.png": "band_stabilitaet.png"}, copied, texts)
    run_plateau("hybrid", "backtest", True, {"_1_rendite.png": "band_hybrid.png"}, copied, texts)

    # ereignisse_band.py stellt beim Import plateau_band selbst auf reine SMA ohne Steuern, Schritt 0,05 um.
    import ereignisse_band as eb
    print("\n" + "#" * 100 + "\n# ereignisse_band.py: reine SMA, Modell usd, ohne Steuern\n" + "#" * 100)
    t0 = time.time()
    eb.main()
    copy(newest(eb.OUTPUT_DIR, "ereignisse_band_*_1_fokus.png", t0), "band_ereignisse.png", copied)
    copy(newest(eb.OUTPUT_DIR, "ereignisse_band_*_2_raster.png", t0), "band_ereignis_raster.png", copied)
    texts.append(newest(eb.OUTPUT_DIR, "ereignisse_band_*_ergebnisse.txt", t0))

    print("\n" + "=" * 100 + "\nREADME-Grafiken aktualisiert:")
    for src, dst in copied:
        print(f"  {dst.relative_to(ROOT)}   <- {src}")
    print("\nErgebnistexte zum Abgleich der Zahlen im README:")
    for t in texts:
        print(f"  {t.relative_to(ROOT)}")


if __name__ == "__main__":
    try:
        main()
    except bt.FredUnavailableError as err:
        print(f"\nFehler: {err}")
    if sys.stdin.isatty():
        input("\nEnter zum Beenden drücken...")

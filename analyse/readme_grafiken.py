"""
readme_grafiken.py - Erzeugt alle Grafiken der README neu (außer der Kalibrierung) und legt sie unter docs/img/ ab.

Führt nacheinander aus (ohne dass Einstellungen in den Skripten geändert werden müssen):
  Band (BAND_GRAFIKEN = True):
    1. plateau_band.py, reine SMA-Strategie, Modell "usd" (ab 1993), ohne Steuern   -> band_plateau.png
    2. plateau_band.py, Hybrid SMA-TIP, Modell "backtest", mit Steuern (Gegenprobe)  -> band_hybrid.png
    3. ereignisse_band.py, reine SMA-Strategie, ohne Steuern, Schritt 0,05
         -> band_ereignisse.png, band_ereignis_raster.png
  Backtest (BACKTEST_GRAFIKEN = True):
    4. backtest.py mit Steuern   -> vergleich_2x.png, vergleich_1x.png
    5. backtest.py ohne Steuern
    6. aus beiden Ergebnistexten  -> steuerwirkung.png (CAGR vor und nach Steuern je Strategie)

Die vollständigen Ausgaben (Text, CSV, Grafiken) bleiben wie gewohnt unter ergebnisse/. Zum Abgleich der Zahlen im
README-Text dienen die dort abgelegten Ergebnistexte; das Skript nennt sie am Ende. Die Steuerschalter in
backtest.py werden nur für den Lauf umgestellt und danach zurückgesetzt.

Die Kalibrierungsgrafik (kalibrierung_verhaeltnis.png) entsteht weiterhin mit analyse/kalibrierung_hebel.py.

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
from backtest import plt                                # noqa: E402

IMG_DIR = ROOT / "docs" / "img"

BAND_GRAFIKEN = True        # Schritte 1-3 (dauern am längsten)
BACKTEST_GRAFIKEN = True    # Schritte 4-6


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


def banner(text: str) -> None:
    print("\n" + "#" * 100 + f"\n# {text}\n" + "#" * 100)


# ----------------------------------------------------------------------
# Band
# ----------------------------------------------------------------------
def run_plateau(mode: str, model: str, taxes: bool, images: dict, copied: list, texts: list) -> None:
    pb.MODE, pb.MODEL, pb.APPLY_TAXES = mode, model, taxes
    pb.EVAL_RANGE = (None, None)
    pb.STEP = 0.1
    pb.MARK_CELLS = ()
    banner(f"plateau_band.py: {mode}, Modell {model}, {'mit' if taxes else 'ohne'} Steuern")
    t0 = time.time()
    pb.main()
    tax_tag = "mitSteuern" if taxes else "ohneSteuern"
    stem = f"plateau_band_{mode}_{model}_*_{tax_tag}_*"
    for suffix, name in images.items():
        copy(newest(pb.OUTPUT_DIR, f"{stem}{suffix}", t0), name, copied)
    texts.append(newest(pb.OUTPUT_DIR, f"{stem}_ergebnisse.txt", t0))


def run_band(copied: list, texts: list) -> None:
    run_plateau("sma", "usd", False, {"_1_rendite.png": "band_plateau.png"}, copied, texts)
    run_plateau("hybrid", "backtest", True, {"_1_rendite.png": "band_hybrid.png"}, copied, texts)

    # ereignisse_band.py stellt beim Import plateau_band selbst auf reine SMA ohne Steuern, Schritt 0,05 um.
    import ereignisse_band as eb
    banner("ereignisse_band.py: reine SMA, Modell usd, ohne Steuern")
    t0 = time.time()
    eb.main()
    copy(newest(eb.OUTPUT_DIR, "ereignisse_band_*_1_fokus.png", t0), "band_ereignisse.png", copied)
    copy(newest(eb.OUTPUT_DIR, "ereignisse_band_*_2_raster.png", t0), "band_ereignis_raster.png", copied)
    texts.append(newest(eb.OUTPUT_DIR, "ereignisse_band_*_ergebnisse.txt", t0))


# ----------------------------------------------------------------------
# Backtest und Steuerwirkung
# ----------------------------------------------------------------------
STRATEGIES = ("SMA-TIP", "TIP", "SMA", "B&H")


def run_backtest(taxes: bool) -> float:
    banner(f"backtest.py: {'mit' if taxes else 'ohne'} Steuern")
    old = (bt.APPLY_CAPITAL_GAINS_TAX, bt.APPLY_VORABPAUSCHALE)
    bt.APPLY_CAPITAL_GAINS_TAX = bt.APPLY_VORABPAUSCHALE = taxes
    t0 = time.time()
    try:
        bt.main()
    finally:
        bt.APPLY_CAPITAL_GAINS_TAX, bt.APPLY_VORABPAUSCHALE = old
    return t0


def read_summary(path: Path) -> dict:
    """CAGR (in %), Wechsel pro Jahr und Zeitraum je Hebel und Strategie aus der Kennzahlen-Tabelle."""
    out: dict = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        tok = line.split()
        if len(tok) > 6 and tok[0] in ("1x", "2x") and tok[1] in STRATEGIES and tok[5].endswith("%"):
            out[(tok[0], tok[1])] = {"cagr": float(tok[5].rstrip("%")), "wechsel": float(tok[-1]),
                                     "start": tok[2][:4], "end": tok[3][:4]}
    missing = [(lev, s) for lev in ("2x", "1x") for s in STRATEGIES if (lev, s) not in out]
    if missing:
        raise SystemExit(f"In {path} fehlen Kennzahlen für {missing}.")
    return out


def de(x: float, digits: int = 1) -> str:
    return f"{x:.{digits}f}".replace(".", ",")


def plot_steuerwirkung(before: dict, after: dict, dst: Path) -> None:
    """Balken je Strategie: CAGR vor und nach Steuern, darüber der Verlust in PP."""
    bg, grid, axis, txt, muted = "#FCFCFB", "#E8E7E3", "#C3C2BE", "#1A1A1A", "#555555"
    light, dark = "#86B6EF", "#1C5CAB"
    with plt.rc_context({"font.family": ["Inter", "Segoe UI", "DejaVu Sans"], "font.size": 13}):
        fig, axs = plt.subplots(1, 2, figsize=(16.5, 6.9), dpi=100, sharey=True, facecolor=bg)
        top = max(v["cagr"] for v in before.values())
        ymax = 5 * (int(top // 5) + 1)
        w = 0.38
        for ax, lev in zip(axs, ("2x", "1x")):
            vor = [before[(lev, s)]["cagr"] for s in STRATEGIES]
            nach = [after[(lev, s)]["cagr"] for s in STRATEGIES]
            x = range(len(STRATEGIES))
            ax.set_facecolor(bg)
            ax.bar([i - w / 2 - 0.005 for i in x], vor, w, color=light, label="vor Steuern")
            ax.bar([i + w / 2 + 0.005 for i in x], nach, w, color=dark, label="nach Steuern")
            for i in x:
                ax.text(i, max(vor[i], nach[i]) + ymax * 0.053, f"−{de(abs(nach[i] - vor[i]))} PP",
                        ha="center", fontweight="bold", color=txt, fontsize=13.5)
            labels = []
            for s in STRATEGIES:
                wj = after[(lev, s)]["wechsel"]
                labels.append(f"{s}\n({de(wj)}/Jahr)" if wj > 0 else f"{s}\n(keine)")
            ax.set_xticks(list(x), labels, color=muted)
            ax.set_ylim(0, ymax + 0.5)
            ax.set_yticks(range(0, ymax + 1, 5))
            ax.yaxis.grid(True, color=grid, lw=1)
            ax.set_axisbelow(True)
            for side in ("top", "right", "left"):
                ax.spines[side].set_visible(False)
            ax.spines["bottom"].set_color(axis)
            ax.tick_params(length=0, colors=muted)
            ax.set_title(lev, loc="left", fontweight="bold", fontsize=17, color=txt)
        axs[0].set_yticklabels([f"{v} %" for v in range(0, ymax + 1, 5)])
        axs[0].set_ylabel("CAGR p. a.", color=muted)
        axs[1].legend(frameon=False, loc="upper right", fontsize=14)
        first = next(iter(after.values()))
        fig.suptitle(f"CAGR vor und nach deutschen Steuern, {first['start']}–{first['end']}\n"
                     "Zahl über den Balken = Verlust durch Steuern, in Klammern = Wechsel pro Jahr "
                     "(Risk-Asset ↔ Tagesgeld)", fontsize=15, color=txt)
        fig.tight_layout(rect=(0, 0, 1, 0.97))
        fig.subplots_adjust(wspace=0.03)
        fig.savefig(dst, facecolor=bg)
        plt.close(fig)


def run_backtests(copied: list, texts: list) -> None:
    t0 = run_backtest(True)
    copy(newest(bt.OUTPUT_DIR, "01_vergleich_2x_mitSteuern.png", t0), "vergleich_2x.png", copied)
    copy(newest(bt.OUTPUT_DIR, "02_vergleich_1x_mitSteuern.png", t0), "vergleich_1x.png", copied)
    after = newest(bt.OUTPUT_DIR, "backtest_ergebnis_mitSteuern.txt", t0)

    t0 = run_backtest(False)
    before = newest(bt.OUTPUT_DIR, "backtest_ergebnis_ohneSteuern.txt", t0)
    texts += [after, before]

    dst = IMG_DIR / "steuerwirkung.png"
    plot_steuerwirkung(read_summary(before), read_summary(after), dst)
    copied.append((f"{after.name} + {before.name}", dst))


def main() -> None:
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    copied: list = []
    texts: list = []
    if BAND_GRAFIKEN:
        run_band(copied, texts)
    if BACKTEST_GRAFIKEN:
        run_backtests(copied, texts)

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

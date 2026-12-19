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
    7. backtest.py mit Steuern, 2x mit Hebel in USD (Sensitivität, wie DBPG.DE) -> ergebnisse/backtest_usd/
    8. aus den drei Ergebnistexten -> ergebnisse/readme/readme_zahlen.md: alle Zahlen für den README-Text
       (Übersichtstabelle als fertiges Markdown, Jahresdifferenzen, Sensitivität Hebel in USD)

Die vollständigen Ausgaben (Text, CSV, Grafiken) bleiben wie gewohnt unter ergebnisse/. Die Steuerschalter, die
Hebelwährung und der Ausgabeordner in backtest.py werden nur für den jeweiligen Lauf umgestellt und danach
zurückgesetzt - in den Skripten muss nichts von Hand geändert werden.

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
BACKTEST_GRAFIKEN = True    # Schritte 4-6 und 8
USD_SENSITIVITAET = True    # Schritt 7 (nur zusammen mit BACKTEST_GRAFIKEN)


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


def run_backtest(taxes: bool, lever_currency: str | None = None) -> float:
    """Ein Lauf von backtest.py. `lever_currency` ("EUR"/"USD") stellt die Hebelwährung des 2x-Assets nur für diesen
    Lauf um (Kosten und Zinsreihe aus bt.LEVER_PARAMS) und schreibt in ergebnisse/backtest_<währung>/, damit die
    Ergebnisse des Hauptfalls nicht überschrieben werden."""
    from copy import deepcopy
    from lib.pfade import results_dir
    label = f"{'mit' if taxes else 'ohne'} Steuern" + (f", Hebel in {lever_currency}" if lever_currency else "")
    banner(f"backtest.py: {label}")
    old = (bt.APPLY_CAPITAL_GAINS_TAX, bt.APPLY_VORABPAUSCHALE, bt.LEVER_CURRENCY, deepcopy(bt.RISK_TICKERS),
           bt.OUTPUT_DIR)
    bt.APPLY_CAPITAL_GAINS_TAX = bt.APPLY_VORABPAUSCHALE = taxes
    if lever_currency:
        bt.LEVER_CURRENCY = lever_currency
        for info in bt.RISK_TICKERS.values():           # RISK_TICKERS entsteht beim Import - hier nachziehen
            if info["leverage"] != 1.0:
                info.update(lever_currency=lever_currency, **bt.LEVER_PARAMS[lever_currency])
        bt.OUTPUT_DIR = results_dir(f"backtest_{lever_currency.lower()}")
    t0 = time.time()
    try:
        bt.main()
    finally:
        (bt.APPLY_CAPITAL_GAINS_TAX, bt.APPLY_VORABPAUSCHALE, bt.LEVER_CURRENCY, risk_tickers,
         bt.OUTPUT_DIR) = old
        bt.RISK_TICKERS.clear()
        bt.RISK_TICKERS.update(risk_tickers)
    return t0


def read_summary(path: Path) -> dict:
    """Kennzahlen je Hebel und Strategie aus der Vergleichstabelle von backtest.py: CAGR, CAGR n.V., Max. Drawdown,
    Sortino (in % bzw. Zahl), Wechsel pro Jahr, Zeitraum."""
    out: dict = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        tok = line.split()
        # Spalten: Label (2 Token), Start, Ende, CAGR, CAGR n.V., Vola., Sharpe, Sortino, Max DD, Ulcer, Max UW,
        # Up-Cap, Down-Cap, Wechsel, Ø/Jahr
        if len(tok) >= 16 and tok[0] in ("1x", "2x") and tok[1] in STRATEGIES and tok[4].endswith("%"):
            out[(tok[0], tok[1])] = {"cagr": float(tok[4].rstrip("%")), "cagr_nv": float(tok[5].rstrip("%")),
                                     "sortino": float(tok[8]), "maxdd": float(tok[9].rstrip("%")),
                                     "wechsel": float(tok[-1]), "start": tok[2][:4], "end": tok[3][:4],
                                     "end_date": tok[3]}
    missing = [(lev, s) for lev in ("2x", "1x") for s in STRATEGIES if (lev, s) not in out]
    if missing:
        raise SystemExit(f"In {path} fehlen Kennzahlen für {missing}.")
    return out


def de(x: float, digits: int = 1) -> str:
    return f"{x:.{digits}f}".replace(".", ",")


def de_signed(x: float, digits: int = 1) -> str:
    """Mit Vorzeichen und typografischem Minus, wie im README."""
    text = de(abs(x), digits)
    if text.strip("0,") == "":
        return text
    return ("+" if x > 0 else "−") + text


def read_years(path: Path) -> dict[int, tuple[float, float, float]]:
    """Jahreswerte (Strategie, B&H, Differenz in %) aus der Jahrestabelle von backtest.py."""
    out: dict[int, tuple[float, float, float]] = {}
    in_table = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("Jahresweise Kennzahlen"):
            in_table = True
            continue
        tok = line.split()
        if in_table and len(tok) >= 4 and tok[0].isdigit() and len(tok[0]) == 4:
            vals = [float(t.rstrip("%")) for t in tok[1:4]]
            out[int(tok[0])] = (vals[0], vals[1], vals[2])
        elif in_table and line.startswith("  Gesamt"):
            break
    return out


def write_readme_numbers(after: Path, before: Path, usd_after: Path | None) -> Path:
    """Schreibt alle Zahlen für den README-Text nach ergebnisse/readme/readme_zahlen.md."""
    from lib.pfade import results_dir
    a, b = read_summary(after), read_summary(before)
    end = a[("2x", "SMA-TIP")]["end_date"]
    rows = [("2x", s) for s in STRATEGIES] + [("1x", s) for s in STRATEGIES]
    lines = [f"# Zahlen für die README (Stand {end})", "",
             f"Quellen: `{after.relative_to(ROOT)}`, `{before.relative_to(ROOT)}`"
             + (f", `{usd_after.relative_to(ROOT)}`" if usd_after else ""), "",
             "## Übersicht", "",
             "| | CAGR nach Steuern | nach Verkauf am Ende | CAGR vor Steuern | Steuerlast | Max. Drawdown | Sortino "
             "| Wechsel pro Jahr |", "|---|---|---|---|---|---|---|---|"]
    for lev in ("2x", "1x"):
        for key in sorted((r for r in rows if r[0] == lev), key=lambda r: -a[r]["cagr"]):
            x, y = a[key], b[key]
            name = f"{lev} {key[1]}"
            cagr = f"{de(x['cagr'])} %"
            if key[1] == "SMA-TIP":
                name, cagr = f"**{name}**", f"**{cagr}**"
            wechsel = "–" if key[1] == "B&H" else de(x["wechsel"])
            lines.append(f"| {name} | {cagr} | {de(x['cagr_nv'])} % | {de(y['cagr'])} % | "
                         f"{de_signed(round(x['cagr'] - y['cagr'], 1))} PP | {de_signed(x['maxdd'])} % | "
                         f"{de(x['sortino'], 2)} | {wechsel} |")
    st, bh = a[("2x", "SMA-TIP")], a[("2x", "B&H")]
    st1, bh1 = a[("1x", "SMA-TIP")], a[("1x", "B&H")]
    lines += ["", "## Vorsprung SMA-TIP gegenüber Buy & Hold (PP CAGR)", "",
              f"- 2x: vor Steuern {de(b[('2x', 'SMA-TIP')]['cagr'] - b[('2x', 'B&H')]['cagr'])}, nach Steuern "
              f"{de(st['cagr'] - bh['cagr'])}, nach Verkauf am Ende {de(st['cagr_nv'] - bh['cagr_nv'])}",
              f"- 1x: vor Steuern {de(b[('1x', 'SMA-TIP')]['cagr'] - b[('1x', 'B&H')]['cagr'])}, nach Steuern "
              f"{de(st1['cagr'] - bh1['cagr'])}, nach Verkauf am Ende {de(st1['cagr_nv'] - bh1['cagr_nv'])}",
              f"- SMA-TIP gegenüber TIP, 2x: vor Steuern "
              f"{de(b[('2x', 'SMA-TIP')]['cagr'] - b[('2x', 'TIP')]['cagr'])}, nach Steuern "
              f"{de(st['cagr'] - a[('2x', 'TIP')]['cagr'])}; 1x: vor Steuern "
              f"{de(b[('1x', 'SMA-TIP')]['cagr'] - b[('1x', 'TIP')]['cagr'])}, nach Steuern "
              f"{de(st1['cagr'] - a[('1x', 'TIP')]['cagr'])}"]
    years = read_years(after)
    diff = {y: v[2] for y, v in years.items() if round(v[2]) != 0}
    same = [y for y, v in years.items() if round(v[2]) == 0]
    lines += ["", "## Jahresdifferenzen 2x SMA-TIP gegen Buy & Hold (nach Steuern, Liquidationsbasis, PP)", "",
              f"- gleich (gerundet): {len(same)} von {len(years)} Jahren ({', '.join(map(str, same))})",
              "- vorn: " + ", ".join(f"{y} ({de_signed(d, 0)})" for y, d in diff.items() if d > 0),
              "- hinten: " + ", ".join(f"{y} ({de_signed(d, 0)})" for y, d in diff.items() if d < 0)]
    if usd_after:
        u = read_summary(usd_after)
        uy = read_years(usd_after)
        us, ub = u[("2x", "SMA-TIP")], u[("2x", "B&H")]
        lines += ["", "## Sensitivität: Hebel in USD (2x, nach Steuern)", "",
                  f"- SMA-TIP {de(us['cagr'])} % gegen {de(ub['cagr'])} % bei Buy & Hold "
                  f"({de_signed(us['cagr'] - ub['cagr'])} PP; nach Verkauf am Ende {de(us['cagr_nv'])} % gegen "
                  f"{de(ub['cagr_nv'])} %), Max. Drawdown {de_signed(us['maxdd'], 0)} % gegen "
                  f"{de_signed(ub['maxdd'], 0)} %",
                  f"- Hauptfall (Hebel in EUR) zum Vergleich: {de_signed(st['cagr'] - bh['cagr'])} PP",
                  "- Jahre mit der größten Verschiebung gegenüber dem Hauptfall (Differenz zu Buy & Hold, USD statt "
                  "EUR): " + ", ".join(
                      f"{y}: {de_signed(uy[y][2], 0)} statt {de_signed(years[y][2], 0)} PP"
                      for y in sorted((y for y in uy if y in years), key=lambda y: -abs(uy[y][2] - years[y][2]))[:3])]
    dst = results_dir("readme") / "readme_zahlen.md"
    dst.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dst


def available_fonts(*families: str) -> list[str]:
    """Nur die installierten Schriften aus `families` (in dieser Reihenfolge). Matplotlib warnt sonst bei jedem Text
    "findfont: Font family ... not found", wenn eine Schrift der Liste fehlt. Ohne Treffer bleibt seine Standardschrift."""
    from matplotlib import font_manager
    installed = {f.name for f in font_manager.fontManager.ttflist}
    return [f for f in families if f in installed] or ["sans-serif"]


def plot_steuerwirkung(before: dict, after: dict, dst: Path) -> None:
    """Balken je Strategie: CAGR vor und nach Steuern, darüber der Verlust in PP."""
    bg, grid, axis, txt, muted = "#FCFCFB", "#E8E7E3", "#C3C2BE", "#1A1A1A", "#555555"
    light, dark = "#86B6EF", "#1C5CAB"
    with plt.rc_context({"font.family": available_fonts("Inter", "Segoe UI", "DejaVu Sans"), "font.size": 13}):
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

    usd_after = None
    if USD_SENSITIVITAET:
        t0 = run_backtest(True, lever_currency="USD")
        usd_after = newest(bt.results_dir("backtest_usd"), "backtest_ergebnis_mitSteuern.txt", t0)
        texts.append(usd_after)
    texts.append(write_readme_numbers(after, before, usd_after))


def _copy(value):
    """Tiefe Kopie, wo möglich (z. B. RISK_TICKERS), sonst das Objekt selbst."""
    from copy import deepcopy
    try:
        return deepcopy(value)
    except Exception:
        return value


def main() -> None:
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    copied: list = []
    texts: list = []
    if BAND_GRAFIKEN:
        # Die Band-Skripte verändern Einstellungen von backtest.py (Band, Steuern, Modell). Alle Großbuchstaben-
        # Einstellungen sichern und vor den Backtest-Läufen wiederherstellen, damit diese wie ein Einzellauf rechnen.
        saved = {k: _copy(v) for k, v in vars(bt).items() if k.isupper() and not callable(v)}
        try:
            run_band(copied, texts)
        finally:
            for k, v in saved.items():
                setattr(bt, k, v)
    if BACKTEST_GRAFIKEN:
        run_backtests(copied, texts)

    print("\n" + "=" * 100 + "\nREADME-Grafiken aktualisiert:")
    for src, dst in copied:
        print(f"  {dst.relative_to(ROOT)}   <- {src}")
    print("\nErgebnistexte und Zahlen für den README-Text (readme_zahlen.md):")
    for t in texts:
        print(f"  {t.relative_to(ROOT)}")


if __name__ == "__main__":
    try:
        main()
    except bt.FredUnavailableError as err:
        print(f"\nFehler: {err}")
    if sys.stdin.isatty():
        input("\nEnter zum Beenden drücken...")

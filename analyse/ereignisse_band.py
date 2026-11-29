"""
ereignisse_band.py - Zerlegt den Vorteil des SMA-Bandes in einzelne Ereignisse (reine SMA-Strategie)

Frage: Beruht der Band-Vorteil auf vielen kleinen, überwiegend positiven Ereignissen (stabiles Signal) oder auf
wenigen großen Treffern (Zufall möglich)? Die Jahreszerlegung in plateau_band.py beantwortet das nur grob, weil ein
Jahr mehrere Ereignisse enthalten kann und ein Ereignis über den Jahreswechsel reichen kann.

Vorgehen je Bandkombination (Raster wie plateau_band.py, Schritt STEP):
  1. Position der reinen SMA-Strategie mit Band und der Referenz ohne Band (0 / 0), gleiche Kosten, OHNE Steuern.
     Ohne Steuern ist der Unterschied exakt zerlegbar: 100 * ln(Kurve Band / Kurve Referenz) ist die SUMME der
     täglichen Log-Renditedifferenzen. Jeder Tag zählt gleich, egal wie groß das Depot gerade ist - der
     Zinseszins kann einzelne Phasen also nicht aufblähen.
  2. Ereignis = zusammenhängende Tage, an denen Band und Referenz verschieden positioniert sind (oder ein
     Wechsel-Spread anfällt). Liegen höchstens MERGE_GAP gleiche Tage dazwischen, gehört es zum selben Ereignis.
     Beitrag eines Ereignisses = Summe der Log-Differenzen in log-Prozentpunkten (log-PP); alle Beiträge zusammen
     ergeben exakt den Gesamtunterschied.
  3. Kennzahlen: Zahl der Ereignisse (|Beitrag| >= EVENT_TOL_PP), Anteil positiver Ereignisse, Vorzeichentest
     (einseitig: Wie wahrscheinlich wären mindestens so viele positive Ereignisse, wenn das Band nur eine Münze
     wäre?), Vorsprung ohne die DROP_TOP besten Ereignisse, Bootstrap über die Ereignisse.

Plateau-Bereich (REGION): Benachbarte Zellen sind keine unabhängigen Belege - oft treffen sie exakt dieselben
Entscheidungen. Deshalb werden die Ereignisse aller Zellen im Bereich zu gemeinsamen Ereignissen zusammengefasst
(Tage, an denen irgendeine Zelle abweicht). Die Tabelle zeigt je gemeinsamem Ereignis den mittleren Beitrag und den
Anteil der Zellen, für die es positiv bzw. negativ war, und wie viel des Plateau-Vorteils die größten Ereignisse
erklären.

Modelle (MODEL): "usd" = ab 1993, 2x in USD, Zins DFF (mehr Ereignisse, ohne Wechselkurs; empfohlen);
                 "backtest" = wie backtest.py ab Dez. 2004 (EUR-Hebel laut backtest.py), aber reine SMA.
SMA-Länge und Whipsaw-Filter (a/b) kommen aus strategie.toml.

Ausgabe in ergebnisse/ereignisse_band/:
  <Kennung>_ergebnisse.txt   Fokus-Zelle mit Ereignisliste, Plateau-Bereich mit gemeinsamen Ereignissen, Raster
  <Kennung>_raster.csv       Kennzahlen je Zelle
  <Kennung>_fokus.csv        Ereignisse der Fokus-Zelle
  <Kennung>_1_fokus.png      kumulierter Vorsprung über die Zeit (Fokus-Zelle und Spanne des Plateau-Bereichs)
                             und Beitrag je Ereignis
  <Kennung>_2_raster.png     Karten: Anteil positiver Ereignisse, Vorsprung ohne die besten Ereignisse,
                             Vorzeichentest (die Zahl der Ereignisse je Zelle steht in der CSV)
Aufruf:   python analyse/ereignisse_band.py   (aus dem Hauptverzeichnis)
Laufzeit: bei Schritt 0,05 rund 1.600 Zellen; identische Positionsreihen werden nur einmal gerechnet.
"""

from __future__ import annotations

import math
import sys
import time
from pathlib import Path

# Hauptverzeichnis und analyse/ in den Suchpfad (backtest.py, lib/, plateau_band.py) - egal von wo gestartet.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import backtest as bt                                   # noqa: E402
from backtest import np, pd, plt                        # noqa: E402
import plateau_band as pb                               # noqa: E402
from lib.pfade import results_dir                       # noqa: E402

# ----------------------------------------------------------------------
# Einstellungen
# ----------------------------------------------------------------------
MODEL = "usd"                        # "usd" (ab 1993, ohne Wechselkurs) oder "backtest" (ab Dez. 2004)
START_DATE = "1990-01-01"            # nur MODEL "usd": gewünschter Beginn, wird durch die Daten begrenzt
EXIT_RANGE = (-2.0, 0.0)             # Ausstieg (Prozent der SMA, negativ = Ausstieg schon ÜBER der SMA)
ENTRY_RANGE = (0.0, 2.5)             # Einstieg (Prozent der SMA über der SMA)
STEP = 0.05
FOCUS_CELL = (-0.7, 2.0)             # ausführlich ausgewertet (Stern)
MARK_CELLS: tuple[tuple[float, float], ...] = ()   # zusätzlich markierte Zellen (Kreise), z. B. ((-1.0, 1.0),)
REGION = ((-1.1, -0.4), (1.5, 2.4))  # Plateau-Bereich: (Ausstieg von, bis), (Einstieg von, bis)
MERGE_GAP = 3                        # so viele gleiche Tage dürfen innerhalb eines Ereignisses liegen
EVENT_TOL_PP = 0.05                  # kleinere Ereignisse (log-PP) zählen nicht für Anzahl/Treffer/Test
DROP_TOP = 3                         # Vorsprung ohne die so vielen besten Ereignisse
BOOTSTRAP_N = 5000
SHOW_COMMON = 20                     # so viele gemeinsame Ereignisse des Plateau-Bereichs in der Tabelle
OUTPUT_DIR = results_dir("ereignisse_band")

# plateau_band.py liefert Daten, Raster und Kartenfunktion; hier immer reine SMA ohne Steuern.
pb.MODE, pb.MODEL, pb.APPLY_TAXES, pb.START_DATE = "sma", MODEL, False, START_DATE
pb.EVAL_RANGE = (None, None)
pb.STEP, pb.MARK_CELLS, pb.FOCUS_CELL = STEP, MARK_CELLS, FOCUS_CELL


# ----------------------------------------------------------------------
# Rechnung
# ----------------------------------------------------------------------
class Runner:
    """Position und Wertentwicklung je Bandkombination; gleiche Positionsreihen werden nur einmal gerechnet."""

    def __init__(self, model: pb.Model):
        self.m = model
        self.cache: dict[bytes, np.ndarray] = {}

    def run(self, x: float, y: float) -> tuple[np.ndarray, np.ndarray]:
        """(RISK ja/nein je Tag, tägliche Log-Rendite der Kurve) für Ausstieg x / Einstieg y."""
        m = self.m
        sig = bt.trend_signal_position(m.trend, bt.TREND_SMA_DAYS, bt.TREND_CONFIRMATION_A,
                                       bt.TREND_CONFIRMATION_B, band_exit_pct=x, band_entry_pct=y)
        risk = (bt.signal_to_master_calendar(sig, m.calendar) == "RISK").to_numpy()
        key = np.packbits(risk).tobytes()
        if key not in self.cache:
            pos = pd.Series(np.where(risk, "RISK", "CASH"), index=m.calendar, dtype=object)
            eq, *_ = bt.apply_taxes(pos, {"RISK": m.returns}, tax_rate_by_position=m.tax,
                                    vorabpauschale_faktor_by_position=m.vp, spread_by_position=m.spread,
                                    cash_return=m.cash, apply_capital_gains_tax=False,
                                    apply_vorabpauschale=False)
            lr = np.log(eq.to_numpy(dtype=float))
            self.cache[key] = np.diff(lr, prepend=0.0)        # erster Tag: ln(Startwert) = 0
        return risk, self.cache[key]


def find_events(active: np.ndarray) -> list[tuple[int, int]]:
    """Zusammenhängende aktive Tage als (erster, letzter) Index; Lücken bis MERGE_GAP Tage werden überbrückt."""
    idx = np.flatnonzero(active)
    if not len(idx):
        return []
    breaks = np.flatnonzero(np.diff(idx) > MERGE_GAP + 1)
    starts = np.r_[idx[0], idx[breaks + 1]]
    ends = np.r_[idx[breaks], idx[-1]]
    return list(zip(starts.tolist(), ends.tolist()))


def describe(s: int, band: np.ndarray, ref: np.ndarray) -> str:
    """Art des Ereignisses nach dem ersten abweichenden Tag: wer hat zuerst gewechselt?"""
    i = s
    while i <= len(band) - 1 and band[i] == ref[i]:          # Ereignis kann mit einem Spread-Tag beginnen
        i += 1
    if i >= len(band):
        return "nur Spread"
    if i > 0 and band[i] != band[i - 1]:
        return "Band früher rein" if band[i] else "Band früher raus"
    return "Band später rein" if ref[i] else "Band später raus"


def sign_test_p(n_pos: int, n: int) -> float:
    """Einseitiger Vorzeichentest: P(mindestens n_pos positive von n bei p = 0,5)."""
    if n == 0:
        return float("nan")
    return sum(math.comb(n, k) for k in range(n_pos, n + 1)) / 2 ** n


def event_stats(contrib: np.ndarray, n_years: float, rng: np.random.Generator) -> dict:
    total = float(contrib.sum())
    big = contrib[np.abs(contrib) >= EVENT_TOL_PP]
    n, n_pos = len(big), int((big > 0).sum())
    top = np.sort(contrib)[::-1][:DROP_TOP]
    top = top[top > 0]
    if n:
        draws = rng.integers(0, n, size=(BOOTSTRAP_N, n))
        boot = float((big[draws].sum(axis=1) > 0).mean())
    else:
        boot = float("nan")
    return {"summe_logpp": total, "pro_jahr": total / n_years, "n_ereignisse": n, "n_positiv": n_pos,
            "anteil_positiv": n_pos / n if n else np.nan, "p_vorzeichen": sign_test_p(n_pos, n),
            "ohne_top": (total - float(top.sum())) / n_years,
            "anteil_bestes": float(contrib.max()) / total if total > 0 and len(contrib) else np.nan,
            "bootstrap": boot}


def in_region(x: float, y: float) -> bool:
    (x0, x1), (y0, y1) = REGION
    return x0 - 1e-9 <= x <= x1 + 1e-9 and y0 - 1e-9 <= y <= y1 + 1e-9


# ----------------------------------------------------------------------
# Hauptprogramm
# ----------------------------------------------------------------------
def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    model = pb.Model()
    runner = Runner(model)
    cal = model.calendar
    n_years = (cal[-1] - cal[0]).days / 365.25
    variant = model.variant
    ccy = "USD" if MODEL == "usd" else bt.RISK_TICKERS[variant]["lever_currency"]
    a, b = bt.TREND_CONFIRMATION_A, bt.TREND_CONFIRMATION_B
    period = f"{cal[0].date()} bis {cal[-1].date()}"
    tag = f"ereignisse_band_sma_{MODEL}_{ccy}_a{a}b{b}_ohneSteuern_{cal[0].year}-{cal[-1].year}"
    desc = (f"SMA, {variant}, Hebel in {ccy}, SMA-Filter a={a}/b={b}, Modell {MODEL}, ohne Steuern, {period}")

    xs, ys = pb.axis(*EXIT_RANGE), pb.axis(*ENTRY_RANGE)
    cells = [(float(x), float(y)) for x in xs for y in ys if x + y >= -1e-9]
    cells = list(dict.fromkeys((round(x, 4), round(y, 4)) for x, y in cells + [FOCUS_CELL] + list(MARK_CELLS)
                               if x + y >= -1e-9))
    print(f"\n{len(cells)} Bandkombinationen ({desc}) ...")

    ref_risk, ref_lr = runner.run(0.0, 0.0)
    ref_cagr = math.exp(ref_lr[1:].sum() / n_years) - 1.0
    rng = np.random.default_rng(2026)
    rows, region_d, region_cells = [], [], []
    focus = None
    t0 = time.perf_counter()
    for k, (x, y) in enumerate(cells, 1):
        risk, lr = runner.run(x, y)
        d = lr - ref_lr                                           # tägliche Log-Differenz (Summe = Gesamt)
        ev = find_events((risk != ref_risk) | (np.abs(d) > 1e-12))
        contrib = np.array([d[s:e + 1].sum() * 100.0 for s, e in ev])
        st = event_stats(contrib, n_years, rng)
        cagr = math.exp(lr[1:].sum() / n_years) - 1.0
        rows.append({"ausstieg": x, "einstieg": y, "cagr": cagr, "d_cagr_pp": (cagr - ref_cagr) * 100.0,
                     "wechsel": max(int((risk[1:] != risk[:-1]).sum()), 0), **st})
        if in_region(x, y):
            region_d.append(d.astype(np.float32))
            region_cells.append((x, y))
        if np.isclose(x, FOCUS_CELL[0]) and np.isclose(y, FOCUS_CELL[1]):
            focus = {"risk": risk, "d": d, "events": ev, "contrib": contrib, "stats": st, "cagr": cagr}
        if k % 100 == 0 or k == len(cells):
            el = time.perf_counter() - t0
            print(f"  {k}/{len(cells)} fertig ({el:.0f} s, noch ca. {el / k * (len(cells) - k):.0f} s; "
                  f"{len(runner.cache)} verschiedene Positionsreihen)")
    df = pd.DataFrame(rows)
    df.to_csv(OUTPUT_DIR / f"{tag}_raster.csv", index=False, float_format="%.5f")
    valid = df[df["n_ereignisse"] > 0]

    # --- Fokus-Zelle: Ereignisliste ---
    lines = ["=" * 110,
             f"Ereignis-Zerlegung des SMA-Bandes ({desc})",
             "=" * 110,
             f"Referenz ohne Band: CAGR {ref_cagr:.2%}, {int((ref_risk[1:] != ref_risk[:-1]).sum())} Wechsel. "
             f"Risk: {model.cost_text}; {model.cash_text}.",
             f"Ereignis = Tage mit unterschiedlicher Position (Lücken bis {MERGE_GAP} Tage überbrückt); Beitrag in "
             f"log-Prozentpunkten (Summe = 100 * ln(Band / Referenz) am Ende, ohne Zinseszins-Gewichtung).",
             f"Für Anzahl, Treffer und Tests zählen Ereignisse ab |{EVENT_TOL_PP:g}| log-PP.", ""]
    fx = pd.DataFrame()
    if focus is not None:
        st, ev, c = focus["stats"], focus["events"], focus["contrib"]
        cum = np.cumsum(c)
        fx = pd.DataFrame({
            "start": [cal[s].date() for s, _ in ev], "ende": [cal[e].date() for _, e in ev],
            "tage_abweichend": [int((focus["risk"][s:e + 1] != ref_risk[s:e + 1]).sum()) for s, e in ev],
            "art": [describe(s, focus["risk"], ref_risk) for s, _ in ev],
            "beitrag_logpp": c, "kumuliert_logpp": cum})
        fx.to_csv(OUTPUT_DIR / f"{tag}_fokus.csv", index=False, float_format="%.4f")
        total = st["summe_logpp"]
        order = np.argsort(c)[::-1]
        share_top = [float(c[order[:k]].sum()) / total if total > 0 else np.nan for k in (1, 3, 5)]
        share_txt = (f"Anteil am Gesamtvorteil: bestes Ereignis {share_top[0]:.0%}, beste 3 {share_top[1]:.0%}, "
                     f"beste 5 {share_top[2]:.0%}." if total > 0 else "Kein Gesamtvorteil.")
        check = abs(float(c.sum()) - float(focus["d"].sum()) * 100.0)
        lines += [
            f"Fokus-Zelle Ausstieg {FOCUS_CELL[0]:+.2f} / Einstieg {FOCUS_CELL[1]:+.2f}: CAGR {focus['cagr']:.2%} "
            f"({(focus['cagr'] - ref_cagr) * 100:+.2f} PP), Gesamtunterschied {total:+.1f} log-PP "
            f"({st['pro_jahr']:+.2f} pro Jahr).",
            f"  {st['n_ereignisse']} Ereignisse, davon {st['n_positiv']} positiv ({st['anteil_positiv']:.0%}); "
            f"Vorzeichentest p = {st['p_vorzeichen']:.3f}; Bootstrap über die Ereignisse: {st['bootstrap']:.0%} "
            f"mit Vorteil.",
            f"  Ohne die {DROP_TOP} besten Ereignisse: {st['ohne_top']:+.2f} log-PP pro Jahr. {share_txt}",
            f"  Kontrolle: Summe der Ereignisse minus Gesamtunterschied = {check:.1e} log-PP.",
            "",
            f"  {'Start':<12}{'Ende':<12}{'Tage':>5}  {'Art':<18}{'Beitrag':>9}{'kumuliert':>11}"]
        for _, r in fx.iterrows():
            mark = "" if abs(r["beitrag_logpp"]) >= EVENT_TOL_PP else "  (unter Schwelle)"
            lines.append(f"  {str(r['start']):<12}{str(r['ende']):<12}{int(r['tage_abweichend']):>5}  "
                         f"{r['art']:<18}{r['beitrag_logpp']:>+9.2f}{r['kumuliert_logpp']:>+11.2f}{mark}")
        arts = fx[np.abs(fx["beitrag_logpp"]) >= EVENT_TOL_PP].groupby("art")["beitrag_logpp"]
        lines += ["", "  Nach Art:  " + ";  ".join(
            f"{k}: {len(v)} Ereignisse, {(v > 0).sum()} positiv, Summe {v.sum():+.1f}" for k, v in arts)]
        lines.append("")

    # --- Plateau-Bereich: gemeinsame Ereignisse ---
    reg = np.array(region_d) if region_d else np.zeros((0, len(cal)), dtype=np.float32)
    common = []
    if len(reg):
        active = (np.abs(reg) > 1e-12).any(axis=0)
        for s, e in find_events(active):
            w = reg[:, s:e + 1].sum(axis=1) * 100.0
            common.append({"start": cal[s].date(), "ende": cal[e].date(), "mittel": float(w.mean()),
                           "positiv": float((w >= EVENT_TOL_PP).mean()),
                           "negativ": float((w <= -EVENT_TOL_PP).mean()),
                           "kleinster": float(w.min()), "groesster": float(w.max())})
        cm = pd.DataFrame(common)
        reg_total = reg.sum(axis=1) * 100.0
        rdf = df[[in_region(x, y) for x, y in zip(df["ausstieg"], df["einstieg"])]]
        mean_total = float(reg_total.mean())
        big = cm.reindex(cm["mittel"].abs().sort_values(ascending=False).index)
        pos_sorted = cm["mittel"].sort_values(ascending=False)
        if mean_total > 0:
            expl = [float(pos_sorted.head(k).sum()) / mean_total for k in (1, 3, 5)]
            expl_txt = (f"Das größte positive Ereignis entspricht im Mittel {expl[0]:.0%} des Vorteils, die 3 größten "
                        f"{expl[1]:.0%}, die 5 größten {expl[2]:.0%}.")
        else:
            expl_txt = "Im Mittel des Bereichs gibt es keinen Vorteil."
        (x0, x1), (y0, y1) = REGION
        lines += [
            f"Plateau-Bereich Ausstieg {x0:+.2f} bis {x1:+.2f}, Einstieg {y0:+.2f} bis {y1:+.2f} "
            f"({len(region_cells)} Zellen):",
            f"  Vorsprung im Mittel {rdf['d_cagr_pp'].mean():+.2f} PP CAGR (Spanne {rdf['d_cagr_pp'].min():+.2f} bis "
            f"{rdf['d_cagr_pp'].max():+.2f}); Ereignisse je Zelle im Median {rdf['n_ereignisse'].median():.0f}, "
            f"davon positiv {rdf['anteil_positiv'].median():.0%}.",
            f"  Vorzeichentest p < 0,05 in {(rdf['p_vorzeichen'] < 0.05).mean():.0%} der Zellen; Vorsprung ohne die "
            f"{DROP_TOP} besten Ereignisse positiv in {(rdf['ohne_top'] > 0).mean():.0%} "
            f"(Median {rdf['ohne_top'].median():+.2f} log-PP pro Jahr).",
            f"  Alle Zellen zusammen weichen in {len(cm)} gemeinsamen Ereignissen von der Referenz ab. {expl_txt}",
            "",
            f"  Die {min(SHOW_COMMON, len(cm))} gemeinsamen Ereignisse mit dem größten mittleren Beitrag "
            f"(Anteil der {len(region_cells)} Zellen, für die das Ereignis positiv / negativ war):",
            f"  {'Start':<12}{'Ende':<12}{'Mittel':>8}{'positiv':>9}{'negativ':>9}{'Spanne':>18}"]
        for _, r in big.head(SHOW_COMMON).sort_values("start").iterrows():
            lines.append(f"  {str(r['start']):<12}{str(r['ende']):<12}{r['mittel']:>+8.2f}{r['positiv']:>9.0%}"
                         f"{r['negativ']:>9.0%}{f'{r.kleinster:+.1f} bis {r.groesster:+.1f}':>18}")
        lines.append("")

    # --- gesamtes Raster ---
    lines += [
        f"Gesamtes Raster ({len(df)} Zellen, Schritt {STEP:g}; {len(runner.cache)} verschiedene Positionsreihen):",
        f"  CAGR-Vorteil: {(df['d_cagr_pp'] > 0).mean():.0%}; mehr positive als negative Ereignisse: "
        f"{(valid['anteil_positiv'] > 0.5).mean():.0%}; Vorzeichentest p < 0,05: "
        f"{(valid['p_vorzeichen'] < 0.05).mean():.0%}; Vorsprung ohne die {DROP_TOP} besten Ereignisse positiv: "
        f"{(valid['ohne_top'] > 0).mean():.0%}.",
        "",
        "Lesehilfe: Ein stabiles Signal zeigt viele Ereignisse mit klar mehr positiven als negativen und einen "
        "Vorteil, der auch ohne die größten Treffer bleibt. Hängt der Vorteil an wenigen Ereignissen, die zudem in "
        "fast allen Zellen des Plateaus dieselben sind, ist die Breite des Plateaus kein unabhängiger Beleg."]
    text = "\n".join(lines)
    print("\n" + text)
    (OUTPUT_DIR / f"{tag}_ergebnisse.txt").write_text(text + "\n", encoding="utf-8")

    # --- Grafik 1: Fokus über die Zeit ---
    if focus is not None:
        fig, (ax, ax2) = plt.subplots(2, 1, figsize=(12, 7.5), sharex=True, layout="constrained",
                                      gridspec_kw={"height_ratios": [2, 1]})
        if len(reg):
            cum_reg = np.cumsum(reg.astype(float), axis=1) * 100.0
            q10, q50, q90 = np.percentile(cum_reg, [10, 50, 90], axis=0)
            ax.fill_between(cal, q10, q90, color="#b8b7b2", alpha=0.45, lw=0,
                            label="Plateau-Bereich: 10-90 % der Zellen")
            ax.plot(cal, q50, color="#8a8984", lw=1.0, label="Plateau-Bereich: Median")
        ax.plot(cal, np.cumsum(focus["d"]) * 100.0, color="#1c5cab", lw=1.6,
                label=f"Fokus {FOCUS_CELL[0]:+.2f} / {FOCUS_CELL[1]:+.2f}")
        ax.axhline(0, color="#52514e", lw=0.8)
        ax.set_ylabel("Vorsprung kumuliert (log-PP)")
        ax.set_title(f"Band-Vorsprung gegenüber der Referenz ohne Band über die Zeit\n({desc})", fontsize=10)
        ax.legend(loc="upper left", fontsize=8, frameon=False)
        ax.grid(True, linestyle="--", alpha=0.4)
        mid = [cal[(s + e) // 2] for s, e in focus["events"]]
        c = focus["contrib"]
        ax2.bar(mid, np.where(c > 0, c, 0), width=40, color="#1c5cab", label="Ereignis positiv")
        ax2.bar(mid, np.where(c < 0, c, 0), width=40, color="#d9622b", label="Ereignis negativ")
        ax2.axhline(0, color="#52514e", lw=0.8)
        ax2.set_ylabel("Beitrag je Ereignis (log-PP)")
        ax2.legend(loc="upper left", fontsize=8, frameon=False, ncol=2)
        ax2.grid(True, axis="y", linestyle="--", alpha=0.4)
        fig.savefig(OUTPUT_DIR / f"{tag}_1_fokus.png", dpi=150)
        plt.close(fig)

    # --- Grafik 2: Karten über das Raster ---
    def grid(col: str) -> np.ndarray:
        g = np.full((len(xs), len(ys)), np.nan)
        for _, r in df.iterrows():
            i = np.flatnonzero(np.isclose(xs, r["ausstieg"]))
            j = np.flatnonzero(np.isclose(ys, r["einstieg"]))
            if len(i) and len(j) and r["n_ereignisse"] > 0:
                g[i[0], j[0]] = r[col]
        return g

    from matplotlib.patches import Rectangle
    fig, axes = plt.subplots(1, 3, figsize=(21, 6.5))
    pb.heat(axes[0], xs, ys, grid("anteil_positiv") * 100, "a) Anteil positiver Ereignisse\nLinie = 50 %",
            "RdYlGn", 0, 100, "", "%", zero_contour=50.0)
    g_b = grid("ohne_top")
    lb = np.nanmax(np.abs(g_b)) or 1.0
    pb.heat(axes[1], xs, ys, g_b, f"b) Vorsprung ohne die {DROP_TOP} besten Ereignisse\nLinie = 0",
            "RdYlGn", -lb, lb, "", "log-PP pro Jahr", zero_contour=0.0)
    pb.heat(axes[2], xs, ys, grid("p_vorzeichen"), "c) Vorzeichentest (einseitig): p-Wert\nLinie = 0,05",
            "RdYlGn_r", 0, 0.5, "", "p-Wert", zero_contour=0.05)
    (x0, x1), (y0, y1) = REGION
    for ax in axes.flat:
        ax.add_patch(Rectangle((y0 - STEP / 2, x0 - STEP / 2), y1 - y0 + STEP, x1 - x0 + STEP, fill=False,
                               ls=":", lw=1.4, ec="black"))
    fig.suptitle(f"Ereignis-Stabilität des Band-Vorteils ({desc}; gepunktet = Plateau-Bereich)")
    fig.tight_layout()
    fig.savefig(OUTPUT_DIR / f"{tag}_2_raster.png", dpi=150)
    plt.close(fig)
    print(f"\nErgebnisse, CSV-Dateien und Grafiken in {OUTPUT_DIR}/ gespeichert.")


if __name__ == "__main__":
    try:
        main()
    except bt.FredUnavailableError as err:
        print(f"\nFehler: {err}")
    if sys.stdin.isatty():
        input("\nEnter zum Beenden drücken...")

"""
Schickt das Ergebnis eines canary.py-Laufs als kurze Push-Nachricht über ntfy.

Aufruf (siehe .github/workflows/canary.yml):
    python lib/ntfy_push.py canary_output.txt

Das Thema (Topic) kommt aus der Umgebungsvariable NTFY_TOPIC (in GitHub
als Secret hinterlegt). Optional: NTFY_SERVER (Standard https://ntfy.sh).
Gesendet wird als JSON (Thema, Titel, Text, Priorität), damit Umlaute auch im
Titel richtig ankommen (HTTP-Kopfzeilen wären nicht UTF-8).

Gelesen werden aus der Textausgabe von canary.py: die Zeilen "PUSH|..." (Phase,
Signale mit Bedingung, gehaltenes Asset, heutiger Spitzenreiter; Format siehe
print_push_data() in canary.py), die Zeile "Aktuell bestätigtes Regime", die
Signal-Historie (Regime des Vortags) und [warn]-Zeilen. Kann das Script die
Ausgabe nicht lesen, bricht es ab (der Workflow meldet das per Push).

Nachricht:
  Titel:    "RISK: <gehaltener Ticker>" oder "DEFENSIVE: Tagesgeld"; bei einem
            Regimewechsel "Wechsel zu ..." (hohe Priorität). Börse geschlossen
            (Wochentag nach dem Cutoff, aber der letzte Kurs ist nicht von heute,
            z.B. US-Feiertag): Präfix "Börse zu: ", niedrige Priorität, kein
            "Wechsel zu" (ein damaliger Wechsel wurde schon gemeldet).
  Inhalt:   - nur am Tag eines Wechsels: die beendete Phase mit Zeitraum und
              Handelstagen
            - je Signal (TIP, SMA) Wert und Zustand; der Wert ist der Abstand
              zur maßgeblichen Schwelle, die Grenze liegt also immer bei 0
              (TIP: Momentum; SMA: Abstand des Index zur SMA minus der Band-
              schwelle, bei RISK der Ausstiegs-, bei DEFENSIVE der Einstiegs-
              schwelle); bei einem Wechsel im Aufbau "Tag 1 von 2", gemessen
              an der Schwelle des neuen Zustands (dort zählt der nächste Tag)
            - was das Regime wechseln würde
            - bei RISK das gehaltene Asset (Wahl zum Phasenbeginn; am Tag des
              Wechsels "Kaufen:") und, falls heute ein anderer Kandidat vorn
              liegt, dieser mit seinem Vorsprung im Momentum
            - bei geschlossener Börse der Stand (sonst zeigt das Datum der
              Nachricht ihn), bei Bedarf Warnzeilen
Die vollständige Ausgabe steht im Protokoll des GitHub-Laufs.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

MAX_BYTES = 3900
RISK, DEFENSIVE = "RISK", "DEFENSIVE"
PHASE_LABEL = {RISK: "Risk", DEFENSIVE: "Defensiv"}
MINUS = "\u2212"


# ----------------------------------------------------------------------
# Formatierung
# ----------------------------------------------------------------------
def _fmt_pct(value: float) -> str:
    """1.853 -> '+1,85 %', -0.5 -> '−0,50 %'."""
    return f"{value:+.2f}".replace(".", ",").replace("-", MINUS) + " %"


def _fmt_threshold(value: float) -> str:
    """0 -> '0 %', 0.7 -> '+0,7 %', 2 -> '+2,0 %'."""
    if abs(value) < 1e-12:
        return "0 %"
    return f"{value:+.1f}".replace(".", ",").replace("-", MINUS) + " %"


def _fmt_date(iso: str) -> str:
    y, m, d = iso.split("-")
    return f"{d}.{m}.{y}"


def _fmt_span(start_iso: str, end_iso: str) -> str:
    """'12.03.–03.12.2026' (Jahr am Anfang nur, wenn es abweicht)."""
    start, end = _fmt_date(start_iso), _fmt_date(end_iso)
    if start_iso[:4] == end_iso[:4]:
        start = start[:6]
    return f"{start}\u2013{end}"


def _days(n: int) -> str:
    return f"{n} Handelstag" if n == 1 else f"{n} Handelstage"


# ----------------------------------------------------------------------
# Ausgabe von canary.py lesen
# ----------------------------------------------------------------------
def _run_date_ny(text: str) -> datetime:
    """Zeitpunkt des Laufs in New Yorker Zeit, gelesen aus der ersten Zeile von
    canary.py ("Aktuelle Zeit: 2026-11-26 22:06:00 (Berlin) / ..."), sonst jetzt."""
    m = re.search(r"Aktuelle Zeit: (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \(Berlin\)", text)
    ny = ZoneInfo("America/New_York")
    if m:
        berlin = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=ZoneInfo("Europe/Berlin"))
        return berlin.astimezone(ny)
    return datetime.now(ny)


def _market_closed(info: dict, text: str) -> bool:
    """Wochentag in New York, Lauf nach dem Cutoff, aber der Stand ist nicht
    von heute -> heute gab es keinen Handel (Feiertag)."""
    if info["stand"] is None or "[warn] Es ist noch vor" in text:
        return False
    run = _run_date_ny(text)
    return run.weekday() < 5 and info["stand"] != run.date().isoformat()


def _parse_condition(text: str) -> tuple[str, float]:
    """'>0.7' -> ('>', 0.7); '<=2' -> ('<=', 2.0)."""
    m = re.fullmatch(r"(>|<=)(-?[\d.]+)", text)
    if not m:
        raise ValueError(f"Bedingung nicht lesbar: {text!r}")
    return m.group(1), float(m.group(2))


def parse_output(text: str) -> dict:
    lines = text.splitlines()
    info: dict = {"state": None, "stand": None, "prev_state": None, "warnings": [],
                  "phase": None, "prev_phase": None, "signals": [], "rules": None,
                  "held": None, "leader": None}

    for line in lines:
        m = re.match(r"Aktuell bestätigtes Regime \(Stand Schlusskurs ([\d-]+)\): (\w+)", line)
        if m:
            info["stand"], info["state"] = m.group(1), m.group(2)
        if line.startswith("[warn]"):
            info["warnings"].append(line)
        if not line.startswith("PUSH|"):
            continue
        f = line.rstrip().split("|")[1:]
        kind = f[0]
        if kind in ("phase", "prev_phase"):
            info[kind] = {"regime": f[1], "start": f[2], "days": int(f[3]), "from_history_start": f[4] == "1"}
        elif kind == "signal":
            pend = None
            if f[6] != "-":
                target, counts = f[6].split(":")
                done, needed = counts.split("/")
                pend = (target, int(done), int(needed))
            op, th = _parse_condition(f[5])
            nxt = float(f[7]) if len(f) > 7 and f[7] else th
            info["signals"].append({"name": f[1], "unit": f[2], "state": f[3], "value": float(f[4]),
                                    "op": op, "threshold": th, "next_threshold": nxt, "pending": pend})
        elif kind == "rules":
            a_tip, b_tip, a_sma, b_sma = (int(x) for x in f[1:5])
            info["rules"] = {"TIP": (a_tip, b_tip), "SMA": (a_sma, b_sma)}
        elif kind == "held":
            info["held"] = (f[1], f[2])
        elif kind == "leader":
            info["leader"] = (f[1], f[2], float(f[3]) if f[3] else None)

    # Signal-Historie: Zeilen "DATUM | TIP-Mom  TIP best. | Abstand  SMA best. | Regime" -> Regime des Vortags
    rows = [ln for ln in lines if re.match(r"^\d{4}-\d{2}-\d{2} \|", ln) and len(ln.split("|")) == 4]
    if not rows:
        raise ValueError("Signal-Historie in der Ausgabe nicht gefunden.")
    if len(rows) >= 2:
        info["prev_state"] = rows[-2].split("|")[3].strip()
    if info["phase"] is None or len(info["signals"]) != 2 or info["rules"] is None:
        raise ValueError("Push-Daten (Zeilen 'PUSH|...') in der Ausgabe nicht gefunden - canary.py zu alt?")
    return info


# ----------------------------------------------------------------------
# Nachricht bauen
# ----------------------------------------------------------------------
def _signal_line(sig: dict) -> str:
    """Wert relativ zur Schwelle, die für den nächsten Schluss gilt (TIP: 0; SMA: Abstand zur SMA minus Ausstiegs-
    bzw. Einstiegsschwelle des Bandes, je nach Rohsignal), damit die Grenze immer bei 0 liegt. Bei einem Wechsel im
    Aufbau ist das die Schwelle des neuen Zustands: Nach einem Schluss über dem Einstieg reicht am nächsten Tag ein
    Schluss über der Ausstiegsschwelle (Gedächtnis des Bandes, siehe lib/band.py)."""
    head = f"{sig['name']}: {_fmt_pct(sig['value'] - sig['next_threshold'])} · {sig['state']}"
    pend = sig["pending"]
    if pend is not None and pend[0] != sig["state"]:
        return f"{head}, Tag {pend[1]} von {pend[2]}"
    return head


def _change_line(regime: str, signals: list[dict], rules: dict) -> str:
    """Was das Regime wechseln würde."""
    if regime == RISK:
        carriers = [s for s in signals if s["state"] == RISK]
        if len(carriers) >= 2:
            return "DEFENSIVE erst, wenn beide Signale kippen"
        if len(carriers) == 1:
            name = carriers[0]["name"]
            a = rules[name][0]
            return (f"DEFENSIVE, sobald {name} kippt" if a == 1
                    else f"DEFENSIVE, wenn {name} {a} Tage in Folge kippt")
        return "DEFENSIVE, sobald kein Signal mehr RISK zeigt"

    soon = [s for s in signals if s["pending"] is not None and s["pending"][0] == RISK
            and s["pending"][2] - s["pending"][1] == 1]
    if soon:
        conds = " oder ".join(f"{s['name']} über 0 %" for s in soon)
        return f"RISK morgen, wenn {conds} bleibt"
    b = {s["name"]: rules[s["name"]][1] for s in signals}
    if len(set(b.values())) == 1:
        n = next(iter(b.values()))
        return "RISK, sobald ein Signal kippt" if n == 1 else f"RISK, wenn ein Signal {n} Tage in Folge kippt"
    detail = " oder ".join(f"{name} {n} Tage" for name, n in b.items())
    return f"RISK, wenn ein Signal kippt ({detail} in Folge)"


def _short_warning(line: str) -> str:
    m = re.search(r"vor (\d\d:\d\d) Uhr", line)
    if line.startswith("[warn] Es ist noch vor") and m:
        return f"Achtung: Lauf vor {m.group(1)} Uhr New Yorker Zeit, Stand ist der Vortag"
    m = re.match(r"\[warn\]\s+(\S+): extremer Kurssprung am ([\d-]+)", line)
    if m:
        return f"Achtung: Kurssprung bei {m.group(1)} am {_fmt_date(m.group(2))} korrigiert"
    return "Achtung: " + line[len("[warn]"):].strip()[:150]


def build_message(text: str) -> tuple[str, str, int]:
    """Gibt (Titel, Nachricht, Priorität 1-5) zurück."""
    info = parse_output(text)
    regime = info["state"]
    if regime not in (RISK, DEFENSIVE):
        raise ValueError(f"Regime in der Ausgabe nicht gefunden oder unbekannt: {regime!r}")
    if regime == RISK and info["held"] is None:
        raise ValueError("Gehaltenes Asset (PUSH|held) in der Ausgabe nicht gefunden - Lauf unvollständig?")

    closed = _market_closed(info, text)
    changed = (not closed and info["prev_state"] is not None and info["prev_state"] != regime)

    headline = f"RISK: {info['held'][0]}" if regime == RISK else "DEFENSIVE: Tagesgeld"
    if closed:
        title, priority = f"Börse zu: {headline}", 2
    elif changed:
        title, priority = f"Wechsel zu {headline}", 4
    else:
        title, priority = headline, 3

    lines = []
    prev = info["prev_phase"]
    if changed and prev is not None:
        span = _fmt_span(prev["start"], info["stand"])
        if prev["from_history_start"]:
            span = "mindestens " + span
        lines.append(f"{PHASE_LABEL[prev['regime']]}-Phase beendet ({span}, {_days(prev['days'])})")

    lines += [_signal_line(s) for s in info["signals"]]
    lines.append(_change_line(regime, info["signals"], info["rules"]))

    if regime == RISK:
        lines.append(f"{'Kaufen' if changed else 'Gehalten'}: {info['held'][1]}")
        if info["leader"] is not None and not changed:
            _, name, diff = info["leader"]
            lines.append(f"Heute vorn: {name}"
                         + (f" ({_fmt_threshold(diff).replace(' %', ' PP')} Momentum)" if diff is not None else ""))

    if closed:
        lines.append(f"Börse geschlossen, Stand {_fmt_date(info['stand'])}")
    lines += [_short_warning(w) for w in info["warnings"]]

    body = "\n".join(lines)
    raw = body.encode("utf-8")
    if len(raw) > MAX_BYTES:
        body = raw[:MAX_BYTES].decode("utf-8", errors="ignore") + "\n[gekürzt - Details im GitHub-Protokoll]"
    return title, body, priority


# ----------------------------------------------------------------------
# Senden
# ----------------------------------------------------------------------
def post(server: str, topic: str, title: str, body: str, priority: int) -> None:
    """Veröffentlicht als JSON an die Server-Adresse (nicht an /<topic>), siehe ntfy-Doku "Publish as JSON"."""
    payload = json.dumps({"topic": topic, "title": title, "message": body, "priority": priority},
                         ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        server.rstrip("/") + "/",
        data=payload,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        if resp.status >= 300:
            raise RuntimeError(f"ntfy antwortete mit Status {resp.status}")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Aufruf: python ntfy_push.py <canary_output.txt>")
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        raise SystemExit("Umgebungsvariable NTFY_TOPIC fehlt (GitHub-Secret anlegen).")
    server = os.environ.get("NTFY_SERVER", "https://ntfy.sh")
    with open(sys.argv[1], encoding="utf-8") as f:
        text = f.read()
    title, body, priority = build_message(text)
    post(server, topic, title, body, priority)
    print(f"[ok] Push gesendet: {title}")


if __name__ == "__main__":
    main()

"""
Gemeinsame Zinsreihen-Abfrage (FRED) für backtest.py und kalibrierung_hebel.py
=============================================================================

Dieses Modul bündelt Abruf, Prüfung und Zwischenspeicherung der FRED-Zinsreihen (ECBDFR, DFF) an einer
Stelle, wie yf_data.py es für die Kurse tut. Fehlerbehandlung und Meldungen gelten damit für alle Skripte.

Ablauf von load_fred_rate(series_id):
  1. Abruf der CSV (https://fred.stlouisfed.org/graph/fredgraph.csv?id=<ID>) über mehrere Wege nacheinander (siehe
     FETCH_WAYS und unten "Warum mehrere Wege"), bis zu ROUNDS Durchgänge mit Wartezeit dazwischen und TIMEOUT_S
     Sekunden je Versuch. Jeder Fehlversuch wird mit Weg, Dauer und Ursache gemeldet. Ein Weg, der in diesem Lauf
     funktioniert hat, wird für die nächsten Reihen zuerst versucht; ein Weg, der nicht geantwortet hat, zuletzt.
  2. Format-Prüfung der Antwort VOR dem Speichern: Eine Fehlerseite (HTML, Sperre, leere Antwort) wird erkannt und
     gelangt nie in den Cache. Zusätzlich darf die neue Reihe nicht kürzer sein als der vorhandene Cache
     (abgeschnittene Antwort) - sonst gilt der Abruf als fehlgeschlagen und der Cache bleibt unangetastet.
  3. Bei Erfolg wird die CSV in daten/FRED_<ID>.csv zwischengespeichert und eine [ok]-Zeile ausgegeben
     (Zeitraum, Zeilenzahl, Zahl der neuen Zeilen gegenüber dem Cache, ggf. Zahl der Versuche).
  4. Bei Misserfolg wird der Cache genutzt (mit Warnung inklusive letztem Datum und Alter; ist er älter als
     STALE_AFTER_DAYS, kommt ein deutlicher Hinweis, dass die jüngsten Tage fehlen). Ohne gültigen Cache bricht
     die Funktion mit FredUnavailableError ab (wird in den Skripten ohne Traceback gemeldet).
  Anders als bei Kursen ist ein Cache hier unkritisch: Zinssätze werden praktisch nie rückwirkend geändert.
  Meldungsstufen wie in yf_data.py: [ok] Abruf in Ordnung, [info] Hinweis ohne Folgen (Fehlversuch mit
  Wiederholung; Reihe beginnt erst nach dem angefragten Zeitraum), [warn] Cache statt frischer Daten.
  Mit dem Parameter needed_from sagt der Aufrufer, ab wann er Werte braucht; beginnt die Reihe später, kommt
  eine [info]-Zeile (die Aufrufer brechen in diesem Fall selbst mit einer eigenen Meldung ab).

WARUM mehrere Wege (Diagnosen vom 2026-11-10 und 2026-11-29, fred_diagnose*.py):
FRED liegt hinter einem Bot-Schutz (Akamai). Er bewertet einen Abruf nach mehreren Merkmalen zusammen (Kopfzeilen,
User-Agent, Art des TLS-Verbindungsaufbaus) und antwortet bei zu niedriger Bewertung einfach nicht (-> "The read
operation timed out"). Welche Kombination durchkommt, hat sich verschoben: Am 10.11. reichte Python mit
"Accept: text/csv,*/*"; am 29.11. hing genau diese Kombination, während Python mit ausführlicheren, browserähnlichen
Kopfzeilen, Python mit curl-User-Agent und curl mit den alten Kopfzeilen sofort antworteten. Ein Chrome-User-Agent
wurde am 10.11. mit Verbindungsabbruch abgewiesen. Statt einer einzigen Einstellung gibt es deshalb mehrere Wege;
fällt einer weg, greift meist ein anderer. Hängt es wieder überall, grenzt fred_diagnose3.py den Unterschied ein.
"""

from __future__ import annotations

import io
import re
import shutil
import subprocess
import time
import urllib.request
from datetime import datetime
from pathlib import Path

import pandas as pd

from lib.pfade import data_dir

FRED_CACHE_DIR = data_dir()      # daten/ im Hauptverzeichnis, gemeinsam für alle Skripte (lib/pfade.py)
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
USER_AGENT = "Mozilla/5.0 (taa-backtest)"
REQUEST_HEADERS = {"User-Agent": USER_AGENT, "Accept": "text/csv,*/*"}       # bis 29.11.2026 der einzige Weg
BROWSER_HEADERS = {                                                         # browserähnlich, User-Agent schlicht
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,text/csv;q=0.9,*/*;q=0.8",
    "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
    "Accept-Encoding": "identity",
    "Connection": "close",
}
CURL_UA_HEADERS = {"User-Agent": "curl/8.5.0", "Accept": "text/csv,*/*"}
# Wege in der Reihenfolge des ersten Versuchs: (Name, Art, Kopfzeilen). Art "urllib" = Python, "curl" = curl-Programm
# (in Windows 10/11 als curl.exe enthalten, unter Linux/macOS meist vorhanden; fehlt es, wird der Weg übersprungen).
FETCH_WAYS = (
    ("Browser-Kopfzeilen", "urllib", BROWSER_HEADERS),
    ("curl-User-Agent", "urllib", CURL_UA_HEADERS),
    ("curl-Programm", "curl", REQUEST_HEADERS),
    ("bisherige Kopfzeilen", "urllib", REQUEST_HEADERS),
)
ROUNDS = 2                         # Durchgänge über alle Wege je Reihe
TIMEOUT_S = 10                     # Sekunden je Versuch (ein funktionierender Abruf dauert unter einer Sekunde)
WAIT_BETWEEN_S = (3.0,)            # Wartezeit vor Durchgang 2 (und weiteren)
STALE_AFTER_DAYS = 10              # ab diesem Alter des letzten Wertes gilt ein Cache als veraltet
SHRINK_TOLERANCE_ROWS = 3          # die neue Reihe darf höchstens so viele Zeilen weniger haben als der Cache


class FredUnavailableError(RuntimeError):
    """FRED nicht erreichbar bzw. liefert keine CSV, und es gibt keinen brauchbaren Cache.
    Wird in den Skripten (__main__) ohne Traceback gemeldet."""


def describe_failure(exc: Exception) -> str:
    """Kurze, lesbare Ursache statt Roh-Antwort: bei einer HTML-Seite deren <title>
    (z. B. 'Site Maintenance | St. Louis Fed'), bei Zeitüberschreitung ein klarer Satz, sonst die Meldung."""
    msg = str(exc)
    m = re.search(r"<title>\s*(.*?)\s*<", msg.replace("\\n", " "), re.I)
    if m and m.group(1):
        return f"FRED antwortet mit einer Webseite statt Daten: „{m.group(1)}“"
    if "keine FRED-CSV" in msg:
        return "FRED antwortet mit einer Webseite statt Daten"
    if isinstance(exc, TimeoutError) or "timed out" in msg.lower():
        return f"keine Antwort innerhalb von {TIMEOUT_S} s"
    return msg


def parse_fred_csv(text: str, series_id: str) -> pd.Series:
    """Liest eine FRED-CSV (zwei Spalten: Datum, Wert; Werte in PROZENT p. a.) und prüft vorher das Format.
    Eine Fehlerseite (HTML, Sperre, leere Antwort) wird so erkannt, statt als kaputte CSV zu scheitern oder in
    den Cache zu gelangen. Fehlende Werte (".") werden verworfen."""
    first = text.lstrip().splitlines()[0] if text.strip() else ""
    if "," not in first or series_id not in first or "<" in first:
        raise ValueError(f"keine FRED-CSV für {series_id} (Anfang der Antwort: {text.strip()[:120]!r})")
    df = pd.read_csv(io.StringIO(text))
    values = pd.to_numeric(df.iloc[:, 1], errors="coerce")
    out = pd.Series(values.to_numpy(dtype=float), index=pd.to_datetime(df.iloc[:, 0])).dropna().sort_index()
    if out.empty:
        raise ValueError(f"FRED {series_id}: keine Werte.")
    return out


# Erfahrung im laufenden Programm: erfolgreicher Weg zuerst, Wege ohne Antwort zuletzt (gilt für alle Reihen).
_way_ok: str | None = None
_way_failed: set[str] = set()


def _fetch_urllib(url: str, headers: dict) -> str:
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as resp:
        return resp.read().decode("utf-8")


def _fetch_curl(url: str, headers: dict) -> str:
    exe = shutil.which("curl.exe") or shutil.which("curl")
    if not exe:
        raise FileNotFoundError("curl ist nicht installiert")
    cmd = [exe, "-sS", "--fail", "--max-time", str(int(TIMEOUT_S)), "--compressed"]
    for key, value in headers.items():
        cmd += ["-A", value] if key.lower() == "user-agent" else ["-H", f"{key}: {value}"]
    proc = subprocess.run(cmd + [url], capture_output=True, timeout=TIMEOUT_S + 5)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        if proc.returncode == 28:
            raise TimeoutError(f"curl: The read operation timed out ({err})")
        raise RuntimeError(f"curl Rückgabe {proc.returncode}: {err[:150]}")
    return proc.stdout.decode("utf-8")


def _ordered_ways() -> list[tuple[str, str, dict]]:
    ways = list(FETCH_WAYS)
    ways.sort(key=lambda w: (w[0] != _way_ok, w[0] in _way_failed))   # stabil: sonst Reihenfolge wie FETCH_WAYS
    return ways


def _download(series_id: str) -> tuple[str, int, str]:
    """Lädt die CSV über die Wege aus FETCH_WAYS, bis zu ROUNDS Durchgänge; gibt den geprüften Text, die Zahl der
    Versuche und den erfolgreichen Weg zurück oder wirft den letzten Fehler."""
    global _way_ok
    url = FRED_URL.format(series_id=series_id)
    last_exc: Exception | None = None
    attempt = 0
    for rnd in range(1, ROUNDS + 1):
        for name, kind, headers in _ordered_ways():
            attempt += 1
            t0 = time.perf_counter()
            try:
                text = _fetch_curl(url, headers) if kind == "curl" else _fetch_urllib(url, headers)
                parse_fred_csv(text, series_id)                  # nur prüfen, Ergebnis nicht benötigt
                _way_ok = name
                _way_failed.discard(name)
                return text, attempt, name
            except FileNotFoundError:                             # curl fehlt: Weg stillschweigend überspringen
                attempt -= 1
                continue
            except Exception as exc:                              # noqa: BLE001
                last_exc = exc
                _way_failed.add(name)
                if _way_ok == name:
                    _way_ok = None
                print(f"[info]     FRED {series_id}: Weg „{name}“ fehlgeschlagen nach "
                      f"{time.perf_counter() - t0:.1f} s ({describe_failure(exc)}).")
        if rnd < ROUNDS:
            wait = WAIT_BETWEEN_S[min(rnd - 1, len(WAIT_BETWEEN_S) - 1)]
            print(f"[info]     FRED {series_id}: kein Weg erfolgreich, neuer Durchgang in {wait:g} s.")
            time.sleep(wait)
    if last_exc is None:
        raise RuntimeError("kein Abrufweg verfügbar")
    raise last_exc


def _read_cache(cache: Path, series_id: str) -> pd.Series | None:
    if not cache.exists():
        return None
    try:
        return parse_fred_csv(cache.read_text(encoding="utf-8"), series_id)
    except ValueError:
        return None


def _coverage_info(series_id: str, series: pd.Series, needed_from) -> None:
    """[info], wenn der Aufrufer Werte ab einem Datum braucht, das VOR dem Beginn der Reihe liegt."""
    if needed_from is None:
        return
    needed = pd.Timestamp(needed_from).normalize()
    first = series.index.min()
    if first > needed:
        print(f"[info]     FRED {series_id}: Reihe beginnt erst am {first.date()} "
              f"(angefragt ab {needed.date()}, davor liegen keine Werte vor).")


def load_fred_rate(series_id: str, needed_from=None) -> pd.Series:
    """Zinsreihe (Prozent p. a., Tageswerte) von FRED; Ablauf siehe Modul-Docstring.
    needed_from: optional, ab wann der Aufrufer Werte braucht (nur für die [info]-Meldung)."""
    url = FRED_URL.format(series_id=series_id)
    cache = FRED_CACHE_DIR / f"FRED_{series_id}.csv"
    cached = _read_cache(cache, series_id)
    try:
        text, attempts, way = _download(series_id)
        out = parse_fred_csv(text, series_id)
        if cached is not None and len(out) + SHRINK_TOLERANCE_ROWS < len(cached):
            raise ValueError(f"die geladene Reihe ist kürzer als der Cache ({len(out)} statt {len(cached)} Zeilen)")
        FRED_CACHE_DIR.mkdir(exist_ok=True)
        cache.write_text(text, encoding="utf-8")
        _coverage_info(series_id, out, needed_from)
        if cached is None:
            delta = "Cache neu angelegt"
        elif len(out) > len(cached):
            n_new = len(out) - len(cached)
            delta = f"{n_new} neue Zeile(n) gegen\u00fcber dem Cache"
        else:
            delta = "keine neuen Zeilen gegen\u00fcber dem Cache"
        tries = f" über Weg „{way}“" if way != FETCH_WAYS[0][0] else ""
        if attempts > 1:
            tries += f" nach {attempts} Versuchen"
        print(f"[ok]       FRED {series_id}: Abruf erfolgreich{tries} ({out.index.min().date()} - "
              f"{out.index.max().date()}, {len(out)} Zeilen, {delta}).")
        return out
    except Exception as exc:                                       # noqa: BLE001
        reason = describe_failure(exc)
        if cached is None:
            had_cache = cache.exists()
            raise FredUnavailableError(
                f"FRED-Daten {series_id}: Abruf fehlgeschlagen ({reason}) und "
                + ("der lokale Cache ist ungültig.\n" if had_cache else "lokal ist kein Cache vorhanden.\n")
                + (f"  Was tun: {cache} löschen und später erneut starten, oder\n" if had_cache
                   else "  Was tun: später erneut starten, oder\n")
                + f"  die CSV im Browser von {url} laden\n"
                  f"  und als {cache} speichern.") from None
        last = cached.index.max().date()
        age = (datetime.now().date() - last).days
        note = (f"[warn]     FRED {series_id}: Abruf fehlgeschlagen ({reason}), nutze Cache {cache.name} "
                f"(letzter Wert {last}, {age} Tage alt).")
        if age > STALE_AFTER_DAYS:
            note += " ACHTUNG: Der Cache ist veraltet, die jüngsten Tage fehlen."
        print(note)
        _coverage_info(series_id, cached, needed_from)
        return cached

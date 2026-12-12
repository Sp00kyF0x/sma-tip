"""Ausschüttungen des Canary-ETF (TIP) direkt von iShares.

Quelle ist die Fondsdatei, die die iShares-Produktseite zum Download anbietet.
Daraus wird nur das Blatt "Distributions" gelesen: Record Date, Ex-Date,
Payable Date, Total Distribution. Die Datei ist kein sauberes XML (ein
unmaskiertes "&" im Blatt "Performance"), deshalb wird das Blatt per Muster
ausgelesen statt mit einem XML-Parser.

Der Abruf prüft das Format und die Aktualität. Scheitert eine dieser Prüfungen,
wird ISharesError ausgelöst; canary.py meldet das als Datenquellen-Warnung.
TLS-Prüfung bleibt aktiv.
"""
from __future__ import annotations

import datetime as dt
import html
import re
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

from lib.pfade import data_dir

ISHARES_URL = ("https://www.blackrock.com/varnish-api/blk-one01-product-data/product-data/api/v1/"
               "get-fund-document?appType=PRODUCT_PAGE&appSubType=ISHARES&targetSite=us-ishares"
               "&locale=en_US&portfolioId=239467&component=fundDownload&userType=individual")
CACHE_FILE = data_dir() / "ishares_tip_distributions.xls"   # letzter gültiger Stand, nur für den Notfall
HEADER = ["Record Date", "Ex-Date", "Payable Date", "Total Distribution"]
MIN_ROWS = 100        # seit 2003 monatlich: mehrere hundert Zeilen
MAX_AGE_DAYS = 40     # monatlich: die neueste Zeile darf höchstens so alt sein
TIMEOUT_S = 10        # wie bei FRED; der Timeout gilt je Lesevorgang (curl: für den gesamten Abruf)
ROUNDS = 2            # Durchgänge über alle Wege
WAIT_BETWEEN_S = 3.0  # Wartezeit zwischen den Durchgängen
BROWSER_HEADERS = {   # browserähnlich, wie bei FRED: der Bot-Schutz bewertet die Kopfzeilen mit
    "User-Agent": "Mozilla/5.0 (taa-backtest)",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
    "Accept-Encoding": "identity",
    "Connection": "close",
}
# Wege in der Reihenfolge des ersten Versuchs: (Name, Art, Kopfzeilen). "urllib" = Python, "curl" = curl-Programm.
FETCH_WAYS = (
    ("Python-Standard", "urllib", {}),
    ("Browser-Kopfzeilen", "urllib", BROWSER_HEADERS),
    ("curl-Programm", "curl", {}),
)
_way_ok: str | None = None   # erfolgreicher Weg des letzten Laufs, zuerst versuchen


class ISharesError(Exception):
    """Abruf oder Auslesen der iShares-Datei ist fehlgeschlagen."""


def _fetch_urllib(url: str, headers: dict) -> bytes:
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as resp:  # TLS-Prüfung aktiv
        if resp.status != 200:
            raise ISharesError(f"HTTP-Status {resp.status}")
        return resp.read()


def _fetch_curl(url: str, headers: dict) -> bytes:
    exe = shutil.which("curl.exe") or shutil.which("curl")
    if not exe:
        raise FileNotFoundError("curl ist nicht installiert")
    cmd = [exe, "-sS", "--fail", "-L", "--max-time", str(TIMEOUT_S), "--compressed"]  # ohne -k: TLS bleibt aktiv
    for key, value in headers.items():
        cmd += ["-A", value] if key.lower() == "user-agent" else ["-H", f"{key}: {value}"]
    proc = subprocess.run(cmd + [url], capture_output=True, timeout=TIMEOUT_S + 5)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise ISharesError(f"curl Rückgabe {proc.returncode}: {err[:150]}")
    return proc.stdout


def _ordered_ways() -> list[tuple[str, str, dict]]:
    ways = list(FETCH_WAYS)
    ways.sort(key=lambda w: w[0] != _way_ok)   # stabil: erfolgreicher Weg zuerst
    return ways


def _download(url: str = ISHARES_URL) -> tuple[bytes, int]:
    """Lädt die Datei über die Wege aus FETCH_WAYS, bis zu ROUNDS Durchgänge. Gibt Bytes und Zahl der
    Versuche zurück oder wirft ISharesError mit dem letzten Grund."""
    global _way_ok
    last_exc: Exception | None = None
    attempt = 0
    for rnd in range(1, ROUNDS + 1):
        for name, kind, headers in _ordered_ways():
            attempt += 1
            t0 = time.perf_counter()
            try:
                raw = _fetch_curl(url, headers) if kind == "curl" else _fetch_urllib(url, headers)
                parse_distributions(raw)               # Format prüfen, bevor der Weg als gut gilt
                _way_ok = name
                return raw, attempt
            except FileNotFoundError:                   # curl fehlt: Weg überspringen
                attempt -= 1
                continue
            except ISharesError as exc:
                last_exc = exc
            except Exception as exc:                    # noqa: BLE001 - Netzfehler, Timeouts
                last_exc = exc
            print(f"[info] iShares: Weg „{name}“ fehlgeschlagen nach {time.perf_counter() - t0:.1f} s "
                  f"({last_exc}).")
        if rnd < ROUNDS:
            print(f"[info] iShares: kein Weg erfolgreich, neuer Durchgang in {WAIT_BETWEEN_S:g} s.")
            time.sleep(WAIT_BETWEEN_S)
    raise ISharesError(f"Download fehlgeschlagen nach {attempt} Versuchen ({last_exc})")


def parse_distributions(raw: bytes) -> dict[dt.date, float]:
    """Liest das Blatt "Distributions" und gibt {Ex-Datum: Betrag je Anteil} zurück
    (Ausschüttungen mit Betrag 0 sind enthalten). Prüft Kopfzeile, Zeilenzahl,
    Datumsformat und Beträge."""
    text = raw.decode("utf-8", errors="replace")
    m = re.search(r'<ss:Worksheet ss:Name="Distributions">(.*?)</ss:Worksheet>', text, re.S)
    if not m:
        raise ISharesError("Blatt 'Distributions' nicht gefunden (Format geändert?)")
    rows: list[list[str]] = []
    for row in re.findall(r"<ss:Row[^>]*>(.*?)</ss:Row>", m.group(1), re.S):
        values = []
        for cell in re.findall(r"<ss:Cell[^>]*>(.*?)</ss:Cell>", row, re.S):
            d = re.search(r"<ss:Data[^>]*>(.*?)</ss:Data>", cell, re.S)
            values.append(html.unescape(d.group(1).strip()) if d else "")
        rows.append(values)
    if not rows or rows[0][:4] != HEADER:
        found = rows[0][:4] if rows else "keine Zeilen"
        raise ISharesError(f"Kopfzeile geändert: {found}")
    out: dict[dt.date, float] = {}
    for r in rows[1:]:
        if len(r) < 4 or not r[1]:
            continue
        try:
            ex = dt.datetime.strptime(r[1], "%b %d, %Y").date()
            amount = float(r[3]) if r[3] else 0.0
        except ValueError as exc:
            raise ISharesError(f"Zeile nicht lesbar: {r[:4]} ({exc})") from None
        out[ex] = amount
    if len(out) < MIN_ROWS:
        raise ISharesError(f"Nur {len(out)} Zeilen gelesen (erwartet mindestens {MIN_ROWS})")
    return out


def fetch_distributions(path: str | None = None, today: dt.date | None = None) -> tuple[dict[dt.date, float], str | None]:
    """Holt die Ausschüttungen (oder liest eine lokale Datei) und prüft die Aktualität: die neueste Zeile darf
    nicht älter als MAX_AGE_DAYS sein. Gibt (Ausschüttungen, Hinweis) zurück. Der Hinweis ist None, wenn der
    Abruf gelungen ist; sonst steht darin, dass der letzte gespeicherte Stand verwendet wurde (mit Datum).
    Ohne Abruf und ohne Cache wird ISharesError ausgelöst. Der Cache ändert sich nur bei einem gelungenen Abruf."""
    today = today or dt.date.today()
    if path:
        raw = Path(path).read_bytes()
        dist = parse_distributions(raw)
        _check_fresh(dist, today)
        return dist, None
    try:
        raw, attempts = _download()
        dist = parse_distributions(raw)
        _check_fresh(dist, today)
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_bytes(raw)
        return dist, None
    except ISharesError as exc:
        reason = str(exc)
    if CACHE_FILE.exists():
        try:
            dist = parse_distributions(CACHE_FILE.read_bytes())
            _check_fresh(dist, today)
            return dist, (f"iShares nicht abrufbar ({reason}) - letzter gespeicherter Stand "
                          f"mit neuester Zeile vom {max(dist)} verwendet")
        except ISharesError as cache_exc:
            reason = f"{reason}; Cache unbrauchbar: {cache_exc}"
    raise ISharesError(reason)


def _check_fresh(dist: dict[dt.date, float], today: dt.date) -> None:
    newest = max(dist)
    if (today - newest).days > MAX_AGE_DAYS:
        raise ISharesError(f"Neueste Zeile vom {newest} ist veraltet")

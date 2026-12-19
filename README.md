# SMA-TIP: steuerbewusste taktische Allokation

**SMA-TIP** ist ein regelbasiertes Signal, das börsentäglich sagt, ob ein (gehebelter) Aktien-ETF
oder Tagesgeld gehalten werden soll. Das Repository enthält

- das **Live-Signal** (`canary.py`), das nach US-Börsenschluss läuft und eine Push-Nachricht schickt,
- einen **Backtest** mit deutscher Steuerlogik (`backtest.py`, rein synthetisch),
- ein Werkzeug für die **Depotauswertung** (`stats.py`),
- die **zentralen Strategie-Parameter** (`strategie.toml`), die Live-Signal und Backtest gemeinsam nutzen.

> **Hinweis:** Dies ist ein Entscheidungshilfe-Projekt und keine Anlageberatung.
> Alle Ergebnisse beruhen auf historischen Daten und einem vereinfachten Modell.
> Qualitative Aussagen (Richtung, Rangfolge) sind belastbarer als exakte Zahlen.
> Hebelprodukte können hohe Verluste erzeugen (im Backtest bis fast 60 % Drawdown).

---

## Auf einen Blick

![2x: SMA-TIP, TIP, SMA und Buy & Hold nach Steuern, darunter der Drawdown von SMA-TIP und TIP](docs/img/vergleich_2x.png)

- Mit einem 2x gehebelten S&P 500 kam SMA-TIP von Dezember 2004 bis Dezember 2026 nach deutschen Steuern auf
  **23,0 % CAGR** gegenüber 17,4 % bei Buy & Hold (16,3 %, wenn Buy & Hold am Ende verkauft und den aufgeschobenen
  Gewinn versteuert), bei einem Max. Drawdown von −59 % statt −82 %.
- SMA-TIP wechselt nur rund **2-mal pro Jahr** zwischen Aktien-ETF und Tagesgeld. Das ist der Hauptgrund, warum es
  unter der deutschen Abgeltungsteuer klar vor dem reinen TIP-Signal liegt (19,6 %, rund 6 Wechsel pro Jahr).
  Vor Steuern liegen beide fast gleichauf.
- Der Vorteil entsteht in wenigen Krisen (2008, 2016, 2018, 2020, 2022). In Erholungsjahren wie 2019 und 2023 liegt
  Buy & Hold vorn.

---

## Die Strategie

### Idee in einem Satz

Man ist investiert (**RISK**), solange *mindestens eines* von zwei Signalen grünes Licht gibt,
und geht erst ins Tagesgeld, wenn *beide* schlecht stehen.

### Die zwei Signale

| Signal | Regel | Rolle |
|---|---|---|
| **TIP-Canary** | 13612U-Momentum des ETFs `TIP` (inflationsgeschützte US-Anleihen) **> 0** → RISK | Makro-Frühwarnung über Zinsen und Inflation |
| **Trend (SMA)** | Schlusskurs des `^NDX` (Nasdaq 100) gegen seinen 200-Tage-Durchschnitt, mit Band: RISK endet bei Kurs ≤ SMA × 1,007, beginnt wieder bei Kurs > SMA × 1,02 | klassischer Trendfilter |

**13612U-Momentum** (Keller): Mittelwert der Kursänderungen über 1, 3, 6 und 12 Monate,
gerechnet in Handelstagen (21/63/126/252):

```
Score = 1/4 · [ (P0/P21 − 1) + (P0/P63 − 1) + (P0/P126 − 1) + (P0/P252 − 1) ]
```

### Kombination („Hybrid“, SMA-TIP)

```
Regime = RISK       wenn TIP-Signal = RISK  ODER  SMA-Signal = RISK
Regime = DEFENSIV   nur wenn beide Signale nicht RISK melden (gehalten wird dann Tagesgeld)
```

Die ODER-Verknüpfung ist der Kern: Das Trendsignal wirkt praktisch nur dann, wenn das
TIP-Signal bereits defensiv ist. Dadurch wechselt der Hybrid mit etwa **2 Wechseln pro Jahr**
deutlich seltener als die Einzelsignale (TIP rund 6, SMA rund 3,5).

### Wie die zwei Signale zusammenwirken

`backtest.py` teilt alle Handelstage nach dem Zustand der beiden Signale in vier Gruppen und misst, wie sich das
2x-Asset (S&P 500) in jeder Gruppe entwickelt hat (vor Steuern und Kosten, Dez. 2004 bis Nov. 2026):

| TIP-Signal | Nasdaq 100 gegen SMA200 | Anteil der Zeit | Rendite p. a. (2x) | SMA-TIP hält |
|---|---|---|---|---|
| Risk | darüber | 58 % | +27 % | Aktien-ETF |
| Risk | darunter | 14 % | **+84 %** | Aktien-ETF |
| Defensiv | darüber | 17 % | +6 % | Aktien-ETF |
| Defensiv | darunter | 10 % | **−54 %** | Tagesgeld |

Die Tabelle erklärt die ODER-Regel:
- Nur wenn **beide** Signale schlecht stehen, wird es gefährlich. In diesen 10 % der Zeit lagen die großen Verluste
  (2008, Anfang 2016, Ende 2018, März 2020, 2022). Genau dann hält SMA-TIP Tagesgeld.
- Das **TIP-Signal** wird oft schon nach einem Crash wieder positiv, während der Index noch unter seiner SMA liegt.
  Diese Phasen waren die stärksten überhaupt (+84 % p. a., meist frühe Erholungen). Eine reine SMA-Strategie
  verpasst sie.
- Meldet nur TIP Gefahr, der Trend ist aber intakt, ging es im Schnitt leicht aufwärts (+6 % p. a.). Hier
  auszusteigen, wie es das reine TIP-Signal tut, bringt wenig und kostet Wechsel und damit Steuern.

### Whipsaw-Filter (Bestätigung)

Ein neues Signal gilt erst nach mehreren aufeinanderfolgenden Handelstagen als bestätigt:

| Signal | Weg von RISK | Hin zu RISK |
|---|---|---|
| TIP | 1 Tag | 2 Tage |
| SMA | 1 Tag | 2 Tage |

Warum zwei Tage beim Wiedereinstieg, steht unter [Übrige Parameter](#übrige-parameter).

### Band um die SMA

Das SMA-Signal hat ein Band (Hysterese), das **vor** dem Whipsaw-Filter wirkt:

```
RISK -> nicht RISK   sobald Schlusskurs <= SMA200 x 1,007   (höchstens 0,7 % über der SMA)
nicht RISK -> RISK   sobald Schlusskurs >  SMA200 x 1,020   (mehr als 2 % über der SMA)
dazwischen           bleibt der vorherige Zustand
```

Der Ausstieg kommt also etwas vor dem Unterschreiten der SMA, der Wiedereinstieg erst mit Abstand darüber. Das verhindert
viele Fehleinstiege knapp über der SMA. Herleitung und Grenzen stehen unter [Wahl des Bandes](#wahl-des-bandes).
Die Werte stehen in `strategie.toml` (`band_ausstieg_pct = -0.7`, `band_einstieg_pct = 2.0`); 0/0 schaltet das Band aus.
`canary.py` zeigt im Fazit den Indexstand, ab dem der nächste Schlusskurs die Schwelle erreicht (für einen Kursalarm).

### Was gehalten wird

- **RISK:** ein 2x-ETF aus der Kandidatenliste in `canary.py` (`RISK_TICKERS`: S&P 500, MSCI USA, MSCI World,
  MSCI ACWI). Gewählt wird **einmal zu Beginn der Risk-Phase** der Kandidat mit dem höchsten 13612U-Momentum (wie beim
  TIP-Signal); gehalten wird er bis zum Ende der Phase.
- **DEFENSIV:** Tagesgeld. Der Backtest verzinst es mit dem EZB-Einlagensatz abzüglich 0,25 % (nie unter 0 %).
  Defensiv-ETFs lohnen sich bei den vielen kurzen Phasen und den Spreads nicht (siehe
  [Übrige Parameter](#übrige-parameter)).

Der Pool enthält nur 2x-Produkte, weil die Kandidaten ohne Hebel-Anpassung verglichen werden: Ein 1x-Produkt würde nach
Crashs bevorzugt und in der Erholung viel Rendite kosten. Die Auswahl hat insgesamt wenig Einfluss, die Kandidaten sind
sehr ähnlich. Alle Backtests verwenden deshalb ein festes S&P-500-Asset.

### Ausführung

`canary.py` läuft nach US-Börsenschluss (Sicherheitspuffer bis 16:05 New Yorker Zeit). Das mit dem **heutigen**
Schlusskurs bestätigte Regime ist die Grundlage für die Order am Abend. Im Backtest wirkt das Signal von Tag *d−1* an
Tag *d* (kein Look-Ahead).

Die Ausgabe nennt als „Gehalten“ den Kandidaten, der zu Beginn der laufenden Risk-Phase vorn lag. Den Phasenbeginn leitet
das Script bei jedem Lauf aus der Regime-Historie ab, es speichert keinen Zustand. Im Regime DEFENSIVE wird das Momentum
der Kandidaten nur zur Information angezeigt.

Die Push-Nachricht nennt im Titel das Regime (bei einem Wechsel „Wechsel zu …“), darunter je Signal Wert und Zustand
und bei RISK das gehaltene Asset. Der Wert ist der Abstand zur maßgeblichen Schwelle, die Grenze liegt
also bei beiden Signalen bei 0: bei TIP das Momentum, bei SMA der Abstand des Nasdaq-100 zu seiner SMA200 abzüglich der
Bandschwelle (bei RISK +0,7 %, bei DEFENSIVE +2,0 %). Bei einem Wechsel im Aufbau gilt schon die Schwelle des neuen
Zustands: Nach einem ersten Schluss über +2,0 % reicht am zweiten Tag ein Schluss über +0,7 % (das Band wirkt vor dem
Bestätigungsfilter). Weil die Schwelle mit dem Zustand wechselt, springt der SMA-Wert dabei, auch wenn sich der Index
kaum bewegt.
Liegt heute ein anderer Kandidat vorn, steht er mit seinem Vorsprung im Momentum dabei (nur zur Information).

TIP-Ausschüttungen: Yahoo listet eine Ausschüttung meist am Ex-Tag, rechnet sie aber manchmal erst Tage später in den
angepassten Schlusskurs ein. Bis dahin wäre das TIP-Momentum um etwa die Ausschüttungsrendite zu niedrig (im Dezember
2026 rund 0,7 Prozentpunkte über eine Woche). `canary.py` prüft deshalb die Ausschüttungen der letzten 45 Tage und
bereinigt die Kurse vor dem Ex-Tag selbst, wenn sie noch nicht eingerechnet sind (nur für den Lauf, nichts wird
gespeichert). Die Beträge kommen bei jedem Lauf direkt von iShares (`lib/ishares.py`, Blatt „Distributions“ der
Fondsdatei), Yahoo ergänzt. Stimmen beide Quellen nicht überein, gelten die iShares-Beträge. Abweichungen,
Ausfälle und unlesbare Dateien erscheinen als Datenquellen-Warnung: Die Push-Nachricht hat dann die Priorität 4 und
den Titel „Datenquelle prüfen“. Die Bereinigung selbst steht als `[info]`-Zeile im Protokoll. Eine Ausschüttung, die
weder iShares noch Yahoo listet, wird nicht erkannt.

Beispiel:

```
DEFENSIVE: Tagesgeld
TIP: −0,85 % · DEFENSIVE
SMA: +1,64 % · DEFENSIVE (Tag 1/2)
```

---

## Ergebnisse des Backtests

Quelle: `backtest.py`, Zeitraum 7. Dezember 2004 (erstes TIP-Signal) bis 18. Dezember 2026.
Das Risk-Asset ist ein synthetischer S&P 500 aus `SPY` in EUR, 2x mit Hebel in EUR wie `18MF.DE` bzw. 1x wie `SXR8.DE`
(Kalibrierung siehe [unten](#kalibrierung-des-hebel-modells)). Risk-off-Phasen als Tagesgeld, Spreads modelliert.
„Nach Steuern“ heißt: Abgeltungsteuer bei jedem Verkauf (nach 30 % Teilfreistellung) und Vorabpauschale;
„vor Steuern“ rechnet beides heraus. Verglichen werden SMA-TIP, die beiden Einzelsignale (TIP, SMA) und Buy & Hold (B&H).

### Übersicht

| | CAGR nach Steuern | nach Verkauf am Ende | CAGR vor Steuern | Steuerlast | Max. Drawdown | Sortino | Wechsel pro Jahr |
|---|---|---|---|---|---|---|---|
| **2x SMA-TIP** | **23,0 %** | 23,0 % | 26,8 % | −3,8 PP | −59,0 % | 1,11 | 2,0 |
| 2x TIP | 19,6 % | 19,6 % | 25,1 % | −5,5 PP | −58,4 % | 1,04 | 6,3 |
| 2x B&H | 17,4 % | 16,3 % | 17,5 % | −0,1 PP | −81,7 % | 0,85 | – |
| 2x SMA | 12,7 % | 12,7 % | 16,3 % | −3,6 PP | −54,5 % | 0,81 | 3,5 |
| **1x SMA-TIP** | **12,6 %** | 12,6 % | 15,1 % | −2,5 PP | −32,3 % | 1,10 | 2,0 |
| 1x B&H | 11,2 % | 10,4 % | 11,5 % | −0,3 PP | −51,4 % | 0,90 | – |
| 1x TIP | 11,1 % | 11,1 % | 14,1 % | −3,0 PP | −31,7 % | 1,07 | 6,3 |
| 1x SMA | 7,5 % | 7,5 % | 9,6 % | −2,1 PP | −28,5 % | 0,84 | 3,5 |

„Nach Verkauf am Ende“: CAGR nach einem Verkauf am letzten Tag, also mit der Steuer auf alle noch nicht versteuerten
Gewinne. Sie unterscheidet sich hier nur bei Buy & Hold, weil die drei Strategien am Ende im Tagesgeld stehen (Verkauf
am 4. November 2026, Gewinne versteuert). Die Steuerlast ist die Differenz ohne Verkauf am Ende (siehe
[Steuern](#warum-die-steuern-den-unterschied-machen)). Max. Drawdown und Sortino jeweils nach Steuern. Sortino = annualisierte Rendite geteilt durch die Abwärtsschwankung (nur
Tage mit Verlust zählen als Risiko). Er passt besser zu einer Strategie, die gezielt Verluste vermeiden will, als der
Sharpe-Wert, der auch Aufwärtsschwankungen bestraft (der steht weiter in der Ausgabe von `backtest.py`).
Ein Wechsel ist ein Übergang Aktien-ETF ↔ Tagesgeld; jeder zweite Wechsel ist ein Verkauf.

### 2x gehebelt (Hauptfall)

Die Grafik steht oben unter [Auf einen Blick](#auf-einen-blick): oben der Depotverlauf ab 10.000 € (logarithmisch),
darunter der Drawdown von SMA-TIP und TIP; grün hinterlegt die Risk-Phasen, rot die Tagesgeld-Phasen von SMA-TIP.

- **Wo der Vorsprung entsteht:** In 11 von 23 Kalenderjahren (2004 und 2026 angebrochen) sind SMA-TIP und Buy & Hold
  identisch, weil SMA-TIP durchgehend investiert war. Die Unterschiede kommen aus wenigen Phasen: 2008 (+23 PP gegenüber
  B&H), 2009 (+15), 2016 (+33), 2018 (+17), 2020 (+26) und 2022 (+32). Am deutlichsten ist das 2008/09 zu sehen:
  Buy & Hold fällt auf rund ein Drittel des Startwerts, SMA-TIP auf rund 70 %.
- **Wo er verloren geht:** In Erholungen nach einem Fehlsignal liegt Buy & Hold vorn, am deutlichsten 2019 (−10 PP)
  und 2023 (−16 PP).
- Die Jahreswerte sind nach Steuern auf Liquidationsbasis gerechnet (Einstand 1.1., gedachter Verkauf am Jahresende,
  siehe [Modellannahmen](#modellannahmen-des-backtests)). So zählt die Steuer im Jahr, in dem der Gewinn entsteht, und nicht erst
  im Jahr eines Verkaufs.
- **Drawdown:** Der größte Verlust von SMA-TIP (−59 %) fällt in die Finanzkrise 2008, als TIP und Trend erst spät
  gemeinsam drehten. Schnelle Crashs wie im März 2020 oder April 2025 treffen auch SMA-TIP fast voll (rund −40 %), weil
  die Signale erst nach dem Absturz drehen. Schützen kann die Strategie vor allem in längeren Abwärtsphasen wie 2008/09
  und 2022.
- **TIP allein** verläuft vor Steuern fast gleich (siehe [Steuern](#warum-die-steuern-den-unterschied-machen)), zahlt
  aber bei rund 6 Wechseln pro Jahr deutlich mehr Steuern.
- **SMA allein** liegt mit 12,7 % klar unter Buy & Hold: Es verpasst die frühen Erholungen (siehe
  [Zusammenwirken](#wie-die-zwei-signale-zusammenwirken)).

### 1x ungehebelt

![1x: SMA-TIP, TIP, SMA und Buy & Hold nach Steuern, darunter der Drawdown von SMA-TIP und TIP](docs/img/vergleich_1x.png)

- Ohne Hebel ist der Vorsprung kleiner: SMA-TIP 12,6 % gegen 11,2 % bei Buy & Hold (10,4 % nach Verkauf am Ende).
  Der Drawdown halbiert sich aber fast (−32 % statt −51 %), der Sortino steigt von 0,90 auf 1,10.
- Das reine TIP-Signal landet nach Steuern auf dem Niveau von Buy & Hold (11,1 %; nach Verkauf am Ende liegt
  Buy & Hold dahinter), vor Steuern liegt es 1 PP hinter SMA-TIP.
- Der Hebel verstärkt beides: die vermiedenen Verluste in Krisen und die Kosten jedes Fehlsignals. Deshalb ist der
  Vorsprung von SMA-TIP mit 2x deutlich größer.

### Warum die Steuern den Unterschied machen

![CAGR vor und nach deutschen Steuern je Strategie, 2x und 1x](docs/img/steuerwirkung.png)

In Deutschland wird ein Kursgewinn erst beim Verkauf besteuert (Abgeltungsteuer 26,375 %, bei Aktienfonds nach 30 %
Teilfreistellung also rund 18,5 % des Gewinns). Wer selten verkauft, lässt die Steuer länger im Depot arbeiten
(Steuerstundung). Dazu kommt jährlich die Vorabpauschale, die aber klein ist.

- **SMA-TIP gegen TIP:** Vor Steuern liegen beide nah beieinander (2x: 26,8 % gegen 25,1 %, Sortino beide 1,27;
  1x: 15,1 % gegen 14,1 %). Nach Steuern wächst der Abstand deutlich (2x: 3,4 statt 1,7 PP, also doppelt so groß;
  1x: 1,5 statt 1,0 PP). TIP verkauft rund dreimal so oft und verliert dadurch 5,5 PP CAGR an Steuern, SMA-TIP nur 3,8 PP. Der Hauptvorteil
  der Kombination gegenüber TIP allein ist also nicht ein besseres Timing, sondern die geringere Zahl an Verkäufen.
- **SMA-TIP gegen Buy & Hold:** Hier wirkt es umgekehrt. Buy & Hold verkauft nie und zahlt im Backtest nur die
  Vorabpauschale (−0,1 bis −0,3 PP). Der Vorsprung von SMA-TIP schrumpft mit Steuern deshalb von 9,3 auf 5,6 PP (2x)
  bzw. von 3,6 auf 1,4 PP (1x). Er bleibt aber in beiden Fällen klar, bei deutlich kleinerem Drawdown.
- **Endbewertung:** Die Kennzahlen bewerten das Depot am Ende ohne Verkauf. Bei Buy & Hold steckt darin der gesamte
  Gewinn seit 2004 als noch nicht versteuerte Reserve; bei SMA-TIP nur der Gewinn seit dem letzten Wiedereinstieg (zum
  Stichtag keiner, weil SMA-TIP im Tagesgeld steht). Nach einem Verkauf am Ende fällt 2x Buy & Hold von 17,4 % auf
  16,3 %, 1x von 11,2 % auf 10,4 %; der Vorsprung von SMA-TIP wächst auf 6,7 bzw. 2,2 PP. Beide Werte sind Grenzen:
  Wer nie verkauft, behält den Stundungsvorteil ganz; wer alles auf einmal verkauft, verliert ihn ganz. Eine
  schrittweise Entnahme liegt dazwischen (beim Teilverkauf gelten in Deutschland die ältesten Anteile als zuerst
  verkauft, bei Buy & Hold also die mit den höchsten Gewinnen).

Für ein Depot ohne laufende Besteuerung (etwa ein steuerlich gefördertes Altersvorsorgedepot) zeigt die Spalte
„vor Steuern“ das passende Bild: SMA-TIP und TIP sind dort fast gleichwertig, der Abstand zu Buy & Hold ist größer.

### Sensitivität: Hebel in USD

Mit Hebel in USD (wie `DBPG.DE`, Wechselkurs wirkt einfach statt doppelt, Finanzierung zum US-Zins) erreicht 2x SMA-TIP
21,5 % gegen 15,0 % bei Buy & Hold (+6,5 PP, Max. Drawdown −57 % gegen −83 %). Die Hebelwährung verschiebt vor allem
einzelne Jahre (etwa 2020: +37 statt +26 PP, 2016: +26 statt +33 PP gegenüber Buy & Hold); der Vorsprung bleibt in
derselben Größenordnung wie im Hauptfall (+5,6 PP). Spreads spielen bei rund 2 Wechseln pro Jahr praktisch keine Rolle.

---

## Wahl der Parameter

### Kalibrierung des Hebel-Modells

**Warum ein synthetisches Asset?** Europäische ETFs werden zum Xetra-Schluss (17:30) bewertet, das Signal entsteht aber
erst zum US-Schluss. Zum Xetra-Schluss sind nur rund 61–63 % der US-Tagesbewegung eingepreist. Ein Backtest mit echten
ETF-Kursen „verkauft“ deshalb teils zu Kursen, die die Verluste des Abends noch nicht enthalten, und ist zu optimistisch
(2x rund 1,5 PP CAGR zu hoch). Der synthetische Kurs am US-Schluss entspricht einer Ausführung im
Abendhandel. Außerdem reicht er bis 2004 (und für die reine SMA bis 1993) zurück.

**Wie kalibriert wird** (`analyse/kalibrierung_hebel.py`, wöchentliche Daten 2011–2026): Für jeden realen ETF wird das
Verhältnis zum täglich gehebelten, in EUR umgerechneten `SPY` gebildet. Dessen Abdrift ergibt die Kosten:
fixe Kosten pro Jahr plus Finanzierung (Hebel − 1) × Zins.

| ETF | Modell | Fixe Kosten p. a. | Zinsdurchleitung | Wechselkurs-Koeffizient (monatlich) |
|---|---|---|---|---|
| `18MF.DE` (Amundi MSCI USA 2x) | Hebel in EUR, Euro-Zins | 1,20 % | 0,96 | 2,05 → Wechselkurs wird mitgehebelt |
| `DBPG.DE` (Xtrackers S&P 500 2x) | Hebel in USD, US-Zins | 1,58 % | 0,76 | 1,08 → Wechselkurs wirkt einfach |
| `SXR8.DE` (iShares S&P 500) | 1x | 0,25 % | – | 1,00 |

![Verhältnis realer ETF zur Brutto-Reihe mit Kostenmodell, je ETF und Hypothese](docs/img/kalibrierung_verhaeltnis.png)

Die blaue Linie ist der reale ETF relativ zum gehebelten SPY, gestrichelt das Kostenmodell. Für `18MF.DE` passt die
EUR-Hypothese (Streuung 2,1 %) klar besser als die USD-Hypothese (4,8 %), für `DBPG.DE` umgekehrt (1,9 % gegen 5,4 %).
Bei `18MF.DE` liegt der reale ETF meist über dem Modell: Die 1,20 % enthalten auch die Indexlücke MSCI USA gegen
S&P 500 und sind auf SPY-Basis eher konservativ. Vor 2011 gibt es keine Kalibrierung; dort gelten dieselben Parameter
als Annahme.

### Wahl des Bandes

**Ergebnis:** Ausstieg bei −0,7 %, Wiedereinstieg bei +2,0 % (Kurs relativ zur SMA200). In der reinen SMA-Strategie
bringt das Band 1993–2026 +1,85 PP CAGR, senkt die Zahl der Wechsel von 169 auf 125 und den Max. Drawdown von −41 % auf
−38 %. Im gehandelten SMA-TIP sind es +1,3 PP nach Steuern.

**Bestimmt auf der reinen SMA-Strategie.** Im Hybrid entscheidet das SMA-Signal nur, wenn TIP schon defensiv steht.
Mit und ohne Band unterscheiden sich dort nur rund ein Dutzend Situationen in 6 von 22 Jahren. Das ist zu wenig, um
Schwellen zu wählen, denn jede einzelne Situation verschiebt das Ergebnis sprunghaft. Die reine SMA-Strategie (2x mit
Hebel in USD, so reicht das Modell bis 1993 zurück) hat 77 solcher Ereignisse in 27 Jahren. Gerechnet wird ohne Steuern,
damit sich die Beiträge der Ereignisse exakt addieren. Der Hybrid dient danach als Gegenprobe.

#### Ein breites Plateau

`analyse/plateau_band.py` rechnet für jede Kombination aus Ausstiegs- und Einstiegsschwelle einen vollständigen Backtest.

![Plateau der reinen SMA-Strategie: CAGR-Differenz zum Standard ohne Band für alle Kombinationen aus Ausstieg und Einstieg](docs/img/band_plateau.png)

Jede Zelle zeigt den CAGR-Unterschied zum Standard ohne Band (Quadrat oben links, 13,0 % CAGR); der Stern ist das
gewählte Band.

- 89 % aller Kombinationen schlagen den Standard, im Schnitt um +0,6 PP. Schädlich wird das Band erst bei einem
  Ausstieg unterhalb von etwa −1,7 %.
- Das gewählte Band liegt im stärksten Bereich. Mit Steuern liegt das Plateau an derselben Stelle (+1,6 PP).

#### Nicht von wenigen Ereignissen abhängig

Benachbarte Zellen sind keine unabhängigen Belege, denn sie unterscheiden sich von der Referenz meist in denselben
Situationen. `analyse/ereignisse_band.py` zerlegt den Vorteil deshalb in einzelne Ereignisse: jede Phase, in der Band
und Referenz verschieden positioniert sind.

![Band-Vorsprung über die Zeit und Beitrag je Ereignis, gewähltes Band −0,7/+2,0 und Spanne des Plateau-Bereichs](docs/img/band_ereignisse.png)

Oben der aufsummierte Vorsprung des gewählten Bandes (blau) und die Spanne aller Kombinationen im Plateau-Bereich (grau),
unten der Beitrag jedes Ereignisses.

- **Überwiegend positiv:** 51 von 77 Ereignissen gingen für das Band aus (66 %). Wäre das Band nutzlos, wäre jedes
  Ereignis ein Münzwurf; so viele positive Ereignisse kämen dann nur mit 0,3 % Wahrscheinlichkeit zustande
  (Vorzeichentest, p = 0,003).
- **Auch ohne die größten Treffer:** Ohne die 3 besten Ereignisse bleiben +0,9 von +1,6 log-PP pro Jahr, ohne das beste
  Jahr (2011) +1,25 PP.
- **Aber konzentriert:** Die besten 3 Ereignisse tragen 43 % des Vorteils, die besten 5 rund zwei Drittel (August und
  September 2011, Oktober 2018, August 2015, Juni 2008). Von 1994 bis 2000 lag das Band zeitweise hinten.
- **Plateau-Bereich:** Alle 285 Kombinationen von Ausstieg −0,4 bis −1,1 und Einstieg +1,5 bis +2,4 teilen sich nur 82
  Ereignisse. In 93 % dieser Kombinationen bleibt der Vorteil auch ohne die 3 besten Ereignisse positiv, in 69 % ist der
  Vorzeichentest signifikant.

<details>
<summary>Ereignis-Prüfung für alle Kombinationen (Anteil positiver Ereignisse, Vorsprung ohne die 3 besten, Vorzeichentest)</summary>

![Ereignis-Stabilität: Anteil positiver Ereignisse, Vorsprung ohne die 3 besten, Vorzeichentest](docs/img/band_ereignis_raster.png)

Raster mit Schritt 0,05; gepunktet ist der Plateau-Bereich.

</details>

#### Warum genau −0,7/+2,0

Damit einzelne Ereignisse nicht den Ausschlag geben, wird der Vorsprung über die Nachbarn (±0,2) gemittelt:

| Ausstieg (Einstieg +2,0) | −0,5 | −0,6 | **−0,7** | −0,8 | −1,0 |
|---|---|---|---|---|---|
| Vorsprung gemittelt (PP) | +1,41 | +1,56 | **+1,55** | +1,42 | +1,07 |
| Vorzeichentest p | 0,001 | 0,004 | **0,003** | 0,011 | 0,073 |

| Einstieg (Ausstieg −0,7) | +1,5 | +1,9 | **+2,0** | +2,1 | +2,5 |
|---|---|---|---|---|---|
| Vorsprung gemittelt (PP) | +1,06 | +1,50 | **+1,55** | +1,58 | +1,34 |
| Vorzeichentest p | 0,017 | 0,006 | **0,003** | 0,006 | 0,070 |

Der Ausstieg ist bei −0,6 bis −0,7 am stärksten. −0,5 hat zwar den kleinsten p-Wert, gemittelt aber weniger Vorsprung;
tiefer als −0,8 wird der Vorteil schwächer und weniger belastbar. Der Einstieg liegt auf einem breiten Rücken von
+1,9 bis +2,2. Ein „besseres“ Feld aus dem feinen Raster zu wählen, hieße auf denselben Daten nachzuoptimieren; die Werte
bleiben deshalb −0,7/+2,0.

#### Gegenprobe im Hybrid

Im gehandelten SMA-TIP (2x, nach Steuern, 2004–2026) bringt das Band +1,3 PP (23,0 % statt 21,8 %), bei 43 statt 47
Wechseln und unverändertem Drawdown. 95 % aller Kombinationen liegen vor dem Standard.

![Gegenprobe im Hybrid SMA-TIP: CAGR-Differenz zum Standard ohne Band, nach Steuern](docs/img/band_hybrid.png)

Die Karte zerfällt in Blöcke, weil im Hybrid nur wenige Ereignisse zählen. Zwischen Ausstieg −0,6 und −0,7 liegt eine
Stufe von rund 0,5 PP, die ein einziges Ereignis auslöst (der Kurs lag einmal zwischen SMA × 1,006 und SMA × 1,007).
Darunter ist die Karte bis −1,1 flach, beim Einstieg von +1,9 bis +2,4. Das gewählte Band liegt mit +1,26 PP nahe am
Höchstwert (+1,30 PP bei −0,2/+0,9). Sich nach dieser Karte zu richten, hieße auf einzelne Ereignisse zu optimieren.

#### Was zu erwarten ist

Die Richtung des Effekts ist belastbar, seine Höhe nicht. Die Werte standen fest, bevor der Zeitraum 1993–2004 geprüft
wurde, den kein Test zuvor gesehen hatte. Dort brachte das Band nur +0,7 PP CAGR, ohne das beste Jahr etwa 0. Realistisch ist
eher der Durchschnitt des Plateaus, im Hybrid etwa +0,5 bis +1 PP CAGR, als der Bestwert.

### Übrige Parameter

**Übernommen:**
- **SMA200:** Geprüft wurden Längen von 100 bis 300 Tagen, jede mit einem eigenen Band. Kürzere SMAs als etwa
  180 Tage sind in der reinen SMA-Strategie mit jedem Band deutlich schlechter (−2 bis −5 PP CAGR). Längere liegen dort
  leicht vorn, verdanken das aber allein den Jahren vor 2010; im Hybrid kosten sie 0,5 bis 2,5 PP. 200 schneidet in
  beiden gut ab. Sucht man bei SMA200 das Band frei, ergibt sich wieder −0,75/+2,0.
- **Zwei Tage Bestätigung beim SMA-Wiedereinstieg (b=2):** In der reinen SMA-Strategie 1993–2026 liegt b=2 in 254 von
  336 Bandkombinationen vor b=1, im Plateau-Bereich in 95 % der Kombinationen (im Schnitt +0,5 PP), mit kleinerem
  Drawdown und weniger Wechseln. Im Hybrid liegt b=1 knapp vorn (23,3 % gegen 23,1 %), aber nur wegen eines einzigen
  Tages (22./23. Oktober 2015).

**Geprüft, aber nicht übernommen** (gefundene Vorteile hingen jeweils an wenigen Episoden):
- **Zusätzliche Filter am Trendsignal:** Tagesfilter, mehrstimmige SMA-Abstimmung, kürzere SMAs als Zusatzfilter, eine
  volatilitätsabhängige Schwelle, ein Drawdown-Signal (Kurs unter einem Anteil des k-Tage-Hochs) statt der SMA.
- **Früherer Ein- oder Ausstieg je nach Tempo**, mit dem der Kurs auf die SMA zuläuft: kein Mehrwert gegenüber den
  festen Schwellen des Bandes.
- **Andere Form des TIP-Signals:** ein Band um die Nulllinie des Momentums oder eine SMA statt des 13612U-Momentums.
- **Zeitverschiebung der Signale.**
- **Anderes Defensiv-Asset statt Tagesgeld:** der ungehebelte Aktien-ETF, `FXEU.AS` und der 3x-Short auf 30-jährige
  US-Staatsanleihen `UL3S.MI`.

Prüfungen auf Überanpassung (PBO, Walk-forward, Monte-Carlo) sprachen ebenfalls gegen zusätzliche Parameter.

### Grenzen

- Die Ergebnisse hängen an wenigen Krisen; rund 22 Tagesgeld-Phasen in 22 Jahren sind eine kleine Stichprobe.
- Auch der Vorteil des Bandes ist konzentriert: Die 3 besten Ereignisse tragen 43 % davon (siehe
  [Wahl des Bandes](#wahl-des-bandes)).
- Die Signale tragen nachweislich zum Ergebnis bei (Zeitverschiebungs-Test). Die Parameter sind aber auf denselben
  Daten gewählt, an denen sie gemessen werden; die Zukunft dürfte schwächer ausfallen als die Historie.
- Das Modell ist synthetisch; echte ETFs können durch Indexlücke, Swap-Kosten und Ausführungszeitpunkt abweichen.

---

## Dateien

```
backtest.py, canary.py, stats.py   Hauptskripte
strategie.toml                     zentrale Strategie-Parameter (für alle Skripte)
requirements.txt, README.md
lib/                               Hilfsmodule (werden nicht direkt aufgerufen)
analyse/                           Analyse- und Testskripte
docs/                              Beispiel-CSV für stats.py, Grafiken dieses README (docs/img/)
daten/                             Caches (bekannte Kurswerte, FRED-Zinsreihen), wird automatisch angelegt
ergebnisse/                        Ausgaben der Skripte (je Skript ein Unterordner), wird automatisch angelegt
stats/                             eigene Depot-CSVs für stats.py (privat, nicht im Repository)
.github/workflows/canary.yml       GitHub-Actions-Workflow für das Live-Signal
```

| Datei | Zweck |
|---|---|
| `strategie.toml` | **Zentrale Strategie-Parameter:** Ticker, Lookbacks, Whipsaw-Filter (a/b), SMA-Länge, Band. Gilt für alle Skripte und wird von `lib/parameter.py` geprüft. Bewusst getrennt: die Risk-Kandidaten (`canary.py`) sowie Kosten und Steuern (`backtest.py`). |
| `canary.py` | **Live-Signal:** berechnet TIP-Momentum und SMA-Signal mit Band, kombiniert sie zum Regime und wählt bei RISK den Kandidaten zum Phasenbeginn. Rechnet Ausschüttungen (iShares, Yahoo als Ergänzung), die noch nicht eingerechnet sind, selbst ein. Gibt Signal-Historie, Empfehlung und die Band-Schwellen für den nächsten Schlusskurs aus. Enthält die Kandidatenliste `RISK_TICKERS`. |
| `backtest.py` | **Backtest** mit synthetischem S&P 500 (1x und 2x), Tagesgeld, Spreads und deutscher Steuerlogik (abschaltbar über `APPLY_CAPITAL_GAINS_TAX` und `APPLY_VORABPAUSCHALE`, Hebelwährung über `LEVER_CURRENCY`). Vergleicht SMA-TIP, TIP und SMA mit Buy & Hold; Ausgabe unter `ergebnisse/backtest/`. |
| `stats.py` | **Depotauswertung:** liest CSV-Exporte der eigenen Käufe und Verkäufe (`stats/*.csv`), berechnet Rendite und vergleicht mit Buy & Hold inklusive Vorabpauschale. Format siehe `docs/example.csv` (`date;action;ticker;shares;sum`, Semikolon, Dezimalkomma). |
| `lib/parameter.py` | Liest und prüft `strategie.toml`. |
| `lib/band.py` | SMA-Rohsignal mit Band, eine gemeinsame Umsetzung für Live-Signal und Backtest. |
| `lib/pfade.py` | Zentrale Ordner (`daten/`, `ergebnisse/`), unabhängig vom Startverzeichnis; übernimmt einen alten Cache-Ordner `yf_data/` einmalig nach `daten/`. |
| `lib/ishares.py` | Ausschüttungen des TIP direkt von iShares: lädt die Fondsdatei über drei Wege (Python, Browser-Kopfzeilen, curl) in zwei Durchgängen, liest das Blatt „Distributions“ (das Format ist fehlerhaft und wird deshalb per Muster gelesen) und prüft Kopfzeile, Zeilenzahl und Aktualität. Ist der Abruf nicht möglich, wird der letzte gespeicherte Stand aus `daten/` verwendet, mit Datenquellen-Warnung. |
| `lib/yf_data.py` | Kursdaten über yfinance mit Konsens-Abfrage, Vollständigkeitsprüfung, Lückenfüllung aus bekannten Werten (`daten/`) und Korrektur von Kurssprüngen. Kein Kurs-Cache, damit rückwirkende Korrekturen von Yahoo ankommen. |
| `lib/fred_data.py` | Zinsreihen von FRED (`ECBDFR`, `DFF`) mit Cache in `daten/`. Ruft über mehrere Wege ab (verschiedene Kopfzeilen, notfalls das Programm curl), weil FRED hinter einem Bot-Schutz liegt. |
| `lib/ntfy_push.py` | Liest die Ausgabe von `canary.py` (Zeilen `PUSH\|...`) und schickt eine kurze Push-Nachricht über [ntfy](https://ntfy.sh), als JSON, damit Umlaute ankommen: „RISK: <gehaltener Ticker>“ oder „DEFENSIVE: Tagesgeld“. Ein Regimewechsel erhöht die Priorität. Läuft im Workflow. |
| `analyse/kalibrierung_hebel.py` | **Kalibrierung** des Hebel-Modells: schätzt aus echten ETFs gegen SPY fixe Kosten, Zinsdurchleitung, Hebelwährung und Xetra-Zeitversatz. Ausgabe unter `ergebnisse/kalibrierung/`. |
| `analyse/plateau_band.py` | Raster über Ausstiegs- und Einstiegsschwelle des Bandes: Hybrid oder reine SMA, Modell wie `backtest.py` oder USD ab 1993, mit oder ohne Steuern. Ausgabe unter `ergebnisse/plateau_band/`. |
| `analyse/ereignisse_band.py` | Zerlegt den Band-Vorteil der reinen SMA-Strategie in einzelne Ereignisse (Vorzeichentest, Vorsprung ohne die besten Ereignisse). Ausgabe unter `ergebnisse/ereignisse_band/`. |
| `analyse/readme_grafiken.py` | Erzeugt alle Grafiken dieser README außer der Kalibrierung neu: Band-Analysen sowie `backtest.py` mit und ohne Steuern, daraus auch `steuerwirkung.png`, zusätzlich die Sensitivität mit Hebel in USD (`ergebnisse/backtest_usd/`). Sammelt alle Zahlen für den README-Text in `ergebnisse/readme/readme_zahlen.md`. |
| `.github/workflows/canary.yml` | GitHub-Actions-Workflow: installiert Pakete, führt `canary.py` aus, sendet den Push (`lib/ntfy_push.py`) und meldet Fehler. Wird extern gestartet (siehe Einrichtung). |
| `requirements.txt` | Festgelegte Paketversionen. `yfinance` ist bewusst nur nach unten begrenzt, weil Yahoo seine Schnittstelle regelmäßig ändert. Python 3.11 oder neuer (für `strategie.toml`). |

---

## Modellannahmen des Backtests

- **Risk-Asset:** durchgehend synthetisch: `SPY` (angepasster Schlusskurs, enthält Dividenden), in EUR umgerechnet
  (Wechselkurs `EUR=X`, eintägige Datenfehler bereinigt) und gehebelt. Keine realen ETF-Kurse und keine Verkettung.
  Tagesrendite = Brutto − (fixe Kosten + (Hebel − 1) × Zins) / 252. **1x:** 0,25 % fix (iShares S&P 500).
  **2x, Hauptfall (EUR-Hebel wie `18MF.DE`):** 1,20 % fix + Euro-Zins (EZB-Einlagensatz, FRED `ECBDFR`).
  **2x, Sensitivität (USD-Hebel wie `DBPG.DE`):** 1,58 % fix + US-Zins (`DFF`). Herleitung siehe
  [Kalibrierung](#kalibrierung-des-hebel-modells).
- **Steuern:** 26,375 % Kapitalertragsteuer auf realisierte Gewinne nach Teilfreistellung (30 % bei Aktienfonds),
  Vorabpauschale zum Jahresende (Basisertrag 70 % eines festen Basiszinses von 2,5 %, bereits versteuerte
  Vorabpauschalen mindern den späteren Veräußerungsgewinn). Strategie und Buy & Hold nutzen dasselbe Steuermodell.
  Die Kennzahlen bewerten das Depot am Ende ohne Verkauf; die Spalte „CAGR n.V.“ zeigt zusätzlich die CAGR nach einem
  Verkauf am letzten Tag (halber Spread, Steuer auf alle noch nicht versteuerten Gewinne).
- **Jahrestabelle:** Jedes Jahr ist isoliert auf Liquidationsbasis gerechnet: Einstand am 1.1., gedachter Verkauf am
  letzten Handelstag des Jahres (halber Spread, Steuer auf den Jahresgewinn, Vorabpauschale angerechnet). So zählt jeder
  Gewinn im Jahr seiner Entstehung, egal ob die Strategie in dem Jahr verkauft hat; Strategie und Buy & Hold sind damit
  Jahr für Jahr vergleichbar. „Gesamt“ und „Durchschnitt p. a.“ beruhen auf dem durchgehenden Verlauf mit einem Verkauf
  am letzten Tag.
- **Spread:** Bei jedem Wechsel fällt die Hälfte des Geld-Brief-Spreads der verkauften und der gekauften Position an.
  Startwerte (voller Spread): 1x-ETF 0,05 %, 2x-ETF 0,20 %, Tagesgeld 0. Steuerlich wirkt er wie
  real (der Verkaufsabschlag mindert den Gewinn). `SPREAD_SCALE` skaliert alle Werte (0 = aus).
- **Tagesgeld:** In defensiven Phasen `max(EZB-Einlagensatz − 0,25 %, 0)`, täglich gutgeschrieben (mit Steuern nach
  26,375 % Abgeltungsteuer, ohne Teilfreistellung, ohne Spread, ohne Vorabpauschale). Wirkung rund +0,0 bis +0,2 PP CAGR.
- Nicht modelliert: Orderkosten, Slippage zwischen Signalschluss und Orderausführung, Sparer-Pauschbetrag, Kirchensteuer.

---

## Einrichtung des Live-Signals

1. Repository auf GitHub anlegen und die Dateien in der Ordnerstruktur oben hochladen (Workflow unter
   `.github/workflows/canary.yml`). `stats/`, `daten/` und `ergebnisse/` gehören nicht ins Repository.
2. In ntfy ein geheimes Topic wählen, in GitHub unter *Settings → Secrets → Actions* als `NTFY_TOPIC` speichern
   und das Topic in der ntfy-App abonnieren.
3. Den Workflow von außen starten (z. B. [cron-job.org](https://cron-job.org), werktags um 22:06 Uhr deutscher Zeit)
   per `workflow_dispatch`-Aufruf der GitHub-API. Ein eigener Zeitplan in GitHub ist bewusst nicht gesetzt,
   weil GitHub Zeitpläne stark verzögern kann.
4. Manuell testen: *Actions → TIP-Canary → Run workflow*.

Lokal (Python 3.11 oder neuer): `pip install -r requirements.txt`, dann `python canary.py`. Backtest: `python backtest.py`.
Analysen aus dem Hauptverzeichnis, z. B. `python analyse/plateau_band.py`; alle README-Grafiken mit `python analyse/readme_grafiken.py`. Strategie-Parameter nur in `strategie.toml` ändern.

---

## Quellen

- **Gayed, M. A. & Bilello, C. (2016):** *Leverage for the Long Run – A Systematic Approach to Managing Risk
  and Magnifying Returns in Stocks.* Charles H. Dow Award 2016, CMT Association.
  Begründung für gehebelte Anlagen mit systematischem Risikomanagement über gleitende Durchschnitte
  (Basis des SMA-Ansatzes).
  [cmtassociation.org](https://cmtassociation.org/?p=75350)
- **Keller, W. J. & Keuning, J. W. (2023):** *Dual and Canary Momentum with Rising Yields/Inflation:
  Hybrid Asset Allocation (HAA).* SSRN. Quelle des Canary-Konzepts mit TIP und des 13612U-Momentums.
  [papers.ssrn.com](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=4346906)
- **philosophicaleconomics (2016):** *Growth and Trend: A Simple, Powerful Technique for Timing the Stock Market*
  (Growth-Trend Timing, GTT). Vorbild für den Hybrid-Ansatz: die Kombination eines Makro-Filters
  (dort Wirtschaftswachstum, hier das TIP-Canary) mit einem Trend-Filter.
  [philosophicaleconomics.com](https://www.philosophicaleconomics.com/?p=6785)

Die Strategie in diesem Repository ist eine eigene Weiterentwicklung und nicht identisch mit den genannten Arbeiten.

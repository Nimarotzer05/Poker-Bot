# PokerBot – Heads-Up No-Limit Texas Hold'em

Ein Pokerbot in Python, inspiriert von den Ideen hinter Libratus und Pluribus.
Nur Standardbibliothek, keine Installation nötig (Python 3.8+).

## Strategie

- **Equity gegen eine Range:** Monte-Carlo-Simulation gegen die Hände, die der Gegner nach seinen Aktionen realistischerweise hat.
- **Ausbalancierte Bluffs:** Bluff-Frequenz nach der Indifferenz-Formel `s / (1 + s)` (s = Einsatz als Anteil vom Pot), gleiche Einsatzgrößen für Value und Bluffs, Semi-Bluffs mit Draws, polarisierte Overbets am River.
- **Pot Odds und Verteidigung:** Callen, wenn die Equity die Pot Odds schlägt (plus Implied Odds).
- **Gegnermodell:** Fold-to-Bet, Aggressionsfaktor, VPIP/PFR. Blufft mehr gegen Folder, weniger gegen Calling Stations.

## Benutzung

```bash
python pokerbot.py                     # gegen den Bot spielen
python pokerbot.py --zeigen            # Bot erklärt seine Entscheidungen
python pokerbot.py sim --haende 2000   # Bot gegen verschiedene Testgegner
python kuhn_cfr.py                     # CFR-Demo (Algorithmus von Libratus/Pluribus) an Kuhn Poker
python slumbot_match.py --haende 500   # gegen Slumbot (ACPC-Sieger 2018) über dessen öffentliche API
```

Eingaben im Spiel: `c` Call/Check, `f` Fold, `r 12` Raise auf 12, `a` All-in, `q` beenden.

## Dateien

| Datei | Inhalt |
|---|---|
| `pokerbot.py` | Bot, Handbewertung, Spieltisch, Testgegner |
| `kuhn_cfr.py` | Counterfactual Regret Minimization an Kuhn Poker |
| `slumbot_match.py` | Spielt PokerBot gegen Slumbot (200 BB, Blinds 50/100) und misst BB/100 |

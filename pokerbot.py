#!/usr/bin/env python3
"""
PokerBot – Heads-Up No-Limit Texas Hold'em
==========================================

Ein Pokerbot, dessen Strategie auf GTO-Prinzipien (Game Theory Optimal) beruht
und der sich zusätzlich an den Gegner anpasst. Die Ideen stammen aus der
Forschung hinter Libratus/Pluribus (CMU) und aus der modernen Solver-Theorie:

  1. Equity gegen eine RANGE statt gegen eine einzelne Hand
     – Monte-Carlo-Simulation gegen die Hände, die der Gegner nach seinen
       Aktionen realistischerweise haben kann (Range-Narrowing).
  2. Ausbalancierte Bluffs (das "kluge Bluffen")
     – Bluff-Frequenz folgt der Indifferenz-Formel  s / (1 + s)  für eine
       Einsatzgröße s (Anteil vom Pot). Der Gegner kann dann weder durch
       immer Callen noch durch immer Folden profitieren.
     – Gleiche Einsatzgröße für Value-Bets und Bluffs → keine Tells.
     – Semi-Bluffs bevorzugt mit Draws (Hände mit Equity, die sich verbessern).
     – Polarisierte Overbets am River (Nuts ODER Bluff).
  3. Pot Odds + Minimum Defense Frequency beim Verteidigen gegen Bets.
  4. Gegnermodell (Exploit-Schicht)
     – Zählt Fold-to-Bet, Aggressionsfaktor, VPIP/PFR.
     – Blufft mehr gegen Folder, weniger gegen Calling Stations,
       callt leichter gegen Bluffer.

Starten:
    python pokerbot.py                 # gegen den Bot spielen
    python pokerbot.py --zeigen        # Trainingsmodus: Bot erklärt seine Gedanken
    python pokerbot.py sim --haende 2000   # Bot gegen verschiedene Gegnertypen

Nur Standardbibliothek, keine Installation nötig.
"""

import argparse
import random
import sys
from itertools import combinations

# --------------------------------------------------------------------------
# Karten
# --------------------------------------------------------------------------
# Karte = int 0..51, Rang = c >> 2 (0 = Zwei … 12 = Ass), Farbe = c & 3
RANKS = "23456789TJQKA"
SUITS = "♣♦♥♠"
HAND_NAMES = ["Höchste Karte", "Paar", "Zwei Paare", "Drilling", "Straße",
              "Flush", "Full House", "Vierling", "Straight Flush"]


def card_str(c):
    return RANKS[c >> 2] + SUITS[c & 3]


def cards_str(cs):
    return " ".join(card_str(c) for c in cs) if cs else "–"


# --------------------------------------------------------------------------
# Handbewertung (5–7 Karten)
# --------------------------------------------------------------------------
def _straight_high(mask):
    """mask: Bitmaske der Ränge. Gibt den höchsten Rang der Straße zurück oder None."""
    m = (mask << 1) | (1 if mask & (1 << 12) else 0)   # Ass zusätzlich als "1"
    for top in range(13, 3, -1):
        if (m >> (top - 4)) & 0b11111 == 0b11111:
            return top - 1
    return None


def evaluate(cards):
    """Gibt ein vergleichbares Tupel zurück: höher = besser. Erstes Element = Kategorie."""
    counts = [0] * 13
    suit_ranks = ([], [], [], [])
    mask = 0
    for c in cards:
        r = c >> 2
        counts[r] += 1
        suit_ranks[c & 3].append(r)
        mask |= 1 << r

    # Flush / Straight Flush (bei max. 7 Karten schließt Flush Vierling/Full House aus)
    for sr in suit_ranks:
        if len(sr) >= 5:
            fmask = 0
            for r in sr:
                fmask |= 1 << r
            h = _straight_high(fmask)
            if h is not None:
                return (8, h)
            return (5,) + tuple(sorted(sr, reverse=True)[:5])

    groups = sorted(((n, r) for r, n in enumerate(counts) if n), reverse=True)
    top_n, top_r = groups[0]

    if top_n == 4:
        kick = max((r for n, r in groups[1:]), default=-1)
        return (7, top_r, kick)
    if top_n == 3 and len(groups) > 1 and groups[1][0] >= 2:
        return (6, top_r, groups[1][1])

    h = _straight_high(mask)
    if h is not None:
        return (4, h)

    singles = sorted((r for n, r in groups[1:]), reverse=True)
    if top_n == 3:
        return (3, top_r) + tuple(singles[:2])
    if top_n == 2:
        if len(groups) > 1 and groups[1][0] == 2:
            second = groups[1][1]
            rest = sorted((r for n, r in groups[2:]), reverse=True)
            return (2, top_r, second) + tuple(rest[:1])
        return (1, top_r) + tuple(singles[:3])
    return (0,) + tuple(sorted((r for n, r in groups), reverse=True)[:5])


def has_draw(hole, board):
    """Flush-Draw oder Open-Ender, zu dem mindestens eine Hole Card beiträgt."""
    allc = hole + board
    for s in range(4):
        if sum(1 for c in allc if c & 3 == s) == 4 and any(c & 3 == s for c in hole):
            return True

    def lowmask(cs):
        m = 0
        for c in cs:
            m |= 1 << (c >> 2)
        return (m << 1) | (1 if m & (1 << 12) else 0)

    m_all, m_board = lowmask(allc), lowmask(board)
    for start in range(0, 11):
        w = 0b1111 << start
        if m_all & w == w and m_board & w != w:
            return True
    return False


# --------------------------------------------------------------------------
# Preflop-Stärke: Chen-Formel → Perzentil über alle 1326 Starthände
# --------------------------------------------------------------------------
def chen(c1, c2):
    pts = {12: 10, 11: 8, 10: 7, 9: 6}
    r1, r2 = sorted((c1 >> 2, c2 >> 2), reverse=True)
    score = pts.get(r1, (r1 + 2) / 2)
    if r1 == r2:
        return max(score * 2, 5)
    if c1 & 3 == c2 & 3:
        score += 2
    gap = r1 - r2 - 1
    score -= {0: 0, 1: 1, 2: 2, 3: 4}.get(gap, 5)
    if gap <= 1 and r1 < 10:
        score += 1
    return score


def _build_preflop_table():
    combos = list(combinations(range(52), 2))
    scores = {k: chen(*k) for k in combos}
    ordered = sorted(scores.values())
    n = len(ordered)
    table, below = {}, {}
    i = 0
    while i < n:                       # Perzentil mit Durchschnitt bei Gleichstand
        j = i
        while j < n and ordered[j] == ordered[i]:
            j += 1
        below[ordered[i]] = (i + (j - i) / 2) / n
        i = j
    for k, s in scores.items():
        table[k] = below[s]
    return table


PREFLOP_PCT = _build_preflop_table()


def preflop_pct(hand):
    a, b = hand
    return PREFLOP_PCT[(a, b) if a < b else (b, a)]


# --------------------------------------------------------------------------
# Gegnermodell
# --------------------------------------------------------------------------
class OpponentModel:
    """Statistik über den Gegner, mit Prior (damit wenige Hände nicht überbewertet werden)."""

    def __init__(self):
        self.hands = 0
        self.vpip = 0
        self.pfr = 0
        self.aggr = 0          # Postflop Bets/Raises
        self.passive = 0       # Postflop Calls
        self.faced = 0         # Postflop einer Bet gegenübergestanden
        self.folds = 0         # davon gefoldet

    def vpip_rate(self):
        return (self.vpip + 5 * 0.6) / (self.hands + 5)

    def pfr_rate(self):
        return (self.pfr + 5 * 0.35) / (self.hands + 5)

    def fold_to_bet(self):
        return (self.folds + 6 * 0.45) / (self.faced + 6)

    def af(self):
        return (self.aggr + 3 * 1.5) / (self.passive + 3)

    def bluff_multiplier(self):
        """>1: Gegner foldet viel → mehr bluffen. <1: Calling Station → weniger."""
        return max(0.25, min(2.0, (self.fold_to_bet() / 0.45) ** 1.5))

    def air_weight(self):
        """Wie oft hat der Gegner 'nichts', wenn er setzt? Höher bei aggressiven Spielern."""
        est = 0.28 * self.af() / 1.5
        return max(0.10, min(0.90, est))

    def bluff_rate(self):
        return (self.sd_bluffs + 2 * 0.25) / (self.sd_aggr + 2)

    def summary(self):
        h = max(1, self.hands)
        return (f"Hände {self.hands} | VPIP {100*self.vpip/h:.0f}% | PFR {100*self.pfr/h:.0f}% | "
                f"AF {self.af():.1f} | Fold-to-Bet {100*self.fold_to_bet():.0f}%")


# --------------------------------------------------------------------------
# Der Bot
# --------------------------------------------------------------------------
class PokerBot:
    name = "PokerBot"

    BET_SIZE = {1: 0.50, 2: 0.66, 3: 0.75}          # Standard-Einsatz je Street (Anteil Pot)
    VALUE_THR = {1: 0.66, 2: 0.64, 3: 0.62}         # ab dieser Equity für Value setzen
    RAISE_THR = {1: 0.80, 2: 0.83, 3: 0.88}         # ab dieser Equity gegen eine Bet raisen
    IMPLIED = {1: 0.04, 2: 0.02, 3: 0.0}            # Bonus für Implied Odds

    def __init__(self, sims=500, explain=False, name=None):
        self.sims = sims
        self.explain = explain
        if name:
            self.name = name
        self.model = OpponentModel()
        self.new_hand()

    # ---- Ereignisse vom Tisch ----
    def new_hand(self, *_):
        self.opp_cutoff = 0.0          # Gegner-Range: Hände unter diesem Perzentil unwahrscheinlich
        self.opp_post_aggr = 0         # Anzahl Postflop-Aggressionen des Gegners in dieser Hand
        self.pf_aggressor = None
        self._vpip = self._pfr = False

    def observe(self, is_me, street, action, amount, to_call):
        aggressive = action in ("bet", "raise")
        if street == 0 and aggressive:
            self.pf_aggressor = "me" if is_me else "opp"
        if is_me:
            return
        m = self.model
        af_scale = max(0.7, min(2.5, m.af() / 1.5))
        if street == 0:
            if aggressive:
                self._vpip = self._pfr = True
                self.opp_cutoff += (1 - self.opp_cutoff) * 0.40 / af_scale
                # gelernte Raise-Frequenz: wer selten raist, hat beim Raise starke Hände
            elif action == "call" and to_call > 0:
                self._vpip = True
                self.opp_cutoff += (1 - self.opp_cutoff) * 0.18
        else:
            if to_call > 0:
                m.faced += 1
                if action == "fold":
                    m.folds += 1
            if aggressive:
                m.aggr += 1
                self.opp_post_aggr += 1
                self.opp_cutoff += (1 - self.opp_cutoff) * 0.08
            elif action == "call":
                m.passive += 1

    def hand_over(self, info):
        self.model.hands += 1
        self.model.vpip += self._vpip
        self.model.pfr += self._pfr
        # Aus aufgedeckten Karten lernen: hat der Gegner geblufft?
        opp, board = info.get("opp_hole"), info.get("board", [])
        if False and opp and len(board) == 5 and self.opp_post_aggr > 0:
            self.model.sd_aggr += 1
            if evaluate(opp + board)[0] <= evaluate(board)[0] or evaluate(opp + board)[0] == 1 and \
                    max(opp[0] >> 2, opp[1] >> 2) < max(c >> 2 for c in board) and \
                    not any(c >> 2 == o >> 2 for o in opp for c in board):
                self.model.sd_bluffs += 1
            if self.explain:
                print(f"   🧠 {self.name} lernt: Gegner-Bluffrate jetzt ca. {100*self.model.bluff_rate():.0f}%")

    # ---- Equity gegen die geschätzte Range ----
    def equity(self, hole, board, sims):
        known = set(hole) | set(board)
        deck = [c for c in range(52) if c not in known]
        need = 5 - len(board)
        cutoff = self.opp_cutoff
        filt = self.opp_post_aggr > 0 and len(board) >= 3
        air = self.model.air_weight() ** self.opp_post_aggr
        board_cat = evaluate(board)[0] if len(board) >= 3 else 0
        wins = n = tries = 0
        while n < sims and tries < sims * 20:
            tries += 1
            draw = random.sample(deck, 2 + need)
            opp = draw[:2]
            if preflop_pct(opp) < cutoff and random.random() > 0.08:
                continue
            if filt and evaluate(opp + board)[0] <= board_cat and not has_draw(opp, board):
                if random.random() > air:           # "Luft" ist nach Aggression seltener
                    continue
            full = board + draw[2:]
            me, op = evaluate(hole + full), evaluate(opp + full)
            wins += 1 if me > op else 0.5 if me == op else 0
            n += 1
        return wins / n if n else 0.5

    # ---- Hilfsfunktionen für Aktionen ----
    def _say(self, txt):
        if self.explain:
            print(f"   🤖 {self.name} denkt: {txt}")

    def _raise(self, v, target, why):
        if not v["can_raise"]:
            return self._call(v, why + " (Raise nicht möglich → Call)")
        lo, hi = v["min_raise_to"], v["max_raise_to"]
        target = max(lo, min(hi, int(round(target))))
        if target >= 0.7 * hi:                      # kleiner Reststack → gleich All-in
            target = hi
        self._say(why + (" → ALL-IN" if target == hi else f" → setze auf {target}"))
        return ("raise", target)

    def _call(self, v, why):
        self._say(why + (" → Check" if v["to_call"] == 0 else " → Call"))
        return ("call",)

    def _fold(self, v, why):
        if v["to_call"] == 0:
            return self._call(v, why)
        self._say(why + " → Fold")
        return ("fold",)

    # ---- Entscheidung ----
    def act(self, v):
        if v["street"] == 0:
            return self._preflop(v)
        e = self.equity(v["hole"], v["board"], self.sims)
        return self._postflop(v, e)

    def _preflop(self, v):
        pct = preflop_pct(v["hole"])
        bb, to_call, pot = v["bb"], v["to_call"], v["pot"]
        raises = v["pf_raises"]
        rnd = random.random()
        exploit = self.model.bluff_multiplier()
        suited = (v["hole"][0] & 3) == (v["hole"][1] & 3)

        if raises == 0:
            if v["button"]:                                     # Small Blind / Button eröffnet
                if pct >= 0.25:
                    return self._raise(v, 2.5 * bb, f"Starthand Top {100-100*pct:.0f}% → Open-Raise")
                if pct >= 0.10 and rnd < 0.30 * exploit:
                    return self._raise(v, 2.5 * bb, "schwache Hand, aber Steal-Bluff (gemischte Strategie)")
                return self._fold(v, f"Starthand nur Top {100-100*pct:.0f}%")
            # Big Blind nach Limp
            if pct >= 0.72 or (0.35 <= pct < 0.55 and rnd < 0.12 * exploit):
                return self._raise(v, v["committed_opp"] + 3 * bb, "Raise gegen Limp (Value + Bluffs gemischt)")
            return self._call(v, "Limp → billig Flop sehen")

        # Gegen Raise(s)
        e = self.equity(v["hole"], [], max(150, self.sims // 2))
        po = to_call / (pot + to_call)
        realize = 1.0 if v["button"] else 0.88               # ohne Position realisiert man weniger Equity
        value_thr = {1: 0.88, 2: 0.95}.get(raises, 0.975)
        eff = v["committed_me"] + v["my_stack"]
        info = f"Equity vs Range {100*e:.0f}%, Pot Odds {100*po:.0f}%"
        if pct >= value_thr:
            mult = 3.0 if v["button"] else 3.5
            if raises >= 2:
                mult = 2.3
            target = v["committed_opp"] * mult
            if target > 0.4 * eff:
                target = eff
            return self._raise(v, target, f"Premiumhand, {info} → Value-Reraise")
        if raises == 1 and 0.50 <= pct < 0.68 and (suited or rnd < 0.3) and rnd < 0.30 * exploit:
            return self._raise(v, v["committed_opp"] * 3.2, f"{info} → 3-Bet-Bluff (Blocker/spielbar)")
        if e * realize >= po:
            return self._call(v, info)
        return self._fold(v, info)

    def _postflop(self, v, e):
        street, pot, to_call = v["street"], v["pot"], v["to_call"]
        rnd = random.random()
        exploit = self.model.bluff_multiplier()
        s = self.BET_SIZE[street]
        if street == 3 and random.random() < 0.35:
            s = 1.25                        # polarisierte Overbet – für Nuts UND Bluffs gleich oft
        alpha = s / (1 + s)                 # GTO-Bluffanteil, der den Gegner indifferent macht
        info = f"Equity {100*e:.0f}%"

        if to_call == 0:
            if e >= self.VALUE_THR[street]:
                if e >= 0.88 and street < 3 and rnd < 0.15:
                    return self._call(v, f"{info}, sehr stark → Slowplay/Falle (Balance)")
                if e < 0.88 and s > 1:
                    s = self.BET_SIZE[street]
                return self._raise(v, v["committed_me"] + s * pot, f"{info} → Value-Bet {int(s*100)}% Pot")
            if e >= 0.45:
                if street == 1 and self.pf_aggressor == "me" and rnd < 0.35:
                    return self._raise(v, v["committed_me"] + 0.33 * pot, f"{info}, mittel → kleine C-Bet (Schutz)")
                return self._call(v, f"{info}, mittlere Hand → Pot kontrollieren")
            # schwache Hände: Bluff-Kandidaten
            if street < 3:
                semi = e >= 0.25 and has_draw(v["hole"], v["board"])
                p = alpha * (1.0 if semi else 0.40)
                kind = "Semi-Bluff mit Draw" if semi else "Bluff"
            else:
                p = alpha * 0.75 if e < 0.20 else 0.04   # River: nur echte Luft bluffen
                kind = "River-Bluff (keine Showdown-Equity)"
            if self.pf_aggressor == "me" and street == 1:
                p += 0.15
                kind = "C-Bet-" + kind
            p = min(0.85, p * exploit)
            if rnd < p:
                return self._raise(v, v["committed_me"] + s * pot,
                                   f"{info} → {kind} {int(s*100)}% Pot (p={p:.2f}, Gegner foldet {100*self.model.fold_to_bet():.0f}%)")
            return self._call(v, f"{info}, schwach, kein Bluff diesmal")

        # gegen eine Bet
        po = to_call / (pot + to_call)
        info += f", Pot Odds {100*po:.0f}%"
        if e >= self.RAISE_THR[street]:
            if street == 1 and rnd < 0.2:
                return self._call(v, info + ", stark → Smooth Call (Balance)")
            return self._raise(v, v["committed_opp"] + 0.8 * (pot + to_call), info + " → Value-Raise")
        if street < 3 and 0.28 <= e < 0.45 and has_draw(v["hole"], v["board"]) and rnd < 0.12 * exploit:
            return self._raise(v, v["committed_opp"] + 0.8 * (pot + to_call), info + " → Semi-Bluff-Raise")
        if e + self.IMPLIED[street] >= po:
            return self._call(v, info)
        if self.model.af() > 3 and e >= 0.8 * po:
            return self._call(v, info + ", Gegner sehr aggressiv → Bluff-Catcher")
        return self._fold(v, info)


# --------------------------------------------------------------------------
# Einfache Gegner (zum Testen)
# --------------------------------------------------------------------------
class BasePlayer:
    name = "Spieler"

    def new_hand(self, *_): pass
    def observe(self, *a): pass
    def hand_over(self, info): pass


class CallingStation(BasePlayer):
    name = "Calling Station"

    def act(self, v):
        return ("call",)


class Maniac(BasePlayer):
    name = "Maniac"

    def act(self, v):
        if v["can_raise"] and random.random() < 0.55:
            return ("raise", v["committed_opp"] + v["pot"])
        if v["to_call"] > 0 and random.random() < 0.1:
            return ("fold",)
        return ("call",)


class Nit(BasePlayer):
    """Tight-passiv: spielt nur starke Hände, blufft nie."""
    name = "Nit"

    def act(self, v):
        if v["street"] == 0:
            pct = preflop_pct(v["hole"])
            if pct >= 0.9 and v["can_raise"]:
                return ("raise", v["committed_opp"] * 3 + v["bb"])
            if pct >= 0.75 or v["to_call"] == 0:
                return ("call",)
            return ("fold",)
        cat = evaluate(v["hole"] + v["board"])[0]
        board_cat = evaluate(v["board"])[0]
        if cat >= 2 and cat > board_cat and v["can_raise"]:
            return ("raise", v["committed_me"] + int(0.6 * v["pot"]))
        if cat > board_cat or v["to_call"] == 0:
            return ("call",)
        return ("fold",)


class HonestBot(BasePlayer):
    """Solider Equity-Spieler ohne Bluffs und ohne Gegnermodell – die Kontrollgruppe."""
    name = "HonestBot"

    def act(self, v):
        if v["street"] == 0:
            pct = preflop_pct(v["hole"])
            if pct >= 0.85 and v["can_raise"] and v["pf_raises"] < 2:
                return ("raise", max(v["committed_opp"] * 3, 2.5 * v["bb"]))
            if pct >= 0.45 or v["to_call"] == 0:
                return ("call",)
            return ("fold",)
        known = set(v["hole"] + v["board"])
        deck = [c for c in range(52) if c not in known]
        need = 5 - len(v["board"])
        w = 0
        for _ in range(150):
            d = random.sample(deck, 2 + need)
            full = v["board"] + d[2:]
            a, b = evaluate(v["hole"] + full), evaluate(d[:2] + full)
            w += 1 if a > b else 0.5 if a == b else 0
        e = w / 150
        if e > 0.75 and v["can_raise"]:
            return ("raise", v["committed_me"] + int(0.66 * v["pot"]))
        po = v["to_call"] / (v["pot"] + v["to_call"]) if v["to_call"] else 0
        return ("call",) if e >= po else ("fold",)


class Human(BasePlayer):
    name = "Du"

    def act(self, v):
        print()
        print(f"  Deine Karten: {cards_str(v['hole'])}    Board: {cards_str(v['board'])}")
        if v["board"]:
            print(f"  Du hast: {HAND_NAMES[evaluate(v['hole'] + v['board'])[0]]}")
        print(f"  Pot: {v['pot']}   Dein Stack: {v['my_stack']}   Bot-Stack: {v['opp_stack']}")
        opts = []
        if v["to_call"] > 0:
            opts += ["[f] Fold", f"[c] Call {v['to_call']}"]
        else:
            opts += ["[c] Check"]
        if v["can_raise"]:
            word = "Raise" if v["committed_opp"] > 0 else "Bet"
            opts += [f"[r BETRAG] {word} auf ({v['min_raise_to']}–{v['max_raise_to']})", "[a] All-in"]
        print("  " + "   ".join(opts))
        while True:
            s = input("  > ").strip().lower()
            if s in ("f", "fold"):
                return ("fold",)
            if s in ("c", "call", "check", ""):
                return ("call",)
            if s in ("a", "allin", "all-in") and v["can_raise"]:
                return ("raise", v["max_raise_to"])
            if s.startswith("r") and v["can_raise"]:
                try:
                    amt = int(s.split()[1])
                    if v["min_raise_to"] <= amt <= v["max_raise_to"]:
                        return ("raise", amt)
                except (IndexError, ValueError):
                    pass
            if s in ("q", "quit", "exit"):
                sys.exit(0)
            print("  Ungültig. Beispiele: f | c | r 12 | a | q (beenden)")


# --------------------------------------------------------------------------
# Spieltisch (Heads-Up)
# --------------------------------------------------------------------------
STREET_NAMES = ["Preflop", "Flop", "Turn", "River"]


class Table:
    def __init__(self, p0, p1, stack=200, bb=2, verbose=True, rng=None):
        self.rng = rng or random          # eigener Zufall fürs Mischen (für faire Vergleichstests)
        self.players = [p0, p1]
        self.stacks = [stack, stack]
        self.bb = bb
        self.verbose = verbose

    def log(self, *a):
        if self.verbose:
            print(*a)

    def play_hand(self, button):
        P = self.players
        deck = list(range(52))
        self.rng.shuffle(deck)
        holes = [[deck.pop(), deck.pop()], [deck.pop(), deck.pop()]]
        board = []
        contrib = [0, 0]
        start = self.stacks[:]
        for p in P:
            p.new_hand()

        st = {"sc": [0, 0], "pf_raises": 0}

        def put(i, amt):
            amt = min(amt, self.stacks[i])
            self.stacks[i] -= amt
            st["sc"][i] += amt
            contrib[i] += amt

        sb, bbp = button, 1 - button
        put(sb, self.bb // 2)
        put(bbp, self.bb)
        self.log(f"\n{'='*60}\nNeue Hand – Button/Small Blind: {P[sb].name}")
        if isinstance(P[0], Human) or isinstance(P[1], Human):
            pass
        folder = None

        for street in range(4):
            if street > 0:
                board += [deck.pop() for _ in range(3 if street == 1 else 1)]
                st["sc"] = [0, 0]
                self.log(f"--- {STREET_NAMES[street]}: {cards_str(board)}   (Pot {sum(contrib)})")
                if self.stacks[0] == 0 or self.stacks[1] == 0:
                    continue
            folder = self._betting(street, sb if street == 0 else bbp, holes, board, contrib, st, put, button)
            if folder is not None:
                break

        # Auszahlung
        if folder is not None:
            winner = 1 - folder
            self.stacks[winner] += sum(contrib)
            self.log(f"{P[folder].name} foldet. {P[winner].name} gewinnt {sum(contrib)}.")
            showdown = False
        else:
            showdown = True
            matched = min(contrib)
            for i in range(2):                   # nicht gecallte Chips zurück
                self.stacks[i] += contrib[i] - matched
            pot = 2 * matched
            r = [evaluate(holes[i] + board) for i in range(2)]
            for i in range(2):
                self.log(f"  {P[i].name}: {cards_str(holes[i])} – {HAND_NAMES[r[i][0]]}")
            if r[0] == r[1]:
                self.stacks[0] += pot // 2
                self.stacks[1] += pot - pot // 2
                self.log("  Split Pot!")
            else:
                w = 0 if r[0] > r[1] else 1
                self.stacks[w] += pot
                self.log(f"  {P[w].name} gewinnt {pot}.")
        for i, p in enumerate(P):
            p.hand_over({"showdown": showdown, "opp_hole": holes[1 - i] if showdown else None, "board": board[:]})
        return [self.stacks[i] - start[i] for i in range(2)]

    def _betting(self, street, first, holes, board, contrib, st, put, button):
        P = self.players
        sc = st["sc"]
        acted = [False, False]
        last_raise = self.bb
        p = first
        while True:
            o = 1 - p
            if self.stacks[p] == 0:
                acted[p] = True
            else:
                to_call = max(0, min(sc[o] - sc[p], self.stacks[p]))
                max_to = sc[p] + self.stacks[p]
                can_raise = self.stacks[o] > 0 and self.stacks[p] > to_call
                view = {
                    "hole": holes[p][:], "board": board[:], "street": street,
                    "pot": sum(contrib), "to_call": to_call,
                    "my_stack": self.stacks[p], "opp_stack": self.stacks[o],
                    "committed_me": sc[p], "committed_opp": sc[o],
                    "min_raise_to": min(sc[o] + last_raise, max_to), "max_raise_to": max_to,
                    "can_raise": can_raise, "bb": self.bb, "button": p == button,
                    "pf_raises": st["pf_raises"],
                }
                a = P[p].act(view)
                kind = a[0]
                if kind == "fold" and to_call == 0:
                    kind = "call"
                if kind == "raise" and not can_raise:
                    kind = "call"
                if kind == "fold":
                    self._notify(p, street, "fold", 0, to_call)
                    self.log(f"  {P[p].name}: Fold")
                    return p
                if kind == "call":
                    put(p, to_call)
                    name = "check" if to_call == 0 else "call"
                    self._notify(p, street, name, to_call, to_call)
                    self.log(f"  {P[p].name}: {'Check' if to_call == 0 else f'Call {to_call}'}")
                    acted[p] = True
                else:
                    target = max(view["min_raise_to"], min(max_to, int(a[1])))
                    if target - sc[o] >= last_raise:
                        last_raise = target - sc[o]
                    name = "bet" if sc[o] == 0 and street > 0 else "raise"
                    put(p, target - sc[p])
                    if street == 0:
                        st["pf_raises"] += 1
                    self._notify(p, street, name, target, to_call)
                    allin = " (ALL-IN)" if self.stacks[p] == 0 else ""
                    self.log(f"  {P[p].name}: {'Bet' if name == 'bet' else 'Raise auf'} {target}{allin}")
                    acted[p] = True
                    acted[o] = False
            if acted[0] and acted[1] and (sc[0] == sc[1] or self.stacks[0] == 0 or self.stacks[1] == 0):
                return None
            p = o

    def _notify(self, actor, street, action, amount, to_call):
        for i, pl in enumerate(self.players):
            pl.observe(i == actor, street, action, amount, to_call)


# --------------------------------------------------------------------------
# Modi
# --------------------------------------------------------------------------
def play(explain, stack, sims):
    bot = PokerBot(sims=sims, explain=explain)
    human = Human()
    table = Table(human, bot, stack=stack)
    print("Heads-Up No-Limit Hold'em gegen PokerBot | Blinds 1/2 | 'q' beendet")
    button = 0
    hand = 0
    while True:
        if table.stacks[0] == 0 or table.stacks[1] == 0:
            winner = "Du hast" if table.stacks[0] > 0 else "Der Bot hat"
            print(f"\n{winner} alle Chips gewonnen!")
            if input("Neues Match? (j/n) ").strip().lower() != "j":
                break
            table.stacks = [stack, stack]
        hand += 1
        table.play_hand(button)
        print(f"Stacks – Du: {table.stacks[0]}  Bot: {table.stacks[1]}")
        if explain:
            print(f"   📊 Bot-Gegnermodell über dich: {bot.model.summary()}")
        button = 1 - button
        input("[Enter] nächste Hand ")


def simulate(hands, sims):
    opponents = [CallingStation(), Maniac(), Nit(), HonestBot()]
    print(f"Simulation: PokerBot gegen {len(opponents)} Gegnertypen, je {hands} Hände (100 BB tief, Cash Game)\n")
    for opp in opponents:
        bot = PokerBot(sims=sims)
        total = 0
        for h in range(hands):
            t = Table(bot, opp, stack=200, verbose=False)
            total += t.play_hand(h % 2)[0]
        bb100 = total / 2 / hands * 100
        print(f"  vs {opp.name:<16} {bb100:+8.1f} BB/100   ({bot.model.summary()})")
    print("\n(BB/100 = gewonnene Big Blinds pro 100 Hände; > +5 gilt als starker Winrate)")


def main():
    ap = argparse.ArgumentParser(description="Heads-Up No-Limit Hold'em PokerBot")
    ap.add_argument("modus", nargs="?", default="play", choices=["play", "sim"])
    ap.add_argument("--zeigen", action="store_true", help="Bot erklärt seine Entscheidungen (Training)")
    ap.add_argument("--haende", type=int, default=1000, help="Hände pro Gegner in der Simulation")
    ap.add_argument("--stack", type=int, default=200, help="Startstack (Big Blind = 2)")
    ap.add_argument("--sims", type=int, default=None, help="Monte-Carlo-Simulationen pro Entscheidung")
    args = ap.parse_args()
    if args.modus == "sim":
        simulate(args.haende, args.sims or 200)
    else:
        play(args.zeigen, args.stack, args.sims or 600)


if __name__ == "__main__":
    main()

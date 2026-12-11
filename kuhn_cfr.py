#!/usr/bin/env python3
"""
CFR-Demo: Wie Libratus & Pluribus eine "optimale" Strategie lernen
===================================================================

Counterfactual Regret Minimization (CFR) ist der Algorithmus hinter den
stärksten Pokerbots. Er spielt das Spiel millionenfach gegen sich selbst und
bedauert ("regret") jede Aktion, die besser gewesen wäre. Die Durchschnitts-
strategie konvergiert zum Nash-Gleichgewicht – einer unschlagbaren Strategie.

Für echtes No-Limit Hold'em braucht das Supercomputer. Hier läuft CFR auf
Kuhn Poker (3 Karten: Bube, Dame, König; 1 Chip Ante; eine Bet-Runde), das in
Sekunden exakt lösbar ist. Man sieht schön, dass die optimale Strategie
BLUFFS ENTHÄLT: Mit dem Buben (schlechteste Karte) wird gesetzt – genau so
oft, dass der Gegner indifferent ist.

    python kuhn_cfr.py
"""
import random

ACTIONS = "pb"                 # p = pass/check/fold, b = bet/call
CARD = {0: "Bube", 1: "Dame", 2: "König"}


class Node:
    def __init__(self):
        self.regret = [0.0, 0.0]
        self.strat_sum = [0.0, 0.0]

    def strategy(self, weight):
        pos = [max(r, 0) for r in self.regret]
        total = sum(pos)
        s = [p / total for p in pos] if total > 0 else [0.5, 0.5]
        for i in range(2):
            self.strat_sum[i] += weight * s[i]
        return s

    def average(self):
        t = sum(self.strat_sum)
        return [x / t for x in self.strat_sum] if t else [0.5, 0.5]


nodes = {}


def cfr(cards, h, p0, p1):
    player = len(h) % 2
    if len(h) > 1:
        higher = cards[player] > cards[1 - player]
        if h[-1] == "p":
            return (1 if higher else -1) if h == "pp" else 1
        if h[-2:] == "bb":
            return 2 if higher else -2
    key = f"{cards[player]}{h}"
    node = nodes.setdefault(key, Node())
    s = node.strategy(p0 if player == 0 else p1)
    util = [0.0, 0.0]
    node_util = 0.0
    for a in range(2):
        if player == 0:
            util[a] = -cfr(cards, h + ACTIONS[a], p0 * s[a], p1)
        else:
            util[a] = -cfr(cards, h + ACTIONS[a], p0, p1 * s[a])
        node_util += s[a] * util[a]
    for a in range(2):
        node.regret[a] += (p1 if player == 0 else p0) * (util[a] - node_util)
    return node_util


def train(iterations=200_000):
    cards = [0, 1, 2]
    total = 0.0
    for _ in range(iterations):
        random.shuffle(cards)
        total += cfr(cards, "", 1, 1)
    return total / iterations


if __name__ == "__main__":
    random.seed(1)
    ev = train()
    print(f"Erwartungswert für Spieler 1: {ev:+.4f}   (Theorie: -1/18 = -0.0556)\n")
    labels = {"": "Spieler 1 eröffnet – Bet?",
              "p": "Spieler 2 nach Check – Bet?",
              "b": "Spieler 2 gegen Bet – Call?",
              "pb": "Spieler 1 nach Check-Bet – Call?"}
    for h, text in labels.items():
        print(text)
        for c in range(3):
            bet = nodes[f"{c}{h}"].average()[1]
            print(f"   {CARD[c]:<6} {100*bet:5.1f}%")
        print()
    print("Beobachtung: Mit dem Buben wird gebluffed, mit der Dame oft gecheckt")
    print("(Bluff-Catcher), mit dem König ausbalanciert gesetzt oder eine Falle gestellt.")

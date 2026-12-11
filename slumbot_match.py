#!/usr/bin/env python3
"""
PokerBot gegen Slumbot spielen lassen
=====================================

Slumbot (Eric Jackson) hat 2018 die Annual Computer Poker Competition im
Heads-Up No-Limit gewonnen und ist die übliche Messlatte für Pokerbots.
Er ist über eine öffentliche API auf slumbot.com erreichbar.

Regeln dort: Blinds 50/100, Stacks 20'000 (200 BB), Stacks werden jede Hand
zurückgesetzt. Dieses Skript rechnet alles auf die Einheiten von pokerbot.py
um (Faktor 50 → Blinds 1/2, Stack 400).

    python slumbot_match.py                 # 200 Hände
    python slumbot_match.py --haende 1000
    python slumbot_match.py --zeigen        # jede Hand ausgeben

Optional mit Slumbot-Konto (dann erscheinst du in deren Rangliste):
    python slumbot_match.py --user NAME --passwort PW

Nur Standardbibliothek. Bitte die API fair nutzen (kurze Pause zwischen Anfragen).
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request

from pokerbot import PokerBot, cards_str

HOST = "https://slumbot.com"
SCALE = 50                  # Slumbot-Chips pro pokerbot-Chip
SB, BB, STACK = 50, 100, 20000
PAUSE = 0.2                 # Sekunden zwischen Anfragen


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
def post(path, data, retries=3):
    body = json.dumps(data).encode()
    for attempt in range(retries):
        try:
            req = urllib.request.Request(HOST + path, data=body, headers={
                "Content-Type": "application/json", "User-Agent": "pokerbot-eth-test"})
            with urllib.request.urlopen(req, timeout=30) as r:
                time.sleep(PAUSE)
                return json.loads(r.read())
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt == retries - 1:
                raise
            print(f"  Netzwerkfehler ({e}), neuer Versuch …")
            time.sleep(2 * (attempt + 1))


def parse_card(s):
    return "23456789TJQKA".index(s[0].upper()) * 4 + "cdhs".index(s[1].lower())


# --------------------------------------------------------------------------
# Aktions-String von Slumbot auswerten
#   k = Check, c = Call, f = Fold, bN = Bet/Raise auf N (Summe dieser Street)
#   '/' trennt Streets. Sitz 0 = Small Blind (Button), Sitz 1 = Big Blind.
# --------------------------------------------------------------------------
def parse_action(action):
    st = {"street": 0, "sc": [SB, BB], "total": [SB, BB], "last_raise": BB,
          "next": 0, "pf_raises": 0, "events": [], "over": False}
    acted = [False, False]
    just_advanced = False

    def advance():
        st["street"] += 1
        st["sc"] = [0, 0]
        st["last_raise"] = BB
        st["next"] = 1
        acted[0] = acted[1] = False

    i = 0
    while i < len(action):
        ch = action[i]
        if ch == "/":
            if not just_advanced:
                advance()
            just_advanced = False
            i += 1
            continue
        just_advanced = False
        p = st["next"]
        o = 1 - p
        sc, total = st["sc"], st["total"]
        to_call = sc[o] - sc[p]
        if ch == "k":
            kind, amount = "check", 0
            i += 1
        elif ch == "c":
            add = min(to_call, STACK - total[p])
            sc[p] += add
            total[p] += add
            kind, amount = "call", to_call
            i += 1
        elif ch == "f":
            kind, amount = "fold", 0
            st["over"] = True
            i += 1
        elif ch == "b":
            j = i + 1
            while j < len(action) and action[j].isdigit():
                j += 1
            n = int(action[i + 1:j])
            if n - sc[o] > st["last_raise"]:
                st["last_raise"] = n - sc[o]
            kind = "bet" if sc[o] == 0 and st["street"] > 0 else "raise"
            total[p] += n - sc[p]
            sc[p] = n
            if st["street"] == 0:
                st["pf_raises"] += 1
            acted[o] = False
            amount = n
            i = j
        else:
            raise ValueError(f"Unbekanntes Zeichen {ch!r} in {action!r}")
        acted[p] = True
        st["events"].append((p, st["street"], kind, amount, to_call))
        st["next"] = o
        if kind == "fold":
            break
        if acted[0] and acted[1] and (sc[0] == sc[1] or STACK in total):
            if st["street"] < 3 and STACK not in total:
                advance()
                just_advanced = True
    return st


# --------------------------------------------------------------------------
# Eine Hand spielen
# --------------------------------------------------------------------------
def to_slumbot_action(bot_action, st, me):
    o = 1 - me
    sc, total = st["sc"], st["total"]
    to_call = sc[o] - sc[me]
    if bot_action[0] == "fold":
        return "k" if to_call <= 0 else "f"
    max_to = sc[me] + STACK - total[me]
    can_raise = total[o] < STACK and max_to > sc[o]
    if bot_action[0] == "call" or not can_raise:
        return "k" if to_call <= 0 else "c"
    min_to = min(sc[o] + st["last_raise"], max_to)
    n = int(round(bot_action[1] * SCALE))
    n = max(min_to, min(max_to, n))
    return f"b{n}"


def build_view(st, me, hole, board):
    o = 1 - me
    sc, total = st["sc"], st["total"]
    to_call = max(0, sc[o] - sc[me])
    max_to = sc[me] + STACK - total[me]
    return {
        "hole": hole, "board": board, "street": st["street"],
        "pot": sum(total) / SCALE, "to_call": to_call / SCALE,
        "my_stack": (STACK - total[me]) / SCALE, "opp_stack": (STACK - total[o]) / SCALE,
        "committed_me": sc[me] / SCALE, "committed_opp": sc[o] / SCALE,
        "min_raise_to": min(sc[o] + st["last_raise"], max_to) / SCALE,
        "max_raise_to": max_to / SCALE,
        "can_raise": total[o] < STACK and max_to > sc[o],
        "bb": BB / SCALE, "button": me == 0, "pf_raises": st["pf_raises"],
    }


def play_hand(bot, token, verbose):
    r = post("/api/new_hand", {"token": token} if token else {})
    if "error_msg" in r:
        raise RuntimeError(r["error_msg"])
    token = r.get("token", token)
    hole = [parse_card(c) for c in r["hole_cards"]]
    bot.new_hand()
    seen = 0
    me = None
    while True:
        action = r.get("action", "")
        st = parse_action(action)
        board = [parse_card(c) for c in r.get("board", [])]
        if me is None and "winnings" not in r:
            me = st["next"]            # Wenn wir gefragt werden, sind wir am Zug
        if me is not None:
            for (p, street, kind, amount, to_call) in st["events"][seen:]:
                bot.observe(p == me, street, kind, amount / SCALE, to_call / SCALE)
            seen = len(st["events"])
        if "winnings" in r:
            win = r["winnings"]
            bot.hand_over({"showdown": "bot_hole_cards" in r, "board": board,
                           "opp_hole": [parse_card(c) for c in r["bot_hole_cards"]]
                           if r.get("bot_hole_cards") else None})
            if verbose:
                opp = r.get("bot_hole_cards")
                print(f"  {cards_str(hole)} | Board {cards_str(board)} | Slumbot {' '.join(opp) if opp else '??'}"
                      f" | {action} | {win:+d}")
            return token, win
        view = build_view(st, me, hole, board)
        incr = to_slumbot_action(bot.act(view), st, me)
        r = post("/api/act", {"token": token, "incr": incr})
        if "error_msg" in r:
            raise RuntimeError(f"{r['error_msg']} (Aktion {action!r} + {incr!r})")
        token = r.get("token", token)


def main():
    ap = argparse.ArgumentParser(description="PokerBot gegen Slumbot")
    ap.add_argument("--haende", type=int, default=200)
    ap.add_argument("--zeigen", action="store_true")
    ap.add_argument("--sims", type=int, default=400)
    ap.add_argument("--user")
    ap.add_argument("--passwort")
    args = ap.parse_args()

    token = None
    if args.user:
        r = post("/api/login", {"username": args.user, "password": args.passwort})
        if "error_msg" in r:
            sys.exit(f"Login fehlgeschlagen: {r['error_msg']}")
        token = r["token"]

    bot = PokerBot(sims=args.sims, explain=False)
    total = 0
    errors = 0
    print(f"PokerBot gegen Slumbot, {args.haende} Hände (200 BB tief, Blinds 50/100)\n")
    for h in range(1, args.haende + 1):
        try:
            token, win = play_hand(bot, token, args.zeigen)
        except RuntimeError as e:
            errors += 1
            print(f"  Fehler in Hand {h}: {e}")
            if errors > 5:
                sys.exit("Zu viele Fehler, Abbruch.")
            token = None
            continue
        total += win
        if h % 25 == 0 or h == args.haende:
            print(f"Hand {h:5d}: {total/BB:+9.1f} BB gesamt   → {total/BB/h*100:+8.1f} BB/100")
    print(f"\nErgebnis: {total/BB:+.1f} BB in {args.haende} Händen = {total/BB/args.haende*100:+.1f} BB/100")
    print("Hinweis: Poker schwankt stark. Erst ab mehreren tausend Händen ist das Ergebnis aussagekräftig.")


if __name__ == "__main__":
    main()

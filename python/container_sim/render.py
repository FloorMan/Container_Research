"""ASCII board renderer. Works on JSON snapshots (``engine.snapshot(state)`` or the ``state``
field of a log event), so it renders live games and Rust/Python logs alike."""

from __future__ import annotations

from .model import COLOUR_NAMES, SCORING_CARDS, TWO_VALUE

ABBR = {"blue": "B", "white": "W", "yellow": "Y", "red": "R", "green": "G"}
ANSI = {"blue": "\033[94m", "white": "\033[97m", "yellow": "\033[93m", "red": "\033[91m", "green": "\033[92m"}
RESET = "\033[0m"
ROMAN = ["I", "II", "III"]


def _c(name: str, color: bool, text: str = None) -> str:
    text = text if text is not None else ABBR[name]
    return f"{ANSI[name]}{text}{RESET}" if color else text


def counts_str(counts: list, color: bool = False) -> str:
    parts = [f"{_c(COLOUR_NAMES[c], color)}x{n}" for c, n in enumerate(counts) if n]
    return " ".join(parts) if parts else "-"


def groups_str(groups: list, color: bool = False) -> str:
    """Groups are [colour name, price, count]."""
    if not groups:
        return "-"
    by_price = {}
    for name, price, count in groups:
        by_price.setdefault(price, []).append(_c(name, color) * count)
    return "  ".join(f"${p}:{''.join(v)}" for p, v in sorted(by_price.items()))


def loc_str(loc: dict) -> str:
    if loc["at"] == "harbor":
        return f"P{loc['owner']}'s harbor"
    return {"ocean": "the ocean", "island": "Container Island", "bank": "the Off-Shore Bank"}[loc["at"]]


def card_str(card_index: int, color: bool = False) -> str:
    card = SCORING_CARDS[card_index]
    return " ".join(
        f"{_c(COLOUR_NAMES[c], color)}={'10/5' if v == TWO_VALUE else v}" for c, v in enumerate(card)
    )


def render_snapshot(snap: dict, bots: list = None, cards: list = None, color: bool = False) -> str:
    lines = []
    lines.append(
        f"Round {snap['round']}  Turn {snap['turn']}  Current: P{snap['current']}   "
        f"Supply: " + " ".join(f"{_c(COLOUR_NAMES[c], color)}{n}" for c, n in enumerate(snap["supply"]))
        + f"   Factories left: " + " ".join(f"{_c(COLOUR_NAMES[c], color)}{n}" for c, n in enumerate(snap["factories_left"]))
        + f"   Warehouses left: {snap['warehouses_left']}"
        + (f"   Removed: {snap['removed']}" if snap.get("removed") else "")
    )
    bank = snap.get("bank")
    if bank:
        cl = "  ".join(f"{ROMAN[i]}[{counts_str(l, color)}]" for i, l in enumerate(bank["container_lots"]))
        cs = "  ".join(f"{ROMAN[i]}[${v}]" for i, v in enumerate(bank["cash_lots"]))
        lines.append(f"Bank  container lots: {cl}   cash lots: {cs}")
        for a in bank["auctions"]:
            what = f"${a['bid']}" if a["lot"]["kind"] == "container" else f"{a['bid']} container(s)"
            lines.append(f"      auction: P{a['holder']} holds {a['lot']['kind']} lot {ROMAN[a['lot']['lot']]} with {what}")
    lines.append("-" * 78)
    for i, p in enumerate(snap["players"]):
        name = f" ({bots[i]})" if bots else ""
        marker = ">" if i == snap["current"] else " "
        lines.append(f"{marker}P{i}{name}  ${p['cash']}  loans {p['loans']}  warehouses {p['warehouses']}  "
                     f"factories {''.join(_c(f, color) for f in p['factories'])}"
                     + (f"   card {card_str(cards[i], color)}" if cards else ""))
        lines.append(f"    factory: {groups_str(p['factory'], color)}")
        lines.append(f"    harbor : {groups_str(p['harbor'], color)}")
        lines.append(f"    ship   : at {loc_str(p['ship'])}, cargo {counts_str(p['cargo'], color)}")
        hold = f"   holding: {counts_str(p['holding'], color)}" if any(p.get("holding", [])) else ""
        lines.append(f"    island : {counts_str(p['island'], color)}{hold}")
    return "\n".join(lines)


def describe_event(e: dict) -> str:
    """One-line human description of a log event."""
    t = e["type"]
    if t == "setup":
        return f"Setup: {e['players']} players, {e['ruleset']} rules, {e['length']} game, first player P{e['first_player']}"
    if t == "turn_start":
        return f"--- Turn {e['turn']} (round {e['round']}): P{e['player']}"
    if t == "loan":
        bits = []
        if e["take"]:
            bits.append(f"takes {e['take']} loan(s)" + (" (forced, for interest)" if e["forced"] else ""))
        if e["repay"]:
            bits.append(f"repays {e['repay']} loan(s)")
        return f"P{e['player']} " + " and ".join(bits)
    if t == "interest":
        return f"P{e['player']} pays ${e['paid']} interest"
    if t == "seize":
        a = e["asset"]
        return f"Bank seizes a {a[1]} container from P{e['victim']}'s {a[0]} (chosen by P{e['by']})"
    if t == "forgiven":
        return f"P{e['player']} has nothing to seize: interest forgiven"
    if t == "action":
        a = e["action"]
        k = a["kind"]
        if k == "build_factory":
            s = f"builds a {a['colour']} factory"
        elif k == "produce":
            s = "produces " + ", ".join(a["colours"])
        elif k in ("factory_purchase", "harbor_purchase"):
            items = ", ".join(f"{n} {c} @${p}" for c, p, n in a["items"])
            s = f"{k.replace('_', ' ')} from P{a['seller']}: {items}"
        elif k == "reprice":
            s = f"reprices {a['district']}"
        elif k == "sail":
            s = "sails to " + loc_str(a["to"])
        elif k == "call_bank":
            s = f"calls the Bank: {a['lot']['kind']} lot {ROMAN[a['lot']['lot']]}, bid {a['bid']}"
        else:
            s = k.replace("_", " ")
        return f"P{e['player']} {s}"
    if t == "prices":
        return f"P{e['player']} sets {e['district']} prices: {groups_str(e['store'])}"
    if t == "anchor_purchase":
        items = ", ".join(f"{n} {c} @${p}" for c, p, n in e["items"])
        return f"P{e['player']} buys at P{e['seller']}'s harbor: {items}"
    if t == "bank_load":
        return f"P{e['player']} loads from the Bank: " + ", ".join(f"{n} {c}" for c, _, n in e["items"])
    if t == "bank_bid":
        ob = f" (outbids P{e['outbid']})" if e["outbid"] is not None else ""
        return f"P{e['player']} bids {e['bid']} on {e['lot']['kind']} lot {ROMAN[e['lot']['lot']]}{ob}"
    if t == "bank_win":
        g = e["gained"]
        got = f"${g}" if isinstance(g, int) else counts_str(g)
        return f"P{e['player']} wins {e['lot']['kind']} lot {ROMAN[e['lot']['lot']]} for {e['bid']}: gets {got}"
    if t == "delivery":
        bids = ", ".join(f"P{s}:${b}" for s, b in e["bids"])
        extra = (" extras " + ", ".join(f"P{s}:+${b}" for s, b in e["extras"])) if e["extras"] else ""
        how = "accepts" if e["accepted"] else "buys out"
        return (f"Delivery by P{e['seller']} of {counts_str(e['lot'])}: bids {bids}{extra}; "
                f"P{e['seller']} {how} P{e['winner']}'s ${e['price']}")
    if t == "end_triggered":
        return f"*** Two colours exhausted: game ends after P{e['player']}'s turn"
    if t == "turn_end":
        return f"(end of P{e['player']}'s turn)"
    if t == "game_end":
        ws = ", ".join(f"P{w}" for w in e["winners"])
        st = " (STALLED)" if e["stalled"] else ""
        return f"=== Game over after {e['turns']} turns{st}. Winner(s): {ws}"
    return str(e)


def render_scores(scores: list, bots: list = None) -> str:
    head = f"{'':<16}{'total':>6}{'cash':>6}{'island':>7}{'disc':>8}{'harbor':>7}{'ship':>5}{'hold':>5}{'loans':>6}"
    rows = [head]
    for i, s in enumerate(scores):
        name = f"P{i}" + (f" {bots[i]}" if bots else "")
        disc = f"{s['discarded'] or '-'}x{s['discarded_count']}" if s["discarded"] else "-"
        rows.append(f"{name:<16}{s['total']:>6}{s['cash']:>6}{s['island_value']:>7}{disc:>8}"
                    f"{s['harbor_value']:>7}{s['ship_value']:>5}{s['holding_value']:>5}{-s['loan_penalty']:>6}")
    return "\n".join(rows)

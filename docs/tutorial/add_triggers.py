"""Adds the structured fields the simulator uses to tutorial_steps.json, keeping every original
field (id, chapter, trigger, highlight, text, requires, tip) untouched.

Structured fields per step:
  mode      "sequence" (fires in the order of the top-level "sequence" list) or
            "conditional" (fires once, whenever its trigger matches, once its chapter is armed)
  when      the trigger as an engine event + condition (see python/container_sim/tutorial.py):
              {"event": <log event type or hook>, <field filters>..., "condition": <name>, "value": n}
              {"after": "<step id>"}       right after that step closed
            log events: setup turn_start loan interest seize forgiven action prices anchor_purchase
                        bank_load bank_bid bank_win delivery end_triggered turn_end game_end
            hooks (Python engine only, not written to the log): decision delivery_start
                        delivery_bids game_over
            "any" matches every log event and hook (used with a condition).
  move      null (Continue) or the required move:
              {"action": {...pattern}} | {"actions": [pattern, pattern]} | {"set_prices": {...}}
              {"harbor_purchase": {...}} | {"accept": true} | {"bid": {}} | {"loan": {"take": 1}}
  optional  true if the player may Continue instead (the tutorial then makes the move for them)
  areas     board areas the renderer highlights
  template  popup text with {placeholders} filled from engine data (rule numbers, bids, scores)

Run once after build_steps.py:  python add_triggers.py
"""

import json
import pathlib

here = pathlib.Path(__file__).parent
path = here / "tutorial_steps.json"
data = json.loads(path.read_text(encoding="utf-8"))

S = {}  # id -> structured fields


def seq(sid, when, areas, move=None, template=None, optional=False, note=None):
    S[sid] = {"mode": "sequence", "when": when, "move": move, "optional": optional, "areas": areas}
    if template:
        S[sid]["template"] = template
    if note:
        S[sid]["note"] = note


def cond(sid, when, areas, move=None, template=None, note=None):
    seq(sid, when, areas, move, template, note=note)
    S[sid]["mode"] = "conditional"


after = lambda sid: {"after": sid}

# Chapter 1
seq("1.1", {"event": "setup"}, ["table"])
seq("1.2", after("1.1"), ["you.factory"])
seq("1.3", after("1.2"), ["you.harbor"])
seq("1.4", after("1.3"), ["you.ship", "island"],
    template="This is your ship. It carries up to {ship_capacity} containers to Container Island, where they're sold at auction.")
seq("1.5", after("1.4"), ["red.factory", "you.harbor", "yellow.ship", "island"])
seq("1.6", after("1.5"), ["bank"])
seq("1.7", after("1.6"), ["actions"])
# Chapter 2
seq("2.1", {"event": "decision", "player": "you", "nth_turn": 1}, ["actions"], {"action": {"kind": "produce"}})
seq("2.2", {"event": "action", "player": "you", "kind": "produce", "first": True}, ["you.cash", "yellow.cash"],
    template="Producing costs ${produce_wage} in union wages, paid to the player on your right. It's ${produce_wage} no matter how many containers you make.")
seq("2.3", after("2.2"), ["you.factory"])
seq("2.4", after("2.3"), ["you.factory"], {"set_prices": {"district": "factory", "new_price": 2}},
    template="Now set a price by placing it in a lot (${factory_price_min} to ${factory_price_max}). Opponents pay you that price to buy it. Try $2.")
seq("2.5", after("2.4"), ["you.factory"],
    template="Your factory can hold {factory_storage} containers per factory. When it's full, you can't produce more until someone buys.")
seq("2.6", {"event": "action", "player": "red", "kind": "factory_purchase", "seller": "you"}, ["you.cash", "red.cash"],
    template="Red bought your container for ${sale_price}. You spent ${produce_wage} on wages, so that's ${sale_profit} profit.")
seq("2.7", after("2.6"), ["you.factory"])
seq("2.8", {"event": "decision", "player": "you", "nth_turn": 2}, ["actions", "you.factory"],
    {"action": {"kind": "build_factory"}}, optional=True,
    template="More factories mean more containers per Produce, in more colors. Each new factory costs more than the last and must be a new color. (Factory costs: {factory_costs}; your next one costs ${next_factory_cost}.)")
# Chapter 3
seq("3.1", {"event": "decision", "player": "you"}, ["red.factory"],
    note="Merged with 3.2: choosing the seller and the containers is one decision in the simulator, so 3.1 is shown first and closed by the 3.2 move.")
seq("3.2", after("3.1"), ["red.factory"], {"action": {"kind": "factory_purchase", "seller": "red", "count": 1, "price": 2}})
seq("3.3", {"event": "action", "player": "you", "kind": "factory_purchase", "first": True}, ["you.harbor"],
    {"set_prices": {"district": "harbor", "new_price": 4}},
    template="It now sits in your harbor (prices ${harbor_price_min} to ${harbor_price_max}). Set a higher price than you paid. That markup is your profit when a ship buys them.")
seq("3.4", after("3.3"), ["you.harbor"],
    template="Each warehouse you build raises your harbor's storage limit by 1. You can have up to {max_warehouses}. (Warehouse costs: {warehouse_costs}.)")
seq("3.5", {"event": "action", "player": "yellow", "kind": "sail", "to": "you.harbor"}, ["yellow.ship", "you.harbor"])
seq("3.6", {"event": "anchor_purchase", "player": "yellow", "seller": "you"}, ["you.cash"],
    template="You paid ${harbor_buy_price} for that container and sold it for ${harbor_sale_price}. That's the middleman's margin.")
seq("3.7", after("3.6"), ["you.harbor"])
cond("3.8", {"event": "turn_end", "player": "you", "condition": "harbor_full_unsold_turns", "value": 2}, ["you.harbor", "actions"])
# Chapter 4
seq("4.1", {"event": "decision", "player": "you"}, ["you.ship"], {"action": {"kind": "sail", "to": "ocean"}})
seq("4.2", {"event": "action", "player": "you", "kind": "sail", "to": "ocean"}, ["red.harbor"],
    {"action": {"kind": "sail", "to": "red.harbor"}})
seq("4.3", {"event": "action", "player": "you", "kind": "sail", "to": "red.harbor"}, ["red.harbor", "you.ship"],
    {"harbor_purchase": {"count": 3}},
    template="Buy containers and load them on your ship. It holds {ship_capacity} at most, and you can never unload them except at the island.")
seq("4.4", {"event": "decision", "player": "you"}, ["you.ship", "island"],
    {"actions": [{"kind": "sail", "to": "ocean"}, {"kind": "sail", "to": "island"}]})
seq("4.5", {"event": "delivery_start", "seller": "you"}, ["red.cash", "yellow.cash"])
seq("4.6", {"event": "delivery_bids", "seller": "you"}, ["island"],
    template="{bids_text} {winner_name}'s bid is the highest.")
seq("4.7", after("4.6"), ["actions"],
    template="If you accept, {winner_name} pays you ${price} and the government pays you another ${price}. That's ${double_price} for one delivery.")
seq("4.8", after("4.7"), ["actions"], {"accept": True},
    template="Or buy them yourself by paying ${price} to the Off-Shore Bank. Then the containers score for you instead.")
seq("4.9", {"event": "delivery", "seller": "you", "accepted": True}, ["red.island"],
    template="The containers now belong to {winner_name} and will count toward {winner_name}'s final score.")
seq("4.10", {"event": "delivery_start", "bidder": "you"}, ["you.cash", "you.bluff"], {"bid": {}},
    note="Bluff cards are simulated: you bid an amount, then add 0-2 $0 bluff cards. Others see only the number of facedown cards.")
cond("4.11", {"event": "delivery_bids", "condition": "tie"}, ["island"])
seq("4.12", after("4.9"), ["you.cash"])
# Chapter 5
seq("5.1", {"event": "delivery_start", "bidder": "you"}, ["you.card"],
    template="This is your secret scoring card: {card_text}. It says what each color on the island is worth to you at the end. Nobody else can see it.")
seq("5.2", after("5.1"), ["you.card", "island"],
    template="Add up what this load ({load_text}) is worth to you, using your card: about ${load_value}. Bid less than that, or you're overpaying.")
seq("5.3", after("5.2"), ["you.card"],
    template="This is your two-value color ({two_value_colour}). Each one is worth ${two_value_high} if you own at least one container of every color on the island, and ${two_value_low} if you don't.")
cond("5.4", {"event": "any", "condition": "your_island_colour_at_least", "value": 3}, ["you.island"])
cond("5.5", after("5.4"), ["you.island"])
cond("5.6", {"event": "delivery_start", "bidder": "you", "condition": "load_has_your_two_value"}, ["island", "you.card"])
cond("5.7", {"event": "delivery", "seller": "you"}, ["opponents.island"])
# Chapter 6
seq("6.1", {"event": "any", "condition": "your_cash_below", "value": 5}, ["bank"], {"loan": {"take": 1}}, optional=True,
    template="Short on cash? Take a ${loan_amount} loan from the Bank at any time, even during someone else's turn. You can hold {max_loans} loans at most.")
seq("6.2", {"event": "interest", "player": "you"}, ["bank"],
    template="Each loan costs ${interest} interest at the start of every turn. That interest goes into the Bank's cash lots, which players can win.")
seq("6.3", after("6.2"), ["you.loans"],
    template="Repay a loan by paying back the full ${loan_amount} on your turn. Any loan left at the end costs you ${loan_penalty}.")
seq("6.4", {"event": "decision", "player": "you", "condition": "container_lot_available"}, ["bank"],
    note="The tutorial seed puts the Bank containers in lots I and II (rulebook setup), not lot III. "
         "Merged with 6.5: picking the lot and the bid is one decision in the simulator.")
seq("6.5", after("6.4"), ["bank"], {"action": {"kind": "call_bank", "lot_kind": "container", "bid": 3}})
seq("6.6", after("6.5"), ["table"])
seq("6.7", {"event": "bank_win", "player": "you"}, ["you.holding"])
seq("6.8", after("6.7"), ["bank"],
    template="Your ${bank_bid} was paid into the Bank's cash lots, $1 at a time starting from lot I. Those lots are now worth more for the next cash auction.")
cond("6.9", {"event": "turn_end", "player": "you", "condition": "factory_full_turns", "value": 2}, ["bank"])
cond("6.10", {"event": "seize", "victim": "you"}, ["you.island", "bank"])
# Chapter 7
seq("7.1", {"event": "any", "condition": "min_supply_at_most", "value": 2}, ["supply"])
seq("7.2", {"event": "any", "condition": "exhausted_colours_at_least", "value": 1}, ["supply"])
seq("7.3", after("7.2"), ["you.ship", "you.harbor"],
    template="Tip: Near the end, containers left in your factory score ${leftover_factory}. Containers in your harbor score ${leftover_harbor}, and on your ship or in the Bank holding area ${leftover_ship}.")
seq("7.4", {"event": "game_over"}, ["bank"])
seq("7.5", {"event": "game_end"}, ["you.island"],
    template="Step 1: Your most common color on the island is thrown away. (You discard {discarded_text}.)")
seq("7.6", after("7.5"), ["you.card", "you.island"],
    template="Step 2: The rest are scored with your card. Your two-value color is checked for one of every color. (Island: ${island_value}.)")
seq("7.7", after("7.6"), ["you.ship", "you.holding", "you.harbor", "you.factory"],
    template="Step 3: Leftover containers: ${leftover_ship} on your ship or at the Bank, ${leftover_harbor} in your harbor, ${leftover_factory} in your factory. (You: ${leftover_total}.)")
seq("7.8", after("7.7"), ["you.loans"],
    template="Step 4: Each loan you still hold costs ${loan_penalty}. (You: -${your_loan_penalty}.)")
seq("7.9", after("7.8"), ["scores"], {"show_results": True},
    template="Step 5: Add up your cash. Most money wins. A tie goes to whoever has the most containers left in their factory. (Your total: ${your_total}.)")
seq("7.10", after("7.9"), ["scores"])
# Strategy tips (armed after Chapter 6)
cond("T.1", {"event": "turn_end", "player": "you", "condition": "factory_full_turns", "value": 2}, ["you.factory"])
cond("T.2", {"event": "decision", "player": "you", "condition": "cheap_opponent_harbor", "value": 4}, ["opponents.harbor"])
cond("T.3", {"event": "turn_end", "player": "you", "condition": "idle_cash_turns", "value": 3}, ["you.cash"])
cond("T.4", {"event": "your_bid", "condition": "bid_above_load_value"}, ["you.card"],
    note="Fires after you enter the bid (the simulator has no 'about to' moment); it warns, it does not undo.")
cond("T.5", {"event": "delivery", "condition": "opponent_won_twice_high", "value": 10}, ["opponents.island"])
cond("T.6", {"event": "any", "condition": "your_island_colours", "value": 4}, ["you.island"])
cond("T.7", {"event": "action", "player": "you", "kind": "build_factory", "condition": "third_factory_before_second_warehouse"},
     ["you.factory"])
cond("T.8", {"event": "delivery_bids", "seller": "you", "condition": "winner_is_leader_with_two_value"}, ["actions"],
     note="'Likely two-value colour' uses the engine's knowledge of the leader's card.")
cond("T.9", {"event": "any", "condition": "near_default"}, ["you.loans"])

data["note"] = ("Plain-language 'trigger' fields are kept; 'when', 'move', 'mode', 'areas' and 'template' are the "
                "structured versions the Python tutorial runs (see add_triggers.py).")
data["seed"] = 2026
# Firing order of the sequence steps (4.10 comes after Chapter 5's 5.1-5.3: it is the bid they lead up to).
data["sequence"] = [
    "1.1", "1.2", "1.3", "1.4", "1.5", "1.6", "1.7",
    "2.1", "2.2", "2.3", "2.4", "2.5", "2.6", "2.7", "2.8",
    "3.1", "3.2", "3.3", "3.4", "3.5", "3.6", "3.7",
    "4.1", "4.2", "4.3", "4.4", "4.5", "4.6", "4.7", "4.8", "4.9", "4.12",
    "5.1", "5.2", "5.3", "4.10",
    "6.1", "6.2", "6.3", "6.4", "6.5", "6.6", "6.7", "6.8",
    "7.1", "7.2", "7.3", "7.4", "7.5", "7.6", "7.7", "7.8", "7.9", "7.10",
]
data["script_ends_after"] = "6.8"
data["chapter_arms"] = {"T": "6.8"}

ids = [s["id"] for s in data["steps"]]
missing = [i for i in ids if i not in S]
assert not missing, missing
for s in data["steps"]:
    s.update(S[s["id"]])
path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"structured {len(S)} steps")

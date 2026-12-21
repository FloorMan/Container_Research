# container_sim (Python)

Pure-Python engine, rule-equivalent to `../rust` (seeded games produce byte-for-byte the same
JSON event log; see `tests/test_crosscheck.py`). No runtime dependencies; `pytest` for tests and
optionally `matplotlib` for `replay --plot`.

```powershell
cd python
python -m venv .venv; .venv\Scripts\python -m pip install pytest
.venv\Scripts\python -m pytest -q
.venv\Scripts\python -m container_sim run --lineup producer-v0,trader-v0,producer-v0,trader-v0 --games 200
.venv\Scripts\python -m container_sim game --lineup random,producer-v0,trader-v0 --seed 4 --log game.json --show
.venv\Scripts\python -m container_sim replay game.json          # interactive: Enter/n, p, g N, e, q
.venv\Scripts\python -m container_sim replay game.json --dump   # every turn as text
```

Logs written by the Rust CLI (`container-sim game ... --log x.json`) replay the same way.

## Graphical board (desktop window)

Tkinter, part of the standard library, so there is nothing extra to install. The window draws the
whole table: supply, player boards (harbor and factory districts, warehouses, factories, storage
lots and prices), ships, Container Island with each player's scoring area, the Off-Shore Bank
(lots, auctions, holding areas), money cards, $0 bluff cards, loans and scoring cards.

```powershell
python -m container_sim gui                                   # start menu
python -m container_sim tutorial --gui                        # tutorial, you click the moves
python -m container_sim tutorial --gui --mode watch           # tutorial, a bot plays Blue
python -m container_sim replay game.json --gui                # any saved log (Python or Rust)
python -m container_sim game --lineup producer,trader,bluffer --seed 4 --gui   # move by move
```

* **Replay:** play/pause, speed, step buttons, a slider, the arrow keys / Home / End / Space, a
  "show secret cards" switch and a final score table. A scrollable move list on the right shows
  the whole game (the current move highlighted, later ones greyed); click a move to jump to it.
  Saved logs step turn by turn; `game --gui`
  records a snapshot after every move. Rust-only strategy bots (balanced, shipper, ...) can be
  watched by writing a log with the Rust CLI and opening it with `replay --gui`.
* **Tutorial:** the same steps as the text tutorial appear as textbox popups with the relevant
  areas outlined in gold. In play mode your legal moves are buttons in the right panel (the move
  the tutorial wants is highlighted), with price spinners, bid boxes and loan buttons. Watch mode
  has an auto-continue switch and a speed slider. At the end you can save the log or open it as a
  replay. The move buttons and the recent-moves log scroll (scrollbar or mouse wheel).
* **Zoom (every window):** Ctrl + / Ctrl − / Ctrl 0, or Ctrl+mouse wheel; a touchpad pinch works
  too (Windows sends it as Ctrl+wheel). Text and panels scale; above 100% the board is magnified
  around the pointer and can be dragged or scrolled (Shift+wheel scrolls sideways).



```python
from container_sim import Bot, play_game, make_bot, bot_seed, GameOptions

class MyBot(Bot):
    def name(self): return "mine"
    def choose_action(self, view, legal):      # legal[0] is always pass
        for i, a in enumerate(legal):
            if a.kind == "produce":
                return i
        return 0
    # optional overrides: set_prices, harbor_purchase, bank_load, choose_bid_containers,
    # auction_bid, tiebreak_extra, choose_tie_winner, accept_or_buyout, manage_loans,
    # choose_seizure, choose_discard_tie  (see container_sim/bot.py)

bots = [MyBot(), make_bot("producer-v0"), make_bot("trader-v0")]
print(play_game(bots, seed=1, options=GameOptions()).summary_json())
```

`view.state` is the full public state (`players[i].cash`, `.factory`, `.harbor`, `.ship`, ...),
`view.me` your seat, `view.card` your scoring card. Register a bot for the CLI with
`container_sim.bots.BOTS["mine"] = lambda seed: MyBot()`.

## Tutorial mode

```
python -m container_sim tutorial                 # play: you are Blue, type the moves
python -m container_sim tutorial --mode watch    # a bot plays Blue, 2 s pause per popup
python -m container_sim tutorial --no-tips --pause 1 --color --log tut.json
```

A 3-player game (You = Blue vs Red and Yellow bots, seed 2026) scripted through
Chapter 6 of `docs/tutorial/tutorial.md`: Red buys your container at $2, Red bids
$9 and Yellow $6 on your first shipment, and so on. After step 6.8 the bots play
normally and only Tip popups fire. In play mode each popup waits for Enter, or for
the exact move it asks for (other moves are refused); optional moves can be left
to the tutorial with Enter. Numbers in popups (prices, bids, rule values, scores)
are filled in from the engine.

Steps are data: `docs/tutorial/tutorial_steps.json` keeps the original fields
(`id, chapter, trigger, highlight, text, requires, tip`) and adds structured
`mode` (sequence / conditional), `when` (engine event + condition), `move`,
`optional`, `areas` and `template`. `docs/tutorial/add_triggers.py` regenerates
them. Highlights are approximated in the text board (`=>` markers / dimming).

## Money cards and bluff cards

Cash is held as cards ($1, $2, $5, $10, $20), and under the 10th Anniversary rules everyone
also has two $0 bluff cards. In a delivery auction a bot can add bluff cards to its facedown
bid (`Bot.auction_bluffs`, `Bot.tiebreak_bluffs`) and choose which cards make up the bid
(`Bot.bid_makeup`, default fewest cards). The public information is the number of cards:
`view.hand_cards(p)` and, during an auction, `view.bid_cards`. The board shows each player's
card count, and the event log records `bid_cards` and `bluffs` for every delivery. The
`bluffer` bot plays like `trader-v0` but adds 0-2 random bluff cards to every bid. See RULES.md.

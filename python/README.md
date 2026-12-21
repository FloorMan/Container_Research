# container_sim (Python)

Pure-Python engine, rule-equivalent to `../rust` (seeded games produce byte-for-byte the same
JSON event log; see `tests/test_crosscheck.py`). No runtime dependencies; `pytest` for tests and
optionally `matplotlib` for `replay --plot`.

```powershell
cd python
python -m venv .venv; .venv\Scripts\python -m pip install pytest
.venv\Scripts\python -m pytest -q
.venv\Scripts\python -m container_sim run --lineup producer,trader,producer,trader --games 200
.venv\Scripts\python -m container_sim game --lineup random,producer,trader --seed 4 --log game.json --show
.venv\Scripts\python -m container_sim replay game.json          # interactive: Enter/n, p, g N, e, q
.venv\Scripts\python -m container_sim replay game.json --dump   # every turn as text
```

Logs written by the Rust CLI (`container-sim game ... --log x.json`) replay the same way.

## Writing a bot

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

bots = [MyBot(), make_bot("producer"), make_bot("trader")]
print(play_game(bots, seed=1, options=GameOptions()).summary_json())
```

`view.state` is the full public state (`players[i].cash`, `.factory`, `.harbor`, `.ship`, ...),
`view.me` your seat, `view.card` your scoring card. Register a bot for the CLI with
`container_sim.bots.BOTS["mine"] = lambda seed: MyBot()`.

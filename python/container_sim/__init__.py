"""Container board-game simulator (Python edition; rule-equivalent to the Rust engine).

    from container_sim import play_game, make_bot, GameOptions, bot_seed
    seed = 42
    bots = [make_bot(n, bot_seed(seed, s)) for s, n in enumerate(["random", "producer-v0", "trader-v0"])]
    result = play_game(bots, seed, GameOptions(log=True))
"""

from .bot import Bot
from .bots import BOTS, ProducerBot, RandomBot, TraderBot, make_bot
from .engine import Game, GameResult, ScoreBreakdown, legal_actions, new_state, play_game, snapshot
from .model import COLOUR_NAMES, Action, GameOptions, LoanDecision, Lot, PlayerView
from .rng import SplitMix64, bot_seed

__all__ = [
    "Bot", "BOTS", "ProducerBot", "RandomBot", "TraderBot", "make_bot", "Game", "GameResult",
    "ScoreBreakdown", "legal_actions", "new_state", "play_game", "snapshot", "COLOUR_NAMES",
    "Action", "GameOptions", "LoanDecision", "Lot", "PlayerView", "SplitMix64", "bot_seed",
]

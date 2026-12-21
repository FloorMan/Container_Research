"""Many-game runner (mirror of rust/src/runner.rs, single process or multiprocessing)."""

from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass, field

from .bots import make_bot
from .engine import play_game
from .model import GameOptions, colour_name
from .rng import MASK, bot_seed


@dataclass
class RunConfig:
    lineup: list
    games: int = 100
    seed: int = 1
    rotate: bool = True
    options: GameOptions = field(default_factory=GameOptions)
    processes: int = 1


def game_seed(base: int, game: int) -> int:
    return (base + game) & MASK


def seat_slots(n: int, game: int, rotate: bool) -> list:
    r = game % n if rotate else 0
    return [(s + r) % n for s in range(n)]


def run_one(cfg: RunConfig, game: int) -> dict:
    n = len(cfg.lineup)
    seed = game_seed(cfg.seed, game)
    slots = seat_slots(n, game, cfg.rotate)
    bots = [make_bot(cfg.lineup[slots[s]], bot_seed(seed, s)) for s in range(n)]
    r = play_game(bots, seed, cfg.options)
    return {"game": game, "seed": seed, "seat_slot": slots, "result": r}


def _run_one_star(args):
    return run_one(*args)


def run_games(cfg: RunConfig) -> list:
    if cfg.processes > 1:
        from multiprocessing import Pool

        with Pool(cfg.processes) as pool:
            return pool.map(_run_one_star, [(cfg, g) for g in range(cfg.games)], chunksize=4)
    return [run_one(cfg, g) for g in range(cfg.games)]


def wilson(successes: float, n: float) -> tuple:
    if n <= 0:
        return (0.0, 0.0)
    z = 1.959964
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def summarize(cfg: RunConfig, records: list) -> dict:
    n = len(cfg.lineup)
    keys = ["total", "cash", "island_value", "harbor_value", "ship_value", "holding_value", "loan_penalty"]
    slots = [dict(games=0, win_share=0.0, **{k: 0.0 for k in keys}, min_total=None, max_total=None) for _ in range(n)]
    rounds = [r["result"].rounds for r in records]
    stalled = sum(1 for r in records if r["result"].stalled)
    for r in records:
        res = r["result"]
        k = len(res.winners)
        for seat in range(n):
            s = slots[r["seat_slot"][seat]]
            sc = res.scores[seat]
            s["games"] += 1
            if seat in res.winners:
                s["win_share"] += 1.0 / k
            for key in keys:
                s[key] += getattr(sc, key)
            s["min_total"] = sc.total if s["min_total"] is None else min(s["min_total"], sc.total)
            s["max_total"] = sc.total if s["max_total"] is None else max(s["max_total"], sc.total)
    return {
        "games": len(records),
        "mean_rounds": sum(rounds) / max(len(rounds), 1),
        "min_rounds": min(rounds, default=0),
        "max_rounds": max(rounds, default=0),
        "stalled": stalled,
        "slots": slots,
    }


def print_summary(cfg: RunConfig, s: dict) -> None:
    g = max(s["games"], 1)
    print(f"{s['games']} games, {len(cfg.lineup)} players, ruleset {cfg.options.ruleset}, "
          f"length {cfg.options.length}, rotate seats: {cfg.rotate}")
    print(f"rounds: mean {s['mean_rounds']:.1f} (min {s['min_rounds']}, max {s['max_rounds']}); "
          f"stalled {s['stalled']} ({100 * s['stalled'] / g:.1f}%)")
    print(f"{'slot':<14} {'win%':>7} {'95% CI':>15} {'score':>7} {'cash':>6} {'island':>6} "
          f"{'harbor':>6} {'ship':>5} {'hold':>5} {'loans':>6} {'min':>5} {'max':>5}")
    for i, st in enumerate(s["slots"]):
        n = max(st["games"], 1)
        lo, hi = wilson(st["win_share"], st["games"])
        print(f"{f'{i}:{cfg.lineup[i]}':<14} {100 * st['win_share'] / n:>6.1f}% {100 * lo:>6.1f}%-{100 * hi:>5.1f}% "
              f"{st['total'] / n:>7.1f} {st['cash'] / n:>6.1f} {st['island_value'] / n:>6.1f} "
              f"{st['harbor_value'] / n:>6.1f} {st['ship_value'] / n:>5.1f} {st['holding_value'] / n:>5.1f} "
              f"{-st['loan_penalty'] / n:>6.1f} {st['min_total']:>5} {st['max_total']:>5}")


def write_csv(path: str, cfg: RunConfig, records: list) -> None:
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["game", "seed", "seat", "slot", "bot", "cash", "island_value", "island_scored", "discarded",
                    "harbor_value", "ship_value", "holding_value", "loan_penalty", "total", "factory_containers",
                    "win_share", "rounds", "turns", "stalled"])
        for r in records:
            res = r["result"]
            k = len(res.winners)
            for seat, sc in enumerate(res.scores):
                w.writerow([r["game"], r["seed"], seat, r["seat_slot"][seat], cfg.lineup[r["seat_slot"][seat]],
                            sc.cash, sc.island_value, sc.island_scored,
                            "" if sc.discarded is None else colour_name(sc.discarded),
                            sc.harbor_value, sc.ship_value, sc.holding_value, sc.loan_penalty, sc.total,
                            sc.factory_containers, f"{(1.0 / k if seat in res.winners else 0.0):.4f}",
                            res.rounds, res.turns, str(res.stalled).lower()])


def write_jsonl(path: str, records: list) -> None:
    with open(path, "w") as f:
        for r in records:
            d = {"game": r["game"], "seed": str(r["seed"]), "seat_slot": r["seat_slot"]}
            d.update(r["result"].summary_json())
            f.write(json.dumps(d) + "\n")

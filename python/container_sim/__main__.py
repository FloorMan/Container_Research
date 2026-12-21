"""Command line: ``python -m container_sim {run,game,replay,bots} ...``"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

from .bots import BOTS, make_bot
from .engine import play_game
from .model import GameOptions
from .render import render_scores, render_snapshot
from .replay import Replay
from .rng import bot_seed
from .runner import RunConfig, print_summary, run_games, summarize, write_csv, write_jsonl


def _rules(p):
    p.add_argument("--ruleset", choices=["anniversary", "classic"], default="anniversary")
    p.add_argument("--length", choices=["short", "standard", "extended"], default="standard")
    p.add_argument("--max-rounds", type=int, default=150)


def _lineup(s: str) -> list:
    l = [x.strip() for x in s.split(",")]
    if not 3 <= len(l) <= 5:
        raise SystemExit("lineup must name 3-5 bots")
    for b in l:
        if b not in BOTS:
            raise SystemExit(f"unknown bot {b} (known: {', '.join(BOTS)})")
    return l


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="container_sim", description="Container board-game simulator")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="play many games and print statistics")
    r.add_argument("--lineup", required=True)
    r.add_argument("--games", type=int, default=100)
    r.add_argument("--seed", type=int, default=1)
    r.add_argument("--no-rotate", action="store_true")
    r.add_argument("--processes", type=int, default=1)
    r.add_argument("--csv")
    r.add_argument("--jsonl")
    _rules(r)

    g = sub.add_parser("game", help="play one game; optionally write a JSON log / show the board")
    g.add_argument("--lineup", required=True)
    g.add_argument("--seed", type=int, default=1)
    g.add_argument("--log")
    g.add_argument("--show", action="store_true", help="print the final board")
    g.add_argument("--gui", action="store_true", help="watch the game move by move in the graphical board")
    _rules(g)

    v = sub.add_parser("replay", help="step through a JSON game log (from Rust or Python)")
    v.add_argument("log")
    v.add_argument("--dump", action="store_true", help="print every turn non-interactively")
    v.add_argument("--turn", type=int, help="print one frame")
    v.add_argument("--plot", help="save a cash/island chart (needs matplotlib)")
    v.add_argument("--no-color", action="store_true")
    v.add_argument("--gui", action="store_true", help="open the log in the graphical board")

    t = sub.add_parser("tutorial", help="guided tutorial game (You = Blue vs Red and Yellow)")
    t.add_argument("--mode", choices=["play", "watch"], default="play")
    t.add_argument("--pause", type=float, default=2.0, help="seconds per popup in watch mode")
    t.add_argument("--no-tips", action="store_true", help="switch Tip popups off")
    t.add_argument("--color", action="store_true", help="ANSI colours / dimming for highlights")
    t.add_argument("--log", help="also save the game's JSON log (replayable)")
    t.add_argument("--gui", action="store_true", help="graphical board with popups and clickable moves")

    sub.add_parser("gui", help="graphical start menu (tutorial, replays, bot games)")

    sub.add_parser("bots", help="list bots")

    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    if a.cmd == "gui":
        from .gui import run_launcher

        run_launcher()
        return 0
    if a.cmd == "tutorial" and a.gui:
        from .gui import run_tutorial_gui

        run_tutorial_gui(watch=a.mode == "watch", tips=not a.no_tips)
        return 0
    if a.cmd == "replay" and a.gui:
        from .gui import run_replay

        run_replay(a.log)
        return 0
    if a.cmd == "tutorial":
        from .tutorial import TextUI, run_tutorial

        ui = TextUI(interactive=a.mode == "play", pause=a.pause, color=a.color)
        res, d = run_tutorial(a.mode, a.pause, not a.no_tips, ui)
        if a.log:
            with open(a.log, "w") as f:
                json.dump(res.log, f, separators=(",", ":"))
            print(f"wrote {a.log}")
        return 0
    if a.cmd == "bots":
        print("\n".join(BOTS))
        return 0
    if a.cmd in ("run", "game"):
        opts = GameOptions(ruleset=a.ruleset, length=a.length, max_rounds=a.max_rounds)
    if a.cmd == "run":
        cfg = RunConfig(_lineup(a.lineup), a.games, a.seed, not a.no_rotate, opts, a.processes)
        t0 = time.time()
        recs = run_games(cfg)
        dt = time.time() - t0
        print_summary(cfg, summarize(cfg, recs))
        print(f"elapsed {dt:.2f}s ({len(recs) / max(dt, 1e-9):.1f} games/s)")
        if a.csv:
            write_csv(a.csv, cfg, recs)
            print(f"wrote {a.csv}")
        if a.jsonl:
            write_jsonl(a.jsonl, recs)
            print(f"wrote {a.jsonl}")
    elif a.cmd == "game":
        lineup = _lineup(a.lineup)
        opts.log = bool(a.log)
        bots = [make_bot(n, bot_seed(a.seed, s)) for s, n in enumerate(lineup)]
        res = play_game(bots, a.seed, opts)
        print(json.dumps(res.summary_json()))
        if a.show:
            print(render_scores([s.to_json() for s in res.scores], lineup))
        if a.log:
            with open(a.log, "w") as f:
                json.dump(res.log, f, separators=(",", ":"))
            print(f"wrote {a.log}")
        if a.gui:
            from .gui import run_bot_game

            run_bot_game(lineup, a.seed, GameOptions(ruleset=a.ruleset, length=a.length, max_rounds=a.max_rounds))
    elif a.cmd == "replay":
        rp = Replay.load(a.log)
        color = not a.no_color and sys.stdout.isatty() and os.name != "nt" or (not a.no_color and "WT_SESSION" in os.environ)
        if a.plot:
            rp.plot(a.plot)
            print(f"wrote {a.plot}")
        if a.turn is not None:
            print(rp.render_frame(max(0, min(a.turn, len(rp) - 1)), color))
        elif a.dump:
            for i in range(len(rp)):
                print(rp.render_frame(i, color))
                print()
        elif not a.plot:
            rp.interactive(color)
    return 0


if __name__ == "__main__":
    sys.exit(main())

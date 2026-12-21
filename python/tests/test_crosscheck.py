"""Rust/Python equivalence: identical JSON logs for seeded games.

* Always: compare against golden logs written by the Rust CLI (tests/fixtures).
* If the Rust binary is built (cargo build --release), also compare fresh games.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

from container_sim import GameOptions, bot_seed, make_bot, play_game
from container_sim.replay import Replay

HERE = Path(__file__).parent
ROOT = HERE.parent.parent
FIXTURES = HERE / "fixtures"


def python_log(lineup, seed, ruleset):
    bots = [make_bot(n, bot_seed(seed, s)) for s, n in enumerate(lineup)]
    res = play_game(bots, seed, GameOptions(ruleset=ruleset, log=True))
    return json.loads(json.dumps(res.log))


@pytest.mark.parametrize("fixture,lineup,seed,ruleset", [
    ("rust_anniversary_seed4.json", ["random", "producer-v0", "trader-v0"], 4, "anniversary"),
    ("rust_classic_seed9.json", ["producer-v0", "trader-v0", "random", "trader-v0"], 9, "classic"),
    ("rust_bluff_seed7.json", ["bluffer", "random", "bluffer", "producer-v0"], 7, "anniversary"),
])
def test_golden_rust_logs(fixture, lineup, seed, ruleset):
    rust = json.loads((FIXTURES / fixture).read_text())
    py = python_log(lineup, seed, ruleset)
    assert len(rust) == len(py)
    for i, (a, b) in enumerate(zip(rust, py)):
        assert a == b, f"event {i} differs:\nrust {a}\npy   {b}"


def test_replay_reads_rust_log():
    rp = Replay.load(str(FIXTURES / "rust_anniversary_seed4.json"))
    assert len(rp) > 10
    text = rp.render_frame(len(rp) - 1)
    assert "Game over" in text and "total" in text


def _rust_binary():
    for target in ("x86_64-pc-windows-gnu/release/container-sim.exe", "release/container-sim.exe",
                   "release/container-sim"):
        p = ROOT / "rust" / "target" / target
        if p.exists():
            return p
    return None


@pytest.mark.skipif(_rust_binary() is None, reason="Rust binary not built")
@pytest.mark.parametrize("ruleset", ["anniversary", "classic"])
@pytest.mark.parametrize("lineup", [["random"] * 3, ["random", "producer-v0", "trader-v0", "random"],
                                    ["producer-v0", "trader-v0", "random", "trader-v0", "random"],
                                    ["bluffer", "random", "bluffer"]])
def test_fresh_games_match_rust(tmp_path, ruleset, lineup):
    exe = _rust_binary()
    for seed in range(3):
        out = tmp_path / f"r{seed}.json"
        subprocess.run([str(exe), "game", "--lineup", ",".join(lineup), "--seed", str(seed),
                        "--ruleset", ruleset, "--log", str(out)], check=True, capture_output=True)
        assert json.loads(out.read_text()) == python_log(lineup, seed, ruleset)

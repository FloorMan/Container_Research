"""Graphical board: drawing snapshots, action-by-action frames, and full tutorial runs driven
by clicking the window's own buttons. Skipped where Tk cannot open a window."""

import json
import random
import time
from pathlib import Path

import pytest

tk = pytest.importorskip("tkinter")

from container_sim import gui  # noqa: E402
from container_sim.model import GameOptions  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def root():
    try:
        r = tk.Tk()
    except tk.TclError as e:  # no display
        pytest.skip(f"no Tk display: {e}")
    r.geometry("1300x800+0+0")
    yield r
    r.destroy()


@pytest.mark.parametrize("lineup", [["producer", "trader", "bluffer"],
                                    ["producer", "trader", "bluffer", "producer-v0"],
                                    ["producer", "trader", "bluffer", "producer-v0", "random"]])
def test_board_draws_every_frame(root, lineup):
    res, frames = gui.record_game(lineup, 5, GameOptions())
    assert frames[0][0] == "Setup" and frames[-1][0] == "Game over"
    turns = sum(1 for e in res.log if e["type"] == "turn_end")
    assert len(frames) > turns  # finer than turn by turn
    w = gui.replay_from_events(tk.Toplevel(root), res.log, frames=frames)
    w.top.update()
    for i in range(0, len(frames), max(1, len(frames) // 25)):
        w.go(i)
        w.top.update()
        assert len(w.board.find_all()) > 200
    w.go(len(frames) - 1)
    w.top.update()
    hl = {"bank", "supply", "island", "p0.factory", "p1.harbor", "opponents.ship", "p0.cash", "p0.card"}
    assert len(w.board.area_rects(hl)) >= 7
    w.top.destroy()


def test_replays_rust_log(root):
    w = gui.open_replay(tk.Toplevel(root), str(FIXTURES / "rust_bluff_seed7.json"))
    w.go(len(w.frames) - 1)
    w.top.update()
    assert w.final is not None and "Game over" in w.frames[-1][0]
    w.top.destroy()


def test_plain_words():
    assert gui.plain_move({"action": {"kind": "sail", "to": "red.harbor"}}) == "Sail to Red's harbor"
    assert gui.plain_move({"action": {"kind": "factory_purchase", "seller": "red", "count": 1, "price": 2}}) == \
        "Buy 1 container from Red's factory district at $2"
    assert gui.plain_move({"set_prices": {"district": "factory", "new_price": 2}}).endswith("$2 lot")
    assert gui.name_players("P1 sails to P0's harbor", ["You", "Red"]) == "Red sails to You's harbor"


def _buttons(widget, out):
    for c in widget.winfo_children():
        if isinstance(c, tk.Button) and str(c.cget("state")) == "normal":
            out.append(c)
        _buttons(c, out)
    return out


def _drive(t, rng, limit=120.0):
    """Click through the tutorial: Continue on popups, a move in the panel otherwise."""
    end = time.time() + limit
    while t.final_scores is None and time.time() < end:
        t.top.update()
        if t.popup_frame is not None and getattr(t.popup_frame, "_blocking", False):
            b = _buttons(t.popup_frame, [])
            if b:
                b[0].invoke()
            continue
        b = _buttons(t.move_box, [])
        prim = [x for x in b if x.cget("bg") == "#2D7FC1"]
        if prim:
            prim[0].invoke()
        elif b:
            rng.choice(b).invoke()
        else:
            time.sleep(0.002)
    return t.final_scores

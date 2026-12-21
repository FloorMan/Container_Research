"""Tutorial mode: data, scripted watch run, tips switch, play-mode move checking."""
import json
import os
import re

import pytest

from container_sim.tutorial import NullUI, TextUI, build_tutorial, load_steps, run_tutorial

ORIGINAL_FIELDS = ("id", "chapter", "trigger", "highlight", "text", "requires", "tip")


@pytest.fixture(scope="module")
def data():
    return load_steps()


@pytest.fixture(scope="module")
def watch_run():
    ui = NullUI()
    result, d = run_tutorial("watch", pause=0, ui=ui)
    return result, d, ui


def test_steps_have_original_and_structured_fields(data):
    ids = [s["id"] for s in data["steps"]]
    assert len(ids) == len(set(ids))
    for s in data["steps"]:
        for k in ORIGINAL_FIELDS:
            assert k in s, (s["id"], k)
        assert s["mode"] in ("sequence", "conditional"), s["id"]
        assert isinstance(s["when"], dict) and ("event" in s["when"] or "after" in s["when"]), s["id"]
    seq = set(data["sequence"])
    assert seq <= set(ids)
    # every non-tip step is in the scripted sequence or explicitly conditional
    for s in data["steps"]:
        assert (s["id"] in seq) == (s["mode"] == "sequence"), s["id"]


def test_watch_mode_fires_every_sequence_step_in_order(watch_run, data):
    result, d, ui = watch_run
    fired_seq = [sid for sid in d.fired if sid in set(data["sequence"])]
    assert fired_seq == data["sequence"]
    assert [sid for sid, _ in ui.shown] == d.fired
    assert result.log[-1]["type"] == "game_end"


def test_watch_mode_texts_are_filled_in(watch_run):
    _, _, ui = watch_run
    texts = dict(ui.shown)
    for sid, text in ui.shown:
        assert "{" not in text and "}" not in text, (sid, text)
    # scripted numbers come from the engine, not hard-coded strings
    assert "$2" in texts["2.6"]
    assert "Red bid $9" in texts["4.6"] and "Yellow bid $6" in texts["4.6"]


def test_tips_can_be_switched_off(watch_run, data):
    _, d, _ = watch_run
    tips = {s["id"] for s in data["steps"] if s["tip"]}
    ui = NullUI()
    _, d2 = run_tutorial("watch", pause=0, tips=False, ui=ui)
    assert not tips & set(d2.fired)
    assert [sid for sid in d2.fired if sid in set(data["sequence"])] == [x for x in data["sequence"] if x not in tips]


def test_watch_run_is_deterministic(watch_run):
    result, d, _ = watch_run
    result2, d2 = run_tutorial("watch", pause=0, ui=NullUI())
    assert d2.fired == d.fired
    assert json.dumps(result2.log) == json.dumps(result.log)


class _Stop(Exception):
    pass


def test_play_mode_rejects_wrong_move_then_continues(data):
    """Drive play mode through chapter 3 with typed answers; a wrong action number is refused."""
    out = []
    state = {"rejected": False, "tried_wrong": False}

    def inp(prompt):
        if d.fired and "3.7" in d.fired:
            raise _Stop
        if prompt.startswith("[Enter]") or prompt.startswith("Press Enter"):
            return ""
        if prompt.startswith("Do it yourself"):
            return ""  # let the tutorial do optional moves
        if prompt.startswith("Action number"):
            allowed = blue.last_allowed
            if allowed is None:
                return "0"
            if not state["tried_wrong"]:
                wrong = next(i for i in range(len(blue.last_legal)) if i not in allowed)
                state["tried_wrong"] = True
                return str(wrong)
            return str(allowed[0])
        if prompt.startswith("Prices"):
            district, items, target = blue.last_prices
            return " ".join(str(cur or target or 4) for _, cur in items)
        if prompt.startswith("Option"):
            return str((blue.last_allowed or [0])[0])
        if prompt.startswith("Your secret bid"):
            return "3"
        if prompt.startswith("Add $0 bluff"):
            return "1"
        if prompt.startswith("Type 'a'"):
            return "a"
        if prompt.startswith("Top bid"):
            return "a"
        return ""

    def capture(*a):
        text = " ".join(str(x) for x in a)
        if "Not this time" in text:
            state["rejected"] = True
        out.append(text)

    ui = TextUI(interactive=True, pause=0, out=capture, inp=inp, show_events=False)
    game, d, blue = build_tutorial("play", ui=ui)
    with pytest.raises(_Stop):
        game.play()
    assert state["rejected"]
    seq = data["sequence"]
    fired_seq = [sid for sid in d.fired if sid in set(seq)]
    assert fired_seq == seq[: len(fired_seq)]
    assert "3.7" in fired_seq


def test_rule_numbers_in_popups_come_from_engine(watch_run):
    _, d, ui = watch_run
    ctx = d.context()
    assert ctx  # engine-derived template context is non-empty
    texts = dict(ui.shown)
    # step 7.x scoring popups show actual final numbers (digits present)
    assert any(re.search(r"\$\d+", t) for sid, t in ui.shown if sid.startswith("7."))


def test_step_4_10_bid_uses_bluff_cards(watch_run):
    result, d, _ = watch_run
    assert "4.10" in d.fired
    deliveries = [e for e in result.log if e["type"] == "delivery"]
    first_yours = deliveries[0]
    assert first_yours["bids"] == [[1, 9], [2, 6]]
    assert first_yours["bluffs"] == [[1, 0], [2, 1]]
    yellow = next(e for e in deliveries if e["seller"] == 2)
    assert dict(map(tuple, yellow["bluffs"]))[0] == 1  # Blue adds a bluff card at step 4.10
    assert dict(map(tuple, yellow["bid_cards"]))[0] == 3

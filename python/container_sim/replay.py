"""Replay viewer for JSON game logs (written by either engine).

The log is a list of events; ``setup``, every ``turn_end`` and ``game_end`` carry a full state
snapshot, so the viewer steps turn by turn without re-simulating.
"""

from __future__ import annotations

import json

from .render import describe_event, render_scores, render_snapshot


class Replay:
    def __init__(self, events: list):
        self.events = events
        setup = events[0]
        if setup["type"] != "setup":
            raise ValueError("log must start with a setup event")
        self.bots = setup.get("bots")
        self.cards = setup.get("cards")
        # frames: (title, event lines, snapshot)
        self.frames = []
        pending = []
        self.frames.append(("Setup", [describe_event(setup)], setup["state"]))
        for e in events[1:]:
            if e["type"] == "turn_end":
                self.frames.append((f"Turn {e['state']['turn']} (P{e['player']})", pending, e["state"]))
                pending = []
            elif e["type"] == "game_end":
                pending.append(describe_event(e))
                self.frames.append(("Game over", pending, e["state"]))
                self.final = e
                pending = []
            else:
                pending.append(describe_event(e))
        self.final = next((e for e in events if e["type"] == "game_end"), None)

    @classmethod
    def load(cls, path: str) -> "Replay":
        with open(path) as f:
            return cls(json.load(f))

    def __len__(self):
        return len(self.frames)

    def render_frame(self, i: int, color: bool = False, show_cards: bool = True) -> str:
        title, lines, snap = self.frames[i]
        out = [f"=== [{i}/{len(self.frames) - 1}] {title} ==="]
        out += [f"  {l}" for l in lines]
        out.append(render_snapshot(snap, self.bots, self.cards if show_cards else None, color))
        if i == len(self.frames) - 1 and self.final is not None:
            out.append(render_scores(self.final["scores"], self.bots))
        return "\n".join(out)

    def series(self, key: str = "cash") -> list:
        """Per-frame list of a numeric player field (e.g. cash, loans) for plotting."""
        return [[p[key] for p in snap["players"]] for _, _, snap in self.frames]

    def interactive(self, color: bool = True) -> None:
        i = 0
        help_text = "[Enter]/n next  p prev  g N goto  e end  s start  q quit"
        while True:
            print("\033[2J\033[H" if color else "", end="")
            print(self.render_frame(i, color))
            print(help_text)
            try:
                cmd = input("> ").strip()
            except EOFError:
                return
            if cmd in ("", "n"):
                i = min(i + 1, len(self.frames) - 1)
            elif cmd == "p":
                i = max(i - 1, 0)
            elif cmd == "e":
                i = len(self.frames) - 1
            elif cmd == "s":
                i = 0
            elif cmd.startswith("g"):
                try:
                    i = max(0, min(int(cmd.split()[1]), len(self.frames) - 1))
                except (IndexError, ValueError):
                    pass
            elif cmd == "q":
                return

    def plot(self, path: str) -> None:
        """Cash and island containers per player over the game (needs matplotlib)."""
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        cash = self.series("cash")
        island = [[sum(p["island"]) for p in snap["players"]] for _, _, snap in self.frames]
        fig, (a1, a2) = plt.subplots(2, 1, figsize=(9, 6), sharex=True)
        for p in range(len(cash[0])):
            label = f"P{p}" + (f" {self.bots[p]}" if self.bots else "")
            a1.plot([c[p] for c in cash], label=label)
            a2.plot([c[p] for c in island], label=label)
        a1.set_ylabel("cash ($)")
        a2.set_ylabel("island containers")
        a2.set_xlabel("turn")
        a1.legend(loc="upper left", fontsize=8)
        fig.tight_layout()
        fig.savefig(path, dpi=120)

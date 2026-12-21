"""SplitMix64 PRNG, bit-identical to rust/src/rng.rs."""

MASK = (1 << 64) - 1
GOLDEN = 0x9E3779B97F4A7C15


class SplitMix64:
    def __init__(self, seed: int):
        self.state = seed & MASK

    def next_u64(self) -> int:
        self.state = (self.state + GOLDEN) & MASK
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
        return z ^ (z >> 31)

    def below(self, n: int) -> int:
        """Integer in 0..n (simple modulo, same as Rust)."""
        if n <= 0:
            raise ValueError("below(0)")
        return self.next_u64() % n

    def shuffle(self, v: list) -> None:
        for i in range(len(v) - 1, 0, -1):
            j = self.below(i + 1)
            v[i], v[j] = v[j], v[i]


def bot_seed(game_seed: int, seat: int) -> int:
    """Seed for the bot in `seat` of a game seeded with `game_seed`."""
    return (game_seed + (seat + 1) * 0xD1B54A32D192ED03) & MASK

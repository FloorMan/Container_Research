"""Cash as cards (mirror of rust/src/money.rs; identical algorithm).

A hand is a list of card counts per denomination (DENOMS order). Players may make change with
the supply at any time, so any payment up to the hand's value is possible.
"""

# GUESS: $1, $2, $5 are the rulebook's starting cards; $10 and $20 are assumed for larger amounts.
DENOMS = [1, 2, 5, 10, 20]
STARTING_HAND = [5, 5, 1, 0, 0]  # five $1, five $2, one $5 = $20
BLUFF_CARDS = 2  # $0 bluff cards per player (10th Anniversary rules; none in Classic)


def value(h) -> int:
    return sum(k * d for k, d in zip(h, DENOMS))


def count(h) -> int:
    return sum(h)


def add(a, b) -> list:
    return [x + y for x, y in zip(a, b)]


def sub(a, b) -> list:
    return [x - y for x, y in zip(a, b)]


def contains(a, b) -> bool:
    return all(x >= y for x, y in zip(a, b))


def fewest(amount: int) -> list:
    """Fewest cards worth ``amount`` from an unlimited supply."""
    h = [0] * 5
    r = max(amount, 0)
    for i in range(4, -1, -1):
        h[i] = r // DENOMS[i]
        r -= h[i] * DENOMS[i]
    return h


def exact(h, amount: int):
    """Fewest cards from ``h`` summing exactly to ``amount`` (or None). Same tie order as Rust."""
    if amount < 0:
        return None
    best = None
    for k20 in range(min(h[4], amount // 20), -1, -1):
        r20 = amount - 20 * k20
        for k10 in range(min(h[3], r20 // 10), -1, -1):
            r10 = r20 - 10 * k10
            for k5 in range(min(h[2], r10 // 5), -1, -1):
                r5 = r10 - 5 * k5
                k2 = min(h[1], r5 // 2)
                k1 = r5 - 2 * k2
                if k1 > h[0]:
                    continue
                n = k20 + k10 + k5 + k2 + k1
                if best is None or n < best[0]:
                    best = (n, [k1, k2, k5, k10, k20])
    return None if best is None else best[1]


def break_one(h: list) -> bool:
    """Break the smallest card above $1: $2->1+1, $5->2+2+1, $10->5+5, $20->10+10."""
    for i in range(1, 5):
        if h[i] > 0:
            h[i] -= 1
            if i == 1:
                h[0] += 2
            elif i == 2:
                h[1] += 2
                h[0] += 1
            elif i == 3:
                h[2] += 2
            else:
                h[3] += 2
            return True
    return False


def make_change(h: list, amount: int) -> list:
    """Make change in ``h`` (in place) until ``amount`` can be paid exactly; return those cards."""
    while True:
        x = exact(h, amount)
        if x is not None:
            return x
        if not break_one(h):
            return h[:]

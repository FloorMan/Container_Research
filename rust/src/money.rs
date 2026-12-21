//! Cash as cards. A hand is a count per denomination (DENOMS order). Players may make change
//! with the supply at any time, so any payment up to the hand's value is possible; the helpers
//! below pick cards deterministically (the Python port uses the identical algorithm).

/// Denominations in the supply. GUESS: $1, $2, $5 are the starting cards from the rulebook;
/// $10 and $20 are assumed for larger amounts.
pub const DENOMS: [i32; 5] = [1, 2, 5, 10, 20];
pub type Hand = [u16; 5];
/// Starting money: five $1, five $2, one $5 = $20.
pub const STARTING_HAND: Hand = [5, 5, 1, 0, 0];
/// $0 bluff cards per player (10th Anniversary rules; none in the Classic variant).
pub const BLUFF_CARDS: u8 = 2;

pub fn value(h: &Hand) -> i32 {
    (0..5).map(|i| h[i] as i32 * DENOMS[i]).sum()
}

pub fn count(h: &Hand) -> u32 {
    h.iter().map(|&x| x as u32).sum()
}

pub fn add(a: &Hand, b: &Hand) -> Hand {
    let mut r = *a;
    for i in 0..5 {
        r[i] += b[i];
    }
    r
}

pub fn sub(a: &Hand, b: &Hand) -> Hand {
    let mut r = *a;
    for i in 0..5 {
        r[i] -= b[i];
    }
    r
}

pub fn contains(a: &Hand, b: &Hand) -> bool {
    (0..5).all(|i| a[i] >= b[i])
}

/// Fewest cards worth `amount` from an unlimited supply (largest denominations first).
pub fn fewest(amount: i32) -> Hand {
    let mut h = [0u16; 5];
    let mut r = amount.max(0);
    for i in (0..5).rev() {
        h[i] = (r / DENOMS[i]) as u16;
        r -= h[i] as i32 * DENOMS[i];
    }
    h
}

/// Fewest cards from `h` summing exactly to `amount`, if possible. Ties prefer more $20s, then
/// more $10s, then more $5s (search order: counts of 20, 10, 5 descending; 2s maximised).
pub fn exact(h: &Hand, amount: i32) -> Option<Hand> {
    if amount < 0 {
        return None;
    }
    let mut best: Option<(u32, Hand)> = None;
    let m20 = (h[4] as i32).min(amount / 20);
    for k20 in (0..=m20).rev() {
        let r20 = amount - 20 * k20;
        let m10 = (h[3] as i32).min(r20 / 10);
        for k10 in (0..=m10).rev() {
            let r10 = r20 - 10 * k10;
            let m5 = (h[2] as i32).min(r10 / 5);
            for k5 in (0..=m5).rev() {
                let r5 = r10 - 5 * k5;
                let k2 = (h[1] as i32).min(r5 / 2);
                let k1 = r5 - 2 * k2;
                if k1 > h[0] as i32 {
                    continue;
                }
                let n = (k20 + k10 + k5 + k2 + k1) as u32;
                if best.map_or(true, |(b, _)| n < b) {
                    best = Some((n, [k1 as u16, k2 as u16, k5 as u16, k10 as u16, k20 as u16]));
                }
            }
        }
    }
    best.map(|(_, x)| x)
}

/// Break the smallest card above $1 into change: $2 -> 1+1, $5 -> 2+2+1, $10 -> 5+5, $20 -> 10+10.
pub fn break_one(h: &mut Hand) -> bool {
    for i in 1..5 {
        if h[i] > 0 {
            h[i] -= 1;
            match i {
                1 => h[0] += 2,
                2 => {
                    h[1] += 2;
                    h[0] += 1
                }
                3 => h[2] += 2,
                _ => h[3] += 2,
            }
            return true;
        }
    }
    false
}

/// Make change in `h` (with the supply) until `amount` can be paid exactly; return those cards
/// (still in `h`). Requires value(h) >= amount >= 0.
pub fn make_change(h: &mut Hand, amount: i32) -> Hand {
    loop {
        if let Some(x) = exact(h, amount) {
            return x;
        }
        if !break_one(h) {
            return *h;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn makeups() {
        assert_eq!(value(&STARTING_HAND), 20);
        assert_eq!(fewest(38), [1, 1, 1, 1, 1]);
        assert_eq!(exact(&STARTING_HAND, 9), Some([0, 2, 1, 0, 0]));
        assert_eq!(exact(&STARTING_HAND, 6), Some([1, 0, 1, 0, 0]));
        let mut h = [0, 0, 0, 0, 1];
        assert_eq!(make_change(&mut h, 3), [1, 1, 0, 0, 0]);
        assert_eq!(value(&h), 20);
        // 2+2+2 when there is no $1
        assert_eq!(exact(&[0, 3, 1, 0, 0], 6), Some([0, 3, 0, 0, 0]));
    }
}

//! Starter strategy bots for the strategy comparison runs.
//!
//! | name      | idea |
//! |-----------|------|
//! | producer  | builds factories early, produces every turn, prices $2-$3, rarely sails |
//! | trader    | warehouse trader: buys factory goods at $1-$2, relists at $3-$5 |
//! | shipper   | small production base, mostly sails: buys 3-5 cheap containers and delivers |
//! | collector | auction-aggressive: bids ~90% of its card value, takes cheap Bank lots |
//! | balanced  | greedy one-step lookahead over every legal action |
//! | sociable  | keeps goods and money moving for the whole table (see `fun_experiments`) |
//!
//! Shared rules (see `common`): delivery bid = card value of the load x aggression - $1;
//! as deliverer accept unless the load is worth more than 3x the top bid to me; loans only to
//! fund a clearly profitable spend, repaid above $20. All bots are deterministic.

pub mod balanced;
pub mod collector;
pub mod common;
pub mod producer;
pub mod shipper;
pub mod social;
pub mod trader;

#[cfg(test)]
mod tests;

use crate::bot::Bot;

pub const STRATEGY_NAMES: [&str; 5] = ["producer", "trader", "shipper", "collector", "balanced"];

pub fn make_strategy(name: &str) -> Option<Box<dyn Bot>> {
    match name {
        "producer" => Some(Box::new(producer::Producer)),
        "trader" => Some(Box::new(trader::Trader)),
        "shipper" => Some(Box::new(shipper::Shipper)),
        "collector" => Some(Box::new(collector::Collector)),
        "balanced" => Some(Box::new(balanced::Balanced)),
        "sociable" => Some(Box::new(social::Social(social::Style::SOCIABLE))),
        _ => None,
    }
}

# Container — rules as implemented

Both engines (`rust/` and `python/`) implement exactly these rules and are kept rule-equivalent
(seeded games produce identical JSON logs, see `python/tests/test_crosscheck.py`).

Two rulesets are supported:

* **`anniversary`** (default) — the 10th Anniversary Edition rules **with the Off-Shore Bank**.
* **`classic`** — the 10th Anniversary rulebook's **Classic Game Variant** (no Bank).

Anything not stated in the rulebook summary we worked from is marked **GUESS**. Simplifications
made for simulation are marked **SIM**.

## Components and setup

* 5 container colours: **blue, white, yellow, red, green** (index 0-4 in that order).
* Containers per colour (option `length`, default `standard`):

  | length   | 3p | 4p | 5p |
  |----------|----|----|----|
  | short    | 9  | 11 | 13 |
  | standard | 11 | 14 | 17 |
  | extended | 12 | 16 | 20 |

* Factories per colour in the supply: 2 / 3 / 4 (3 / 4 / 5 players).
* Warehouses in the supply: 12 / 16 / 20. **GUESS:** each player's starting warehouse is taken
  from this supply.
* Each player starts with $20 as money cards (five $1, five $2, one $5), 1 warehouse, 1 factory,
  1 container of the factory's colour in the $2 factory lot, and the ship in the ocean. Starting
  factory colours are dealt randomly and are all different.
* **Anniversary only:** each player also takes 2 **bluff cards** ($0). Classic has none.
* Each player gets one secret final scoring card (dealt from 5 cards).
* **Anniversary only — Bank setup:** take 1 container of each colour from the supply; 2 random ones
  go to container lot I, 1 to container lot II, the other 2 back to the supply. Cash lots I/II/III
  start with $1/$2/$3. Auction tokens: 1 (3-4 players) or 2 (5 players).
* First player is random.
* Random setup draws (in this order, from the SplitMix64 game RNG): shuffle of colours for
  starting factories, shuffle of scoring cards, (Anniversary) shuffle of colours for the bank lots,
  first player.

## Districts, storage and prices

* Factory district: prices $1-$4, storage 2 per factory.
* Harbor district: prices $2-$6, storage 1 per warehouse.
* Any number of containers per price lot; only total storage is limited.
* Max 4 factories (all different colours), max 5 warehouses.
* Build costs (printed on the player-board building tracks, rulebook p.4 and p.8): factories FREE,
  $6, $9, $12 and warehouses FREE, $4, $5, $6, $7 — the cost of the next one depends on how many
  you own. Paid to the supply.
* A factory can only be built if the supply still has one of that colour; a warehouse only if the
  warehouse supply is not empty.

## Turn

1. **Interest:** pay $1 per loan to the Bank. If you cannot pay, you must immediately take another
   loan; if you already have 2 loans you **default** on that loan (see Loans).
2. **Bank auctions (Anniversary):** if you still hold the highest bid of an active Bank auction,
   you win it (see Bank auctions). Then you may not Call Bank this turn.
3. **Two actions.** The same action may be taken twice, except Produce and Call Bank (at most once
   per turn). Passing is allowed.

Free actions (taking / repaying loans) are offered to the bot before each action and once more
after the last action (**SIM**: these are the decision points).

### Actions

* **Build** a factory or a warehouse.
* **Produce** (once per turn): pay $1 to the player on your **right** (the previous seat in turn
  order; you cannot produce without $1). Take 1 container per factory from the supply, up to the
  free factory storage (containers reserved as Bank bids count against storage), skipping colours
  the supply has run out of. You must produce as many as possible; if storage limits you, you
  choose which colours (the engine enumerates each maximal choice). Then set the prices of all
  containers in your factory district (new and old). **GUESS:** Produce is only legal if at least 1
  container would be produced.
* **Factory Purchase:** buy any number (≥ 1) of containers from **one** opponent's factory
  district, paying that opponent each container's price, up to your free harbor storage. Then set
  the prices of your whole harbor district.
* **Harbor Purchase:** if your ship is docked at an opponent's harbor, buy any number (≥ 1) of that
  harbor's containers (pay the owner), max 5 on the ship. Costs an action except as the free
  anchor action on arrival.
* **Reprice:** rearrange the prices of one of your districts (factory or harbor).
* **Sail:** from a harbor / island / Bank to the ocean, or from the ocean to an opponent's harbor
  (never your own; max 4 ships per harbor), to Container Island, or (Anniversary) to the
  Off-Shore Bank. The anchor action at the destination is free:
  * opponent's harbor: free Harbor Purchase (may buy nothing);
  * Off-Shore Bank: load any number of your holding-area containers onto your ship (ship max 5);
  * Container Island: hold a **delivery auction**, then your turn ends immediately (no further
    actions, no loan repayment). **GUESS:** you may only sail to the island with at least 1
    container on board.
* **Call Bank** (Anniversary, once per turn; not in a turn you won a Bank auction, nor in a turn
  in which the game end was triggered before the action): start a Bank auction or outbid one.

### Bank auctions (Anniversary)

* Three container lots and three cash lots (I, II, III).
* **Start:** needs a free auction token. With 3-4 players only 1 auction may be active; with 5
  players at most 1 active cash-lot auction and 1 active container-lot auction. **GUESS:** an
  empty lot cannot be auctioned.
* **Container lot:** bid cash (opening bid ≥ $1, outbid ≥ current + $1). The cash is locked on the
  bid tile (it cannot be spent, not even on interest).
* **Cash lot:** bid a number of containers from your factory and/or harbor districts (opening ≥ 1,
  outbid ≥ current + 1). They leave their district but still count against its storage limit.
  The bot picks which ones (`choose_bid_containers`; default: factory first, cheapest first).
* You cannot outbid yourself. When outbid, cash returns to hand; containers return to their
  districts **at their previous prices** (**GUESS/SIM**: the rulebook allows repricing them).
* If at the start of your turn (after interest) you still hold the highest bid, you win: pay the
  bid to the Bank and take the lot (cash into hand; containers into your **holding area** on the
  Bank board).
* At game end every active Bank auction is won by its holder.

### Paying the Bank

Cash or containers go 1 at a time into lots I, II, III, I, ... (cash into cash lots, containers into
container lots), skipping any lot that currently has an auction on it. **GUESS:** every payment
starts at lot I; containers are placed in the payer's order (the engine sorts bid containers
factory-first then by colour/price; seized containers are paid one at a time). Classic: everything
paid "to the Bank" goes to the supply instead (and seized containers leave the game).

Payments to the Bank: interest, delivery buy-outs (Anniversary), Bank auction winnings,
seized containers. Payments to the supply: building costs, loan repayments. Loans and the
delivery subsidy come from the supply.

### Money cards

* Cash is held as cards. Denominations: $1, $2, $5 (the starting cards), $10 and $20 (all five are
  shown in the component photo of the 141 cash cards). Players can make change with the supply at any time, so any payment up to
  the cash in hand is possible.
* **SIM card handling** (identical in Rust and Python, `money.rs` / `money.py`): a payment uses
  the fewest cards from hand that add up exactly; if no exact set exists, the smallest card above
  $1 is changed ($2 → 1+1, $5 → 2+2+1, $10 → 5+5, $20 → 10+10) until one does. Money from the
  supply or the Bank (loans, subsidy, cash lots) arrives as the fewest cards. Money paid by another
  player (purchases, the produce wage, a delivery bid) arrives as the exact cards paid. A Bank
  container-lot bid that is outbid is returned as the same cards.
* Public information: how many cards each player holds (money + bluff cards), never the amount.

### Delivery auction

* Every opponent (in turn order after the deliverer) may first take loans (even off-turn), then
  makes one secret bid of any cash in hand. **Classic:** the bid must be at least $1 unless the
  bidder has no cash. Bids are clamped to what the bidder can pay.
* **Bluff cards (Anniversary):** a bid is a facedown stack of money cards, and the bidder may add
  one or both $0 bluff cards to disguise how many cards they are bidding. A bid may be bluff cards
  only (a $0 bid). Everyone sees each bid's card count before the reveal. After the reveal bluff
  cards return to hand and can be reused, including in the runoff. They are worth nothing and
  never count for scoring. The winner's money cards (bid plus runoff) go to the deliverer.
* Highest bid wins. Ties: every tied player secretly adds extra money once; if still tied, the
  deliverer chooses among them.
* The deliverer may take loans (not repay), then either
  * **accepts**: the winner pays the bid to the deliverer, who also gets an equal subsidy from
    the supply; the containers go to the winner's scoring area on Container Island, or
  * **buys out**: pays an amount equal to the winning bid to the Bank (Classic: to the supply) and
    keeps the containers in their own scoring area. Only possible with enough cash; otherwise the
    bid is accepted (**GUESS**).
* The ship stays at the island; leaving is a Sail to the ocean.

### Loans

* $10 from the supply, max 2 per player, free action at any time (including others' turns, at
  the engine's decision points).
* Repay $10 to the supply on your own turn after paying interest (never after a delivery).
* **Default** (cannot pay interest and already 2 loans): for each such loan the Bank seizes 1
  container from the first of these locations where you have one: scoring area (island), ship,
  Bank holding area, harbor district, factory district. Your right-hand neighbour picks which
  container in that location. Anniversary: it goes into the Bank container lots (Paying the Bank).
  Classic: it is removed from the game. Loans stay. If nothing can be seized, the interest is
  forgiven for this turn. **GUESS:** containers reserved as Bank bids cannot be seized.

## Game end

When the supply has run out of **any two colours**, the active player finishes their turn and the
game ends. Then active Bank auctions resolve and the game is scored.

**SIM:** a stall guard (`max_rounds`, default 150) stops games that never end; they are scored
normally and flagged `stalled`.

## Final scoring

1. Discard all containers of the most common colour in your island scoring area. On a tie you
   choose — but if your two-value colour is among the tied colours it must be discarded.
2. Score the remaining island containers with your scoring card. The two-value colour is worth $10
   each if you collected at least 1 container of every colour (counting the discarded colour),
   otherwise $5.
3. Leftovers: $3 per container on your ship and in your Bank holding area, $2 per harbor-district
   container, $0 for the factory district.
4. −$11 per outstanding loan.
5. Most money wins. Tie-break: most containers left in your factory district; otherwise shared.

### Scoring cards (data: `SCORING_CARDS`)

Columns are blue, white, yellow, red, green; `10/5` is the two-value colour. Every card has the
values $10, 10/5, $6, $4, $2. Cards 0-2 are the three cards printed in the rulebook's final scoring
example (p.19). Cards 3-4 are **deduced**: they are the only two cards that complete the deck as a
Latin square (every colour takes every value on exactly one card), which the three real cards
are consistent with.

| card | blue | white | yellow | red  | green | source |
|------|------|-------|--------|------|-------|--------|
| 0    | 6    | 2     | 4      | 10/5 | 10    | rulebook (purple player) |
| 1    | 4    | 10    | 2      | 6    | 10/5  | rulebook (orange player) |
| 2    | 10   | 6     | 10/5   | 2    | 4     | rulebook (blue player) |
| 3    | 10/5 | 4     | 6      | 10   | 2     | deduced |
| 4    | 2    | 10/5  | 10     | 4    | 6     | deduced |

## Information

Cash is hidden: the public information is each player's card count (`view.hand_cards(p)`) and,
during a delivery auction, each facedown bid's card count (`view.bid_cards`); a player knows
their own exact cash and cards. **SIM:** bots are handed the whole state, so the engine cannot
stop a bot from reading other players' `cash` / `hand`; well-behaved bots use only the public
counts above. Other players' scoring cards are hidden (`PlayerView::my_card` / `view.card`).
Delivery-auction bids are collected without revealing earlier bids.

## Not implemented

* The old (2007) "Domestic Sale" beginner rule from the earlier brief — not part of the
  10th Anniversary rules.

## List of GUESS rules

1. Starting warehouses come out of the warehouse supply.
2. Produce requires producing at least 1 container.
3. Sailing to Container Island requires at least 1 container on the ship.
4. An empty Bank lot cannot be auctioned.
5. Outbid container bids return to their districts at their previous prices.
6. Bank payments start at lot I for every payment; container placement order is fixed
   (factory-first, by colour/price) rather than chosen.
7. A deliverer who cannot afford the buy-out must accept.
8. Containers reserved as Bank bids cannot be seized.
9. The deterministic way money cards are picked for payments and change (see Money cards).

Settled from the rulebook (v8) since earlier versions of this file: the building-track costs
(confirmed), the $10 and $20 money cards (confirmed) and the scoring cards (three printed, two
deduced as above).

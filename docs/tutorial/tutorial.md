# Container tutorial script

Version 1, Dec 21, 2026. Source doc: https://claude.ai/artifact/P6jRTiyha7YJLMtYpqvVbC

## How this script works

The tutorial is one scripted 3-player game: you (Blue) against two bots, Red and Yellow, on a fixed seed. The game pauses at set moments and shows a popup box. Each popup is a numbered step with five fields, so the simulator can load the steps as data and the same script can run as a playable tutorial or a watchable replay.

| Field | What it means | Example |
| --- | --- | --- |
| Step | Chapter and number, such as 2.3 | 2.3 |
| Trigger | The game event that opens the popup | Your first Produce action resolves |
| Highlight | What the board dims around or points an arrow at | Your factory storage lots |
| Popup | The text in the box, 1 to 3 short sentences | “Each container sits in a price lot...” |
| Player does | What closes the box: Continue, or a required move | Drag 1 container to the $2 lot |

Rules for every popup:

- One idea per box. If a box needs a second idea, it becomes a second step.
- The game does not continue past a “Player does” move until that exact move is made. In watch mode, a bot makes it after 2 seconds.
- Tip boxes (marked Tip) can be turned off in settings. Rule boxes cannot.
- Rules follow the 10th Anniversary rulebook with the Off-Shore Bank. Anything taken from outside the rulebook text, such as building costs, is marked as a guess.

## Chapter 1: The goal and the board

The player learns that the winner is whoever has the most money, and that containers travel factory to harbor to ship to island, changing hands each time.

| Step | Trigger | Highlight | Popup | Player does |
| --- | --- | --- | --- | --- |
| 1.1 | Game loads | Whole table | Welcome to Container. You run a shipping company. Whoever has the most money at the end wins. | Continue |
| 1.2 | After 1.1 | Your board, bottom half | This is your factory district. Factories make containers, and you set their prices here. | Continue |
| 1.3 | After 1.2 | Your board, top half | This is your harbor district. Containers you buy from other players’ factories wait here for a ship. | Continue |
| 1.4 | After 1.3 | Your ship, then Container Island | This is your ship. It carries up to 5 containers to Container Island, where they’re sold at auction. | Continue |
| 1.5 | After 1.4 | Arrow path: Red factory, your harbor, Yellow ship, island | The catch: you can never buy or ship your own containers. Every container changes hands on the way to the island, and each sale is someone’s profit. | Continue |
| 1.6 | After 1.5 | Off-Shore Bank board | This is the Off-Shore Bank. It lends money and runs side auctions. We’ll come back to it in Chapter 6. | Continue |
| 1.7 | After 1.6 | Action bar | Each turn you take 2 actions: Build, Produce, Factory Purchase, Harbor Purchase, Sail, Reprice, or Call Bank. You can repeat an action, except Produce and Call Bank. | Continue |

The once-per-turn limit on Produce and Call Bank is from the action icons on rulebook page 7.

## Chapter 2: Producing and pricing

The player produces once, prices the new containers, and sees a bot buy one. The lesson is that a price is a bet on what opponents will pay.

| Step | Trigger | Highlight | Popup | Player does |
| --- | --- | --- | --- | --- |
| 2.1 | Your first turn starts | Produce button | Let’s make some containers. Take the Produce action. | Click Produce |
| 2.2 | Produce starts | $1 moving to Yellow (player on your right) | Producing costs $1 in union wages, paid to the player on your right. It’s $1 no matter how many containers you make. | Continue |
| 2.3 | Containers appear | Your factory and the new container | Each factory makes 1 container of its color. You have 1 factory, so you get 1 container. | Continue |
| 2.4 | After 2.3 | Factory price lots $1 to $4 | Now set a price by placing it in a lot. Opponents pay you that price to buy it. Try $2. | Drag the container to the $2 lot |
| 2.5 | After 2.4 | Storage limit track | Your factory can hold 2 containers per factory. When it’s full, you can’t produce more until someone buys. | Continue |
| 2.6 | Red buys your container on its turn | $2 moving from Red to you | Red bought your container for $2. You spent $1 on wages, so that’s $1 profit. | Continue |
| 2.7 | Tip, after 2.6 | Factory price lots | Tip: Cheap containers sell fast but earn little. Expensive ones may sit unsold, and an unsold factory can’t produce. | Continue |
| 2.8 | Your second turn | Build button, factory track | More factories mean more containers per Produce, in more colors. Each new factory costs more than the last and must be a new color. | Build a factory (or Continue) |

The tutorial seed has Red buy at $2 on its first turn, so 2.6 always fires. Factory building costs are not in the rulebook text; the simulator thread is using guessed costs of $6, $9 and $12 until they’re checked against the player board.

## Chapter 3: Buying into your harbor

The player buys from an opponent’s factory, relists at a markup in the harbor, and learns that the harbor is the middleman’s margin.

| Step | Trigger | Highlight | Popup | Player does |
| --- | --- | --- | --- | --- |
| 3.1 | Your turn after Chapter 2 | Red’s factory lots | Red has cheap containers in its factory. Buy some with a Factory Purchase. | Click Factory Purchase, pick Red |
| 3.2 | Purchase screen opens | Red’s $1 and $2 lots | You can buy any number from one opponent per action, up to your harbor’s free space. They arrive by truck right away. | Buy 1 container from the $2 lot |
| 3.3 | Containers reach your harbor | Harbor price lots | It now sits in your harbor. Set a higher price than you paid. That markup is your profit when a ship buys them. | Place it in the $4 lot |
| 3.4 | After 3.3 | Warehouse track and storage limit | Each warehouse you build raises your harbor’s storage limit by 1. You can have up to 5. | Continue |
| 3.5 | Yellow docks at your harbor | Yellow ship at your dock | Yellow sailed to your harbor and is buying. Ships buy from harbors, never from factories. | Continue |
| 3.6 | Yellow pays | Cash moving to you | You paid $2 for that container and sold it for $4. That’s the middleman’s margin. | Continue |
| 3.7 | Tip, after 3.6 | Your harbor lots | Tip: A full harbor at high prices earns nothing. If ships keep sailing past you, use Reprice to drop a price. | Continue |
| 3.8 | Tip, when your harbor is full and no ship has bought for 2 rounds | Reprice button | Tip: Reprice rearranges one district’s prices. It’s usually better done for free during a Produce or Purchase action. | Continue |

## Chapter 4: Ships and delivery auctions

The player sails to an opponent’s harbor, loads containers, delivers them, and runs a delivery auction. This is the biggest payday in the game, so it gets the most popups.

| Step | Trigger | Highlight | Popup | Player does |
| --- | --- | --- | --- | --- |
| 4.1 | Your turn after Chapter 3 | Your ship, the ocean | Time to ship. Moving between boards takes 2 Sail actions: one out to the ocean, one to where you’re going. | Click Sail, pick Ocean |
| 4.2 | Ship reaches the ocean | Red’s harbor | Now sail to Red’s harbor. When you arrive, you can buy containers there as a free action. | Sail to Red’s harbor |
| 4.3 | Ship docks at Red | Red’s harbor lots, ship slots | Buy containers and load them on your ship. It holds 5 at most, and you can never unload them except at the island. | Buy 3 containers |
| 4.4 | Your next turn | Ship, Container Island | Sail out, then to Container Island. Arriving there starts a delivery auction and ends your turn. | Sail to Ocean, then Island |
| 4.5 | Auction starts | Red and Yellow bid boxes | Your opponents each secretly bid cash for your whole shipload. You don’t bid. | Continue |
| 4.6 | Bids revealed | Highest bid | Red bid $9 and Yellow bid $6. Red’s bid is the highest. | Continue |
| 4.7 | After 4.6 | Accept and Buy out buttons | If you accept, Red pays you $9 and the government pays you another $9. That’s $18 for one delivery. | Continue |
| 4.8 | After 4.7 | Buy out button | Or buy them yourself by paying $9 to the Off-Shore Bank. Then the containers score for you instead. | Click Accept |
| 4.9 | Containers move to Red’s scoring area | Red’s island area | The containers now belong to Red and will count toward Red’s final score. | Continue |
| 4.10 | First time you bid in someone else’s auction | Your bid box, bluff cards | Your turn to bid. Bids are secret. You can add $0 bluff cards so others can’t count your cash. | Place a bid |
| 4.11 | Two players tie for top bid | Runoff panel | It’s a tie. The tied players each secretly add more cash. If they tie again, the deliverer picks the winner. | Continue |
| 4.12 | Tip, after 4.9 | Your cash total | Tip: Because of the government subsidy, delivering is often the best money in the game. The buyer pays half of what you earn. | Continue |

The tutorial seed fixes Red’s and Yellow’s bids at $9 and $6 so the numbers in 4.6 and 4.7 always match. Step 4.11 fires only if a tie happens later in the game.

## Chapter 5: Your secret scoring card

The player learns why a load is worth different amounts to different bidders, and the two traps at final scoring: the most common color is discarded, and the two-value color needs one of every color.

| Step | Trigger | Highlight | Popup | Player does |
| --- | --- | --- | --- | --- |
| 5.1 | Before your first bid (just before 4.10) | Your scoring card | This is your secret scoring card. It says what each color on the island is worth to you at the end. Nobody else can see it. | Continue |
| 5.2 | After 5.1 | The incoming load, with your card values beside it | Add up what this load is worth to you, using your card. Bid less than that, or you’re overpaying. | Continue |
| 5.3 | After 5.2 | Your card’s second row | This is your two-value color. Each one is worth $10 if you own at least one container of every color on the island, and $5 if you don’t. | Continue |
| 5.4 | First time any color reaches 3 in your scoring area | Your scoring area, that color | Careful: at the end, your most common color is thrown away and scores $0. Don’t collect too many of one color. | Continue |
| 5.5 | After 5.4 | Tie case example | If two colors tie for most common, you choose which to throw away. But if your two-value color is one of them, you must discard it. | Continue |
| 5.6 | Tip, when a load contains your two-value color | Load, your card | Tip: Other players don’t know your card. A load with your two-value color may be worth far more to you than to them. | Continue |
| 5.7 | Tip, whenever you deliver | Opponents’ scoring areas | Tip: Watch what each opponent collects. A player who keeps bidding high for one color probably has it as their two-value color. | Continue |

The card values for the non-two-value colors are not in the rulebook text. The simulator currently guesses them, so the tutorial reads values from whatever card the engine deals rather than hard-coding them.

## Chapter 6: The Off-Shore Bank and loans

The player takes a loan, pays interest, and wins one Bank auction. The lesson is that the Bank turns spare cash into containers and spare containers into cash.

| Step | Trigger | Highlight | Popup | Player does |
| --- | --- | --- | --- | --- |
| 6.1 | First time your cash drops below $5 | Loan pile | Short on cash? Take a $10 loan from the Bank at any time, even during someone else’s turn. You can hold 2 loans at most. | Take a loan (or Continue) |
| 6.2 | Start of your next turn with a loan | $1 moving to Bank cash lots | Each loan costs $1 interest at the start of every turn. That interest goes into the Bank’s cash lots, which players can win. | Continue |
| 6.3 | After 6.2 | Repay option | Repay a loan by paying back the full $10 on your turn. Any loan left at the end costs you $11. | Continue |
| 6.4 | Tutorial seed: Bank container lot III holds 2 containers | Bank container lots | The Bank auctions containers for cash, and cash for containers. Take Call Bank to start an auction. | Click Call Bank, pick a container lot |
| 6.5 | Bid screen | Cash bid tile | Put your cash bid on the tile. That cash is locked until you’re outbid or you win. | Bid $3 |
| 6.6 | After 6.5 | Turn order | If nobody outbids you before your next turn, you win. Every new bid restarts that clock. | Continue |
| 6.7 | You win at the start of your turn | Your Bank holding area | You won. The containers wait in your holding area at the Bank. Sail there to load them for free, then deliver them like any other load. | Continue |
| 6.8 | After 6.7 | Bank lots refilling | Your $3 was paid into the Bank’s cash lots, $1 at a time starting from lot I. Those lots are now worth more for the next cash auction. | Continue |
| 6.9 | Tip, when your factory is full and nobody is buying | Bank cash lots, container bid tile | Tip: You can bid containers instead of cash on a Bank cash lot. It turns unsold stock into money. | Continue |
| 6.10 | Default case: you can’t pay interest with 2 loans | Your scoring area, Bank container lots | You defaulted. The Bank seizes a container for each unpaid loan, starting with your island scoring area. | Continue |

With 3 or 4 players only one Bank auction can run at a time. Step 6.10 is in the script for completeness, but the tutorial seed should make it unlikely.

## Chapter 7: Game end and final scoring

The player sees the end trigger coming, then watches each scoring step add up one at a time.

| Step | Trigger | Highlight | Popup | Player does |
| --- | --- | --- | --- | --- |
| 7.1 | First time any color’s supply drops to 2 or fewer | Container supply | Watch the supply. The game ends when any 2 colors run out, after that player finishes their turn. | Continue |
| 7.2 | One color is empty | Supply, the next-lowest color | One color is gone. When a second runs out, the game ends. Plan your last deliveries now. | Continue |
| 7.3 | Tip, after 7.2 | Your ship and harbor | Tip: Near the end, containers left in your factory score $0. Containers in your harbor score $2, and on your ship or in the Bank holding area $3. | Continue |
| 7.4 | Game ends | Bank board | Any Bank auction still running is won by the current top bidder. | Continue |
| 7.5 | Scoring step 1 | Your scoring area, most common color | Step 1: Your most common color on the island is thrown away. | Continue |
| 7.6 | Scoring step 2 | Your card, remaining containers | Step 2: The rest are scored with your card. Your two-value color is checked for one of every color. | Continue |
| 7.7 | Scoring step 3 | Ship, holding area, harbor, factory | Step 3: Leftover containers: $3 on your ship or at the Bank, $2 in your harbor, $0 in your factory. | Continue |
| 7.8 | Scoring step 4 | Your loan cards | Step 4: Each loan you still hold costs $11. | Continue |
| 7.9 | Scoring step 5 | Score table | Step 5: Add up your cash. Most money wins. A tie goes to whoever has the most containers left in their factory. | Show results |
| 7.10 | Results screen | Each player’s breakdown | Here’s where each player’s money came from. Compare your delivery income with your factory and harbor sales. | Replay or Exit |

## Strategy tip popups

These fire at any point in the game, after the chapters, once each per game. They’re all marked Tip, so the player can turn them off. They’re starting heuristics, not tested results; the strategy comparison runs will confirm or replace them.

| Step | Trigger | Popup |
| --- | --- | --- |
| T.1 | Your factory has been full for 2 of your turns | Nobody is buying. Drop your prices, or bid your stock on a Bank cash lot. |
| T.2 | An opponent’s harbor holds 4+ containers priced at $3 or less | Cheap load available. A full ship from one harbor saves you sailing actions. |
| T.3 | You hold $15+ and haven’t bought anything for 3 turns | Idle cash earns nothing. Buy into your harbor, build, or load your ship. |
| T.4 | You are about to bid more than the load is worth on your card | This bid is higher than the load is worth to you. You’d lose money even if you win. |
| T.5 | An opponent wins 2 auctions in a row with high bids | That player is paying top price. Deliver to them while they’re buying. |
| T.6 | You own every color but one on the island | One more color makes each two-value container worth $10 instead of $5. |
| T.7 | You build your 3rd factory before your 2nd warehouse | Lots of production needs buyers. Make sure opponents have harbor space for your goods. |
| T.8 | Accepting a bid would hand the leader a load of their likely two-value color | Consider buying out. Paying the Bank can be cheaper than feeding the leader. |
| T.9 | You have 2 loans and less than $3 | You’re close to defaulting. The Bank would take containers from your island score first. |

## Building it into the simulator

The tutorial should run on the Python version, since that’s the visual one, and read its steps from a data file so text can change without code changes.

1. Store the steps in `docs/tutorial/tutorial_steps.json`, one object per step with `id`, `chapter`, `trigger`, `highlight`, `text`, `requires` (null for Continue, or an action pattern) and `tip` (true or false).
2. Express each trigger as an engine event plus a condition, such as `{"event": "produce_resolved", "player": "you", "first": true}`. The engine already writes a JSON event log, so the tutorial listens to the same events.
3. Script the tutorial game with a fixed seed and scripted bot moves for Red and Yellow through Chapter 6 (Red buys at $2 in 2.6, bids $9 in 4.6, Yellow bids $6). After Chapter 6 the bots play normally and only Tip popups fire.
4. Give watch mode the same script, with a bot playing Blue and a 2-second pause on each popup.
5. Read rule numbers from the engine, not the text: lot prices, building costs and card values in the popups are filled in from engine data, because some of them are still guesses.

Open questions for the simulator thread:

- The exact factory and harbor lot prices and building costs need checking against the player board art. The rulebook text doesn’t list them.
- The starting harbor storage limit (with 1 free warehouse) isn’t stated in the text either.

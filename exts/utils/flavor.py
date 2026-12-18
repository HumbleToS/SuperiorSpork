from __future__ import annotations

import datetime
import random
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .cache import TTLCache
from .time import ts
from .tuning import EGG_ODDS

if TYPE_CHECKING:
    from .economy import EconomyError

LAST_LINE_TTL = 7 * 86400


@dataclass(frozen=True)
class Pool:
    fields: frozenset[str]
    lines: tuple[str, ...]


def pool(fields: str, *lines: str) -> Pool:
    return Pool(frozenset(fields.split()), lines)


POOLS: dict[str, Pool] = {
    "mine": pool(
        "amount spork",
        "Your {spork} smacked the computer and {amount} fell out.",
        "{amount} shaken out of the computer. The {spork} did all the work.",
        "The {spork} hit the keyboard. {amount} came out.",
        "A spoon would've just bounced off. Your {spork} knocked loose {amount}.",
        "{amount}. Clean hit.",
        "You mined {amount}. A fork would still be looking for the power button.",
        "The computer coughed up {amount}. It never had a chance.",
        "Much hash. Very {amount}. Wow.",
        "{amount} in the bank. Have you tried hitting it harder?",
        "Stab, smack, profit. {amount}.",
    ),
    "mine_hands": pool(
        "amount",
        "No spork, so you punched the computer. {amount}.",
        "Bare hands got you {amount}. Equip a spork next time.",
        "{amount}. That's what hands are worth around here.",
        "You slapped the monitor until {amount} fell out. Brave.",
        "The computer barely noticed. {amount}.",
        "{amount}. Even a spoon would've done better.",
        "Hands are just sporks with no ambition. {amount}.",
        "{amount}. Your knuckles will never be the same.",
    ),
    "mine_jackpot": pool(
        "amount",
        "Jackpot. The computer spat out {amount} all at once.",
        "The screen went gold and {amount} poured out. Jackpot.",
        "{amount}. That's a jackpot. Hit it again.",
        "You hit the exact right key. {amount}.",
        "Jackpot. Much Ð. Very {amount}. Wow.",
        "The fans screamed and dumped {amount} on the desk. Jackpot.",
        "{amount} in one swing. The computer wants a lawyer.",
        "Jackpot. {amount}. Somewhere a fork is jealous.",
    ),
    "mine_snapped": pool(
        "amount spork",
        "Your {spork} snapped on the last swing, but it knocked out {amount} first.",
        "{amount}, then a crack. The {spork} gave it everything.",
        "The {spork} broke. It left behind {amount} and a handle.",
        "Rest easy, {spork}. You dug {amount} and never complained.",
        "Snap. The {spork} is in two pieces now. The {amount} is fine.",
        "{amount} found, one {spork} lost. That's mining.",
        "Your {spork} retired mid-swing. {amount} severance.",
        "The {spork} didn't make it. The {amount} did.",
    ),
    "daily": pool(
        "amount streak",
        "{amount} collected. Day {streak} in a row.",
        "Here's your {amount}. That's {streak} days straight.",
        "Day {streak}. {amount}. The Spork Treasury likes your commitment.",
        "{amount}, fresh from the mint. Day {streak}.",
        "Day {streak} and still showing up. {amount}.",
        "{amount} for showing up. Forks never show up.",
        "Such loyalty. {amount}. Day {streak}.",
        "{amount} deposited. Your streak's at {streak}. Keep it going.",
    ),
    "daily_reset": pool(
        "amount",
        "You missed a day, so your streak's gone. Here's {amount} to start over.",
        "Streak reset. Somewhere a spoon is smiling. {amount}.",
        "Your streak didn't make it. Back to day one with {amount}.",
        "You were gone, so your streak left too. {amount}.",
        "A moment of silence for your streak. Okay, {amount}.",
        "Your streak snapped like a plastic spork in frozen yogurt. {amount}.",
        "Day one again. {amount}.",
        "Your streak waited a whole day, then gave up. {amount}.",
    ),
    "forge_win": pool(
        "tier",
        "Three sporks went in and a {tier} came out.",
        "The forge took your offering. Say hi to your new {tier}.",
        "Melted, hammered, done. One {tier}.",
        "Upgrade complete. The {tier} already looks down on spoons.",
        "The forge hums. A {tier} is cooling on the anvil.",
        "You forged a {tier}. The three that went in would be proud.",
        "One {tier}, forged, not bought. That's old money.",
        "Much heat. Very {tier}. Wow.",
    ),
    "forge_fail": pool(
        "tier item",
        "You tried to make a {tier}. You made a {item}.",
        "The forge sputtered and spat out a {item}. It's going in the drawer.",
        "A {item}. That's it. That's what you got.",
        "Three good sporks became one {item}. Rough.",
        "The metal had other plans. Meet your {item}.",
        "A {item}. Worthless, but you can keep it as a reminder.",
        "The forge coughed up a {item}. No refunds.",
        "You wanted a {tier} and got a {item}. The market calls that a correction.",
    ),
    "forge_spoon": pool(
        "",
        "A spoon. Just a spoon. The forge is sorry.",
        "You made a spoon. We're not going to talk about it.",
        "Spoon. No tines, no edge, no future.",
        "There's a spoon in your drawer now. The sporks are uncomfortable.",
        "The forge made a spoon and went quiet out of shame.",
        "It's a spoon. It can't even stab a pea.",
        "A spoon is technically half a spork. The worse half.",
        "You got a spoon. Gross. Keep it away from the good drawer.",
    ),
    "superior": pool(
        "name",
        "A Superior Spork has been forged. {name} is better than you now. Bow.",
        "The forge went quiet, then gold. {name} has a Superior Spork.",
        "{name} forged a Superior Spork. Spoons and forks everywhere are crying.",
        "A Superior Spork walks among us. It belongs to {name}. Act natural.",
        "Much superior. Very {name}. Wow.",
        "{name} beat 4% odds and forged a Superior Spork.",
        "{name} has a Superior Spork. Knife edge, spoon bowl, fork tines. Perfect.",
        "Stop everything. {name} just forged a Superior Spork.",
    ),
    "umbleh": pool(
        "name",
        "{name} found umbleh's Spork. Nobody's safe now.",
        "umbleh's Spork has a new owner. It's {name}. Run.",
        "The forge glowed red and handed {name} umbleh's Spork.",
        "{name} is holding umbleh's Spork. Hide your Ð.",
        "{name} has umbleh's Spork. The other sporks are bowing.",
        "Much power. Very {name}. Wow.",
        "Every computer in the server just flinched. {name} has umbleh's Spork.",
        "umbleh's Spork chose {name}. It doesn't choose often.",
    ),
    "forge_secret": pool(
        "",
        "The spoon, the foon and the knork went in together. Something red came out.",
        "The forge didn't hum. It screamed. umbleh's Spork is yours.",
        "You found it. umbleh's Spork. Don't tell anyone how.",
        "Four utensils, one forge, way too much Ð. Worth it.",
        "umbleh's Spork is in your hand. Every computer just got nervous.",
        "That's umbleh's Spork. It never breaks and nobody can yoink you now.",
        "Superpowers on. Your yoinks don't miss anymore.",
        "The forge handed you umbleh's Spork and shut down for the day.",
    ),
    "yoink_win": pool(
        "amount",
        "Yoinked {amount}. They didn't feel a thing.",
        "{amount} vanished from their wallet. Nobody saw a thing.",
        "Clean yoink. {amount}, off the books.",
        "You yoinked {amount}. The Drawer will hear about this. Not today, though.",
        "In and out. {amount}. Hostile takeover.",
        "{amount} is yours now. Possession is nine tenths of utensil law.",
        "Very sneaky. Much {amount}. Wow.",
        "Their wallet's {amount} lighter. Yours isn't.",
    ),
    "yoink_caught": pool(
        "minutes fine",
        "Caught. You paid them {fine} and got {minutes} minutes in the Drawer.",
        "The Drawer slams shut. {minutes} minutes in there with the twist ties, and {fine} goes to them.",
        "Nice try. {fine} to them and {minutes} minutes in the Drawer next to a whisk.",
        "Busted. They take {fine} off you and you get {minutes} minutes in the Drawer.",
        "Caught red-handled. {fine} to them, plus {minutes} minutes in the Drawer.",
        "The yoink failed and so did the getaway. {minutes} minutes in the Drawer, {fine} to them.",
        "You reached for their wallet and grabbed a fine. {fine}, and {minutes} minutes in the Drawer.",
        "Into the Drawer for {minutes} minutes. It smells like old chopsticks. They got {fine} of yours.",
    ),
    "search": pool(
        "place amount",
        "You checked {place} and found {amount}.",
        "{amount} was hiding in {place}. Finders keepers.",
        "You dug through {place}. {amount}, and it's only a little sticky.",
        "There was {amount} in {place}. Nobody's going to miss it.",
        "You turned {place} upside down and {amount} fell out.",
        "{amount} from {place}. A spoon would've given up.",
        "Somebody left {amount} in {place}. Their loss.",
        "Much search. Very {amount}. Wow.",
    ),
    "search_find": pool(
        "place amount item",
        "You found {amount} in {place}, plus a {item}.",
        "There was a {item} in {place}. And {amount}. Good haul.",
        "{amount} and a {item}, straight out of {place}.",
        "You pulled a {item} out of {place}. It came with {amount}.",
        "A {item} was hiding in {place} with {amount}. Both are yours now.",
        "Found a {item} in {place}. And {amount}, because why not.",
        "Score. A {item} and {amount} from {place}.",
        "You checked {place}. {amount}, and a {item} staring back at you.",
    ),
    "search_bust": pool(
        "place amount",
        "You dropped {amount} in {place}. It's gone.",
        "Something in {place} bit you. The vet bill was {amount}.",
        "You got stuck in {place}. Getting you out cost {amount}.",
        "Security caught you in {place}. {amount} fine.",
        "You found nothing in {place} and lost {amount} looking. Classic.",
        "A spoon was guarding {place}. It took {amount} off you.",
        "You searched {place} and it searched you back. {amount} gone.",
        "{amount} fell out of your pocket in {place}. It's not coming back.",
    ),
    "hack_win": pool(
        "target amount",
        "You hacked {target} and walked off with {amount}.",
        "Access granted. {amount} out of {target}.",
        'You guessed the password to {target}. It was "spork123". {amount}.',
        "In and out of {target} in four seconds. {amount}.",
        "Much hack. Very {amount}. Wow.",
        "{amount} out of {target}. They should've used two-factor.",
        "You typed really fast at {target} and {amount} came out.",
        "You hit {target} with one weird trick. {amount}.",
    ),
    "hack_fail": pool(
        "target amount",
        "You got traced hacking {target}. The Spork Treasury fined you {amount}.",
        "Access denied. Whoever owns {target} reported you, and that cost {amount}.",
        "You tripped an alarm on {target}. {amount} fine.",
        "The firewall on {target} was a spoon and you still lost. {amount}.",
        "Wrong password three times. You got locked out of {target} and billed {amount}.",
        "You hacked yourself by accident. {amount} gone.",
        "Traced. The Treasury took {amount} and a screenshot.",
        "{amount} fine for poking at {target}. Maybe stick to mining.",
    ),
    "beg_win": pool(
        "giver amount",
        "You asked {giver} for Ð. They gave you {amount}.",
        "Out of pity, {giver} tossed you {amount}.",
        "You begged {giver}. It worked. {amount}.",
        "Fine, said {giver}, and handed over {amount}.",
        "You got {amount} from {giver}. Don't spend it on spoons.",
        "Much beg. Very {amount}. Wow.",
        "You looked sad enough that {giver} paid {amount} to make it stop.",
        "{amount}, courtesy of {giver}.",
    ),
    "beg_no": pool(
        "giver",
        "You asked {giver} for Ð. They said no.",
        "Nope, said {giver}.",
        "You begged {giver}. They pretended not to see you.",
        "No luck with {giver}. Try mining. It's free.",
        "You asked {giver} and got a lecture about budgeting instead.",
        "Not today, said {giver}.",
        "Turns out {giver} is broke too.",
        "You asked {giver}. They offered you a spoon. You said no.",
    ),
    "beg_spork": pool(
        "giver item",
        "You asked {giver} for Ð and got a {item} instead. Fair.",
        "No Ð, but {giver} handed you a {item}.",
        "Out of Ð, said {giver}, and gave you a {item}.",
        "You got a {item} from {giver}. It's still in the wrapper.",
        "Take this, said {giver}. It's a {item}.",
        "Here, said {giver}, handing you a {item} from a takeout bag.",
        "A {item}, courtesy of {giver}. It's a start.",
        "Instead of Ð, {giver} gave you a {item} and some advice.",
    ),
    "pay": pool(
        "amount tax",
        "{amount} sent. {tax} went to the Spork Treasury. The Spork Treasury thanks you.",
        "Done. The utensil tax took {tax}. The Spork Treasury thanks you.",
        "{amount} delivered, minus {tax} for the Treasury. Totally legal.",
        "Generous. {amount} sent, {tax} taxed. The Spork Treasury thanks you.",
        "{amount} is on its way. The Treasury kept {tax} for the spork fund.",
        "Paid. {tax} in utensil tax. The Spork Treasury thanks you.",
        "{amount} moved. {tax} went to the Treasury, where it'll be polished.",
        "{amount} out, {tax} to the Spork Treasury. Nobody likes taxes except the Treasury.",
    ),
    "buy": pool(
        "sporks amount",
        "Bought {sporks} for {amount}.",
        "{sporks} for {amount}. The market approves.",
        "{amount} spent on {sporks}. Long sporks.",
        "Bought {sporks}. Buy the dip, scoop the dip.",
        "{sporks} in your drawer, {amount} out of your wallet.",
        "Here's {sporks}. That'll be {amount}.",
        "{sporks} for {amount}. Diversified, sort of.",
        "You bought {sporks} for {amount}. Very portfolio.",
    ),
    "sell": pool(
        "sporks amount",
        "Sold {sporks} for {amount}.",
        "{sporks} gone, {amount} in.",
        "Sold for {amount}, minus the market's cut.",
        "You sold {sporks} for {amount}. Taking profits. Or losses. Still counts.",
        "{amount} for {sporks}. Used sporks sell for what's left of them.",
        "The market took {sporks} and paid {amount}. No questions.",
        "{sporks} sold. {amount} richer.",
        "Sell order filled. {sporks} for {amount}.",
    ),
    "croupier_open": pool(
        "",
        "Faites vos jeux. Place your bets.",
        "The table's open. The house is confident. The house is always confident.",
        "Welcome to Spork Royale. Bets in Ð only.",
        "The wheel spins soon and it doesn't wait for forks.",
        "Faites vos jeux. Much felt. Very wheel.",
        "Monsieur Spork is ready. He was born ready, in a cutlery drawer.",
        "Chips on the felt, utensils off the table.",
        "Monsieur Spork polished the wheel. Place your bets.",
    ),
    "croupier_close": pool(
        "",
        "Rien ne va plus. No more bets. Much suspense.",
        "Rien ne va plus. Hands off the felt.",
        "No more bets. The ball's rolling.",
        "Rien ne va plus. The wheel decides now.",
        "Bets are closed. Monsieur Spork spins.",
        "Rien ne va plus. Keep your forks off the table.",
        "No more bets. The house holds its breath. The house doesn't have lungs.",
        "Rien ne va plus. Here we go.",
    ),
    "croupier_zero": pool(
        "",
        "Zero. The house eats, with a spork obviously.",
        "The Ð pocket. Thanks for your contribution.",
        "Zero. The gold pocket. The house wins.",
        "It's zero. Outside bets, you know what that means.",
        "Zero. Much house. Very edge.",
        "The ball found the Ð pocket. It has great taste.",
        "Zero. The house clears the felt in one scoop.",
        "Ð pocket. Outside bets fold like a cheap spoon.",
    ),
    "croupier_win": pool(
        "number",
        "{number}. Winners, collect your Ð.",
        "{number}. The felt pays out.",
        "{number}. The house pays and is totally fine about it. Mostly.",
        "{number}. Lucky.",
        "The ball says {number}. Congrats, here's your payout.",
        "{number}. Monsieur Spork pays with grace and a little pain.",
        "{number}. The spoons watching are furious.",
        "{number}. Payout time.",
    ),
    "croupier_lose": pool(
        "number",
        "{number}. The house thanks you. It always does.",
        "{number}. Nobody hit. The house buys a new spork.",
        "{number}. Clean sweep for the house.",
        "The ball says {number}. The felt says thanks.",
        "{number}. No winners. The wheel has no regrets.",
        "{number}. The house scoops it all. Scoops, because spork.",
        "{number}. Better luck next spin.",
        "{number}. Much loss. Very house.",
    ),
    "croupier_empty": pool(
        "",
        "No bets, so the table's closed. Monsieur Spork went back to polishing.",
        "Nobody played. The wheel stays put.",
        "Empty table. Monsieur Spork isn't offended. He's a little offended.",
        "No chips on the felt. Table closed.",
        "No bets this round. The house keeps its Ð warm.",
        "Table closed. Even the forks didn't bet.",
        "Nobody bet, so the wheel's taking a nap.",
        "The felt stays clean. Table closed.",
    ),
    "croupier_cable": pool(
        "",
        "The croupier tripped over a cable. Every bet's been refunded.",
        "Monsieur Spork tripped over a cable. All bets are back in your wallet.",
        "The croupier tripped over a cable and took the wheel with him. Bets refunded.",
        "Cable incident. The round's off and every Ð is refunded.",
        "The wheel lost power. Monsieur Spork is mortified. Bets refunded.",
        "The croupier tripped over a cable. Embarrassing. Every bet's refunded.",
        "Round's off. A cable was involved. Your Ð is back.",
        "The croupier tripped over a cable. Everything's refunded and we're pretending this never happened.",
    ),
    "eggs": pool(
        "",
        "You found a rare line. 1 in 500. Tell no one.",
        "The Spork Treasury has noticed you. Could be good, could be bad.",
        "Legend says a spork once forged itself. Legends lie. Sporks don't.",
        "This is the secret line. It's worth nothing, like a spoon.",
        "Much wow. Very wow. Such wow. Wow.",
        "A fork walks into a bar. It can't hold the drink. A spork could.",
        "To the moon. On a spork, obviously.",
        "This line is a collectible. It doesn't go in your drawer.",
        "The spoon, the foon and the knork know a secret. So does the Superior Spork.",
        "Dogecoin was here before you and it'll be here after. So will the spork.",
    ),
}

# tier key, +1 or -1, headline; the banner and the market card add the tier and the percent
MARKET_EVENTS: tuple[tuple[str, int, str], ...] = (
    ("plastic", 1, "Fast food chain stops handing out plastic sporks"),
    ("plastic", 1, "Napkin shortage sparks a run on plastic"),
    ("plastic", -1, "Fast food chain finds a warehouse full of plastic sporks"),
    ("plastic", -1, "Landfill says plastic sporks are basically renewable"),
    ("bamboo", 1, "Wellness influencer calls bamboo sporks a lifestyle"),
    ("bamboo", -1, "Pandas file a complaint about bamboo sporks"),
    ("stainless", 1, "Dishwasher makers endorse stainless sporks"),
    ("stainless", -1, "Someone saw a magnet near the stainless warehouse"),
    ("titanium", 1, "Camping season starts early"),
    ("titanium", -1, "Everyone decides to stay inside this weekend"),
    ("gold", 1, "A yacht orders gold-plated sporks in bulk"),
    ("gold", -1, "Gold-plated sporks turn out to be mostly plating"),
    ("superior", 1, "Nobody's forged a Superior Spork all week"),
    ("superior", -1, "Someone finds a box of Superior Sporks in their nan's kitchen"),
)

# key, button label, how a line says it; keys go in custom ids, so letters only
SEARCH_SPOTS: dict[str, tuple[str, str]] = {
    "couch": ("Couch cushions", "the couch cushions"),
    "server": ("Server room", "the server room"),
    "dishwasher": ("Dishwasher", "the dishwasher"),
    "junk": ("Junk drawer", "the junk drawer"),
    "foodcourt": ("Food court", "the food court"),
    "ewaste": ("E-waste bin", "the e-waste bin"),
    "vending": ("Vending machine", "the vending machine"),
    "cloud": ("The cloud", "the cloud"),
    "mempool": ("The mempool", "the mempool"),
    "lunchbox": ("A fork's lunchbox", "a fork's lunchbox"),
    "glovebox": ("Glovebox", "the glovebox"),
    "keyboard": ("Old keyboard", "an old keyboard"),
}

HACK_TARGETS: tuple[str, ...] = (
    "a fork's crypto wallet",
    "the Spoon Cartel's mainframe",
    "a smart fridge",
    "the cafeteria's card reader",
    "a ladle's Dogecoin node",
    "a chopstick's cloud backup",
    "the whisk's email",
    "a vending machine",
    "the Fork Bank",
    "a butter knife's bank account",
)

BEG_GIVERS: tuple[str, ...] = (
    "Monsieur Spork",
    "the Spork Treasury",
    "a rich fork",
    "a retired ladle",
    "umbleh",
    "a spoon with a guilty conscience",
    "a passing knork",
    "a gold-plated spork on a yacht",
    "your nan's cutlery drawer",
    "a chopstick who owes you one",
)


@dataclass(frozen=True)
class Lore:
    title: str
    text: str
    tag: str = ""  # under the title on the banner; sporks show their numbers instead


LORE: dict[str, Lore] = {
    "drawer": Lore(
        "The Drawer",
        "Every kitchen has one drawer where the utensils fight it out. Ours has been at war since the first spork"
        " showed up and made everyone else look redundant. Forks call it an abomination. Spoons call it a threat."
        " Sporks call it Tuesday. Get caught yoinking and you end up in the back of it with the twist ties.",
        "Where it all happens",
    ),
    "doge": Lore(
        "Ð",
        "Ð started as a joke on the internet and ended up the only money a spork will take. You mine it by smacking"
        " computers, because nobody in the Drawer read the docs. It's worth nothing outside the Drawer, which is"
        " exactly why everyone wants more.",
        "The money",
    ),
    "treasury": Lore(
        "The Spork Treasury",
        "The Treasury takes 2% of every payment and fines every hacker it traces. Nobody knows where it keeps the Ð."
        " Rumor says it's a very large spoon. The Treasury says that's slander.",
        "The taxman",
    ),
    "exchange": Lore(
        "The Spork Exchange",
        "Prices move every ten minutes on gossip, camping season and whatever real Dogecoin did today. Analysts have"
        " tried to predict it. Analysts are mostly forks, so they keep missing.",
        "The market",
    ),
    "monsieur": Lore(
        "Monsieur Spork",
        "The croupier at Spork Royale. Stainless, polished, a little smug. He's never explained why the zero pocket"
        " is gold, and he trips over the same cable every time the bot restarts. He refunds everyone anyway. Class.",
        "The croupier",
    ),
    "plastic": Lore(
        "Plastic Spork",
        "Born in a takeout bag, raised in a glovebox. It snaps if you look at it wrong, but every legend has to start"
        " somewhere, and most of them start here.",
    ),
    "bamboo": Lore(
        "Bamboo Spork",
        "Grown, not made. It smells a little like a yoga studio and tells everyone it's compostable. The pandas have"
        " filed several complaints.",
    ),
    "stainless": Lore(
        "Stainless Spork",
        "The working spork. Dishwasher safe, drawer tested, and it's seen things in the back of a cafeteria that no"
        " utensil should see.",
    ),
    "titanium": Lore(
        "Titanium Spork",
        "Built for mountains, mostly used at desks. Weighs nothing, costs a lot, and won't shut up about the one time"
        " it went camping.",
    ),
    "gold": Lore(
        "Gold-Plated Spork",
        "Gold on the outside, stainless on the inside, ego all the way through. Yachts buy these by the crate and"
        " never once use them.",
    ),
    "superior": Lore(
        "Superior Spork",
        "Knife edge, spoon bowl, fork tines. The forge only makes one in about twenty-five tries and melts the rest"
        " into regret. It never breaks, it never bends, and it knows it.",
    ),
    "umbleh": Lore(
        "umbleh's Spork",
        "umbleh forged it once, then hid the recipe inside the forge so nobody could copy it. It glows red near"
        " computers. Hold it and nobody can yoink you, your yoinks never miss, and no hack ever gets traced.",
    ),
    "foon": Lore(
        "Foon",
        "Half fork, half spoon, all mistake. It's what the forge makes when it isn't paying attention. Don't throw it"
        " out. You'll see.",
    ),
    "knork": Lore(
        "Knork",
        "A fork that wanted to be a knife and got about halfway. Useless at dinner. Weirdly important somewhere else.",
    ),
    "spoon": Lore(
        "Spoon",
        "The sworn enemy. No tines, no edge, no ambition. The forge spits one out when it's angry. Keep it anyway."
        " Spoons know things they shouldn't.",
    ),
}
LORE_SECRET = "umbleh"  # stays locked until you hold one
LORE_LOCKED = Lore(
    "???",
    "Nobody's seen it in years. The spoon, the foon and the knork know where it is, and so does the Superior Spork."
    " None of them are talking.",
)

REFUSALS: dict[str, str] = {
    "drawer": "You're in the Drawer. You get out {when}.",
    "broke": "Not enough Ð. You have {balance}.",
    "drawer_full": "Your drawer's full. {size} sporks max.",
    "no_wallet": "They don't have a wallet yet.",
    "no_board": "Nobody here has a wallet yet.",
    "bot": "Bots don't do sporks.",
    "daily_wait": "Already claimed today. Come back {when}.",
    "forge_short": "Forging takes {need}. You have {count}.",
    "forge_top": "That can't be forged into anything.",
    "pay_self": "You can't pay yourself.",
    "pay_range": "You can send {low} to {high}.",
    "yoink_self": "You can't yoink yourself.",
    "yoink_wait": "Lie low for a bit. You can yoink again {when}.",
    "yoink_shield": "They just got yoinked. Try again {when}.",
    "yoink_drawer": "They're already in the Drawer.",
    "yoink_poor": "You need {low} to yoink. Getting caught isn't free.",
    "yoink_broke": "They're broke. Nothing to yoink.",
    "yoink_umbleh": "They're holding umbleh's Spork. Nobody yoinks them.",
    "search_wait": "You just looked. Search again {when}.",
    "hack_wait": "Lie low. You can hack again {when}.",
    "hack_poor": "You need {low} to hack. Getting traced isn't free.",
    "beg_wait": "Give it a sec. You can beg again {when}.",
    "no_lore": "Nothing in the Codex about that.",
    "spork_gone": "That spork isn't in your drawer anymore.",
    "not_buyable": "You can't buy that one. It has to be forged.",
    "not_sellable": "Nobody's buying that.",
    "sell_short": "You only have {count}.",
    "sell_none": "No spares to sell.",
    "trade_range": "Pick 1 to {most}.",
    "market_closed": "The market's still opening. Try again in a minute.",
    "bets_closed": "Bets are closed.",
    "bet_min": "The smallest bet is {low}.",
    "bet_max": "That's over {high} on one spot.",
    "round_max": "That's over {high} for one round.",
    "bet_amount": "Bets are whole Ð amounts, like 250.",
    "bet_numbers": "Only numbers, like 17 or 17 18.",
    "bet_range": "The table goes from 0 to 36.",
    "bet_repeat": "Each number only once.",
    "straight_one": "A straight bet is one number.",
    "split_two": "A split is two numbers that touch, like 17 18.",
    "split_touch": "{low} and {high} don't touch on the table.",
    "bet_shape": "Pick 1, 2, 3, 4 or 6 numbers that sit together.",
    "street_row": "A street is a row of three, like 7 8 9.",
    "corner_four": "A corner is four numbers in a square, like 17 18 20 21.",
    "corner_square": "Those four don't make a square.",
    "six_line_rows": "A six line is two rows next to each other, like 7 to 12.",
    "undo_empty": "Nothing to undo.",
    "double_empty": "Nothing to double.",
    "repeat_empty": "You didn't bet last round.",
    "spin_opener": "Only whoever opened the table can spin early.",
    "spin_empty": "Put a bet down before you spin.",
    "tables_full": "Too many tables are open right now. Try again soon.",
    "table_gone": "That table's closed. Start a new one with /roulette.",
    "table_open": "There's already a table open here.",
    "table_perms": "I need to be able to post images here.",
    "verify_open": "You can check it once the wheel's spun.",
}


class Flavor:
    def __init__(self, rng: random.Random | None = None) -> None:
        self.rng = rng or random.Random()
        self._last = TTLCache(ttl=LAST_LINE_TTL, max_size=8192)  # (audience, pool) -> the last line's index

    def line(self, name: str, audience: int, /, **fields: object) -> str:
        if self.rng.randrange(EGG_ODDS) == 0:
            return self._pick("eggs", audience, {})
        return self._pick(name, audience, fields)

    def _pick(self, name: str, audience: int, fields: dict[str, object]) -> str:
        lines = POOLS[name].lines
        last = self._last.get((audience, name))
        index = self.rng.choice([i for i in range(len(lines)) if i != last])
        self._last.set((audience, name), index)
        return lines[index].format_map(fields)


def refusal(code: str, **fields: object) -> str:
    return REFUSALS[code].format_map(fields)


def refusal_text(error: EconomyError) -> str:
    fields = {
        key: f"{ts(value):R}" if isinstance(value, datetime.datetime) else value for key, value in error.fields.items()
    }
    return refusal(error.code, **fields)

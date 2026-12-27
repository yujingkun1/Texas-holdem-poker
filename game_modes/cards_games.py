"""MVP card-game rule engines for the Royal Hold'em game hub.

The engines are deterministic, side-effect free helpers intended for room state
integration. Cards are represented as ``(rank, suit)`` tuples.  Rank uses the
usual integer scale where 3..14 are 3..A and 15/16 are the small/big jokers.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import random
from typing import Iterable, List, Mapping, Optional, Sequence, Tuple

Card = Tuple[int, str]

SUITS = ("spades", "hearts", "clubs", "diamonds")
BASE_RANKS = tuple(range(2, 15))


def make_deck(*, copies: int = 1, rng: Optional[random.Random] = None) -> List[Card]:
    """Build a standard 54-card deck, optionally repeated for team games."""
    deck: List[Card] = []
    for _ in range(max(1, copies)):
        deck.extend((rank, suit) for rank in BASE_RANKS for suit in SUITS)
        deck.extend(((15, "joker-small"), (16, "joker-big")))
    (rng or random).shuffle(deck)
    return deck


def _deal(deck: Sequence[Card], players: int, cards_each: int, kitty: int = 0):
    if players < 1 or cards_each < 1 or len(deck) < players * cards_each + kitty:
        raise ValueError("deck cannot satisfy requested deal")
    hands = [list(deck[i * cards_each : (i + 1) * cards_each]) for i in range(players)]
    start = players * cards_each
    return hands, list(deck[start : start + kitty])


def deal_doudizhu(*, rng: Optional[random.Random] = None):
    """Deal 斗地主 into three 17-card hands and a 3-card kitty."""
    deck = make_deck(rng=rng)
    hands, kitty = _deal(deck, 3, 17, 3)
    return {"hands": hands, "kitty": kitty, "players": 3}


def deal_baohuang(*, rng: Optional[random.Random] = None):
    """Deal a five-player 保皇 MVP using two decks and an eight-card kitty.

    The return value includes ``roles``.  The first player holding a big joker
    is marked ``emperor`` and the first player holding the other big joker is
    marked ``baofu``.  Remaining players are ``commoner``.  Variant tables can
    replace this role assignment while keeping the deal contract.
    """
    deck = make_deck(copies=2, rng=rng)
    hands, kitty = _deal(deck, 5, 20, 8)
    roles = ["commoner"] * 5
    big_joker_holders = [i for i, hand in enumerate(hands) if (16, "joker-big") in hand]
    if big_joker_holders:
        roles[big_joker_holders[0]] = "emperor"
        if len(big_joker_holders) > 1:
            roles[big_joker_holders[1]] = "baofu"
    return {"hands": hands, "kitty": kitty, "roles": roles, "players": 5}


def deal_gouji(*, rng: Optional[random.Random] = None):
    """Deal 够级 to six players from two decks (18 cards each)."""
    deck = make_deck(copies=2, rng=rng)
    hands, kitty = _deal(deck, 6, 18, 0)
    return {"hands": hands, "kitty": kitty, "players": 6}


@dataclass(frozen=True)
class Play:
    kind: str
    cards: Tuple[Card, ...]
    value: int
    length: int

    def to_dict(self):
        return {"kind": self.kind, "cards": [list(c) for c in self.cards], "value": self.value, "length": self.length}


def _normal_cards(cards: Iterable[Card]) -> Tuple[Card, ...]:
    return tuple(cards)


def _straight(values: Sequence[int]) -> bool:
    vals = sorted(set(values))
    return len(vals) >= 5 and len(vals) == len(values) and max(vals) <= 14 and vals == list(range(vals[0], vals[-1] + 1))


def classify_play(cards: Iterable[Card]) -> Optional[Play]:
    """Classify a 斗地主-style play. Returns None for an illegal combination."""
    seq = _normal_cards(cards)
    if not seq:
        return None
    counts = Counter(rank for rank, _ in seq)
    vals = sorted(counts)
    n = len(seq)
    if n == 1:
        return Play("single", seq, vals[0], 1)
    if n == 2:
        if set(vals) == {15, 16}:
            return Play("rocket", seq, 16, 2)
        if len(counts) == 1:
            return Play("pair", seq, vals[0], 2)
        return None
    if n == 3 and len(counts) == 1:
        return Play("triple", seq, vals[0], 3)
    if n == 4 and len(counts) == 1:
        return Play("bomb", seq, vals[0], 4)
    if n == 4 and sorted(counts.values()) == [1, 3]:
        triple = next(v for v, c in counts.items() if c == 3)
        return Play("triple_single", seq, triple, 4)
    if n == 5 and sorted(counts.values()) == [2, 3]:
        triple = next(v for v, c in counts.items() if c == 3)
        return Play("triple_pair", seq, triple, 5)
    if n >= 5 and all(c == 1 for c in counts.values()) and _straight(vals):
        return Play("straight", seq, max(vals), n)
    if n >= 6 and n % 2 == 0 and all(c == 2 for c in counts.values()) and _straight(vals):
        return Play("pair_straight", seq, max(vals), n)
    # Airplane: consecutive triples, optionally with one single wing per triple.
    triple_vals = sorted(v for v, c in counts.items() if c == 3)
    if len(triple_vals) >= 2 and _straight(triple_vals):
        groups = len(triple_vals)
        remainder = n - groups * 3
        if remainder in (0, groups) and all(c in (1, 3) for c in counts.values()):
            return Play("airplane" if remainder == 0 else "airplane_single", seq, max(triple_vals), n)
    # Four-with-two (wing pair or singles) is supported as a practical variant.
    quad_vals = [v for v, c in counts.items() if c == 4]
    if len(quad_vals) == 1 and n in (6, 8):
        q = quad_vals[0]
        if sum(c for v, c in counts.items() if v != q) == n - 4:
            kind = "quad_pair" if n == 8 and sorted(c for v, c in counts.items() if v != q) == [2, 2] else "quad_single"
            return Play(kind, seq, q, n)
    return None


def validate_play(hand: Iterable[Card], cards: Iterable[Card]) -> Optional[Play]:
    """Return a play only when every requested card exists in ``hand``."""
    hand_counter = Counter(hand)
    seq = _normal_cards(cards)
    if not seq:
        return None
    requested = Counter(seq)
    if any(hand_counter[c] < count for c, count in requested.items()):
        return None
    return classify_play(seq)


def can_beat(candidate: Play, previous: Optional[Play]) -> bool:
    """Compare two plays using common 斗地主 ordering rules."""
    if previous is None:
        return True
    if candidate.kind == "rocket":
        return True
    if previous.kind == "rocket":
        return False
    if candidate.kind == "bomb" and previous.kind != "bomb":
        return True
    if previous.kind == "bomb" and candidate.kind != "bomb":
        return False
    if candidate.kind != previous.kind or candidate.length != previous.length:
        return False
    return candidate.value > previous.value


def compare_play(candidate_cards: Iterable[Card], previous_cards: Iterable[Card]) -> bool:
    candidate = classify_play(candidate_cards)
    previous = classify_play(previous_cards)
    return bool(candidate and can_beat(candidate, previous))


def next_player(current: int, player_count: int, *, skip: int = 0, direction: int = 1) -> int:
    """Return the next seat, wrapping around and optionally skipping seats."""
    if player_count < 1:
        raise ValueError("player_count must be positive")
    if current < 0 or current >= player_count:
        raise ValueError("current seat outside player range")
    step = 1 if direction >= 0 else -1
    return (current + step * (skip + 1)) % player_count


def score_round(game: str, *, winner: int, players: int, multiplier: int = 1, spring: bool = False) -> List[int]:
    """Compute a small, transparent round score vector for the game hub.

    斗地主 awards the winner two shares and each loser one negative share.
    保皇 gives the emperor two shares, while 够级 uses an even winner share.
    ``spring`` doubles the absolute result, matching the common 斗地主 rule.
    """
    if players < 2 or not 0 <= winner < players:
        raise ValueError("invalid winner or player count")
    if multiplier < 1:
        raise ValueError("multiplier must be positive")
    if game == "doudizhu":
        base = 2
    elif game == "baohuang":
        base = 2
    elif game == "gouji":
        base = 1
    else:
        raise ValueError(f"unsupported game: {game}")
    factor = multiplier * (2 if spring else 1)
    gain = base * factor
    scores = [-factor] * players
    scores[winner] = gain
    # Keep the vector zero-sum for UI statistics.
    scores[winner] -= sum(scores)
    return scores


GAME_MODES: Mapping[str, Mapping[str, object]] = {
    "doudizhu": {"name": "斗地主", "players": (3, 3), "deck_copies": 1, "deal": deal_doudizhu},
    "baohuang": {"name": "保皇", "players": (5, 5), "deck_copies": 2, "deal": deal_baohuang},
    "gouji": {"name": "够级", "players": (6, 6), "deck_copies": 2, "deal": deal_gouji},
}


def create_game(mode: str, players: Optional[int] = None, **kwargs):
    """Create a serializable game state for a supported card mode.

    ``players`` is validated against the mode's fixed MVP table size.  The
    returned dict is intentionally framework-neutral so Flask or Socket.IO
    rooms can embed it without importing an engine class.
    """
    key = (mode or "").strip().lower()
    config = GAME_MODES.get(key)
    if config is None:
        raise ValueError(f"unsupported game mode: {mode}")
    expected = int(config["players"][0])
    if players is not None and players != expected:
        raise ValueError(f"{key} requires {expected} players in the MVP rules")
    state = dict(config["deal"](**kwargs))
    state.update({"mode": key, "name": config["name"], "current_player": 0, "last_play": None})
    return state

"""Pure-Python UNO rules engine used by the multi-game lobby.

The engine is deliberately transport agnostic.  A caller can serialize the
``UnoState`` dataclass and drive it from Flask, Socket.IO, or a CLI.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import random
from typing import Iterable, List, Optional, Sequence

COLORS = ("red", "yellow", "green", "blue")
WILD = "wild"
VALUES = tuple(str(number) for number in range(10)) + ("skip", "reverse", "draw2")
WILD_VALUES = ("wild", "wild4")


@dataclass(frozen=True)
class UnoCard:
    """An UNO card.  Wild cards have ``color == 'wild'`` until chosen."""

    color: str
    value: str

    @property
    def points(self) -> int:
        return card_points(self)

    @property
    def is_wild(self) -> bool:
        return self.value in WILD_VALUES

    def label(self) -> str:
        return f"{self.color}:{self.value}"


@dataclass
class UnoState:
    """Mutable state for one UNO round."""

    players: List[str]
    hands: List[List[UnoCard]]
    draw_pile: List[UnoCard]
    discard_pile: List[UnoCard]
    current_player: int = 0
    direction: int = 1
    chosen_color: Optional[str] = None
    pending_draw: int = 0
    winner: Optional[int] = None
    scores: List[int] = field(default_factory=list)

    @property
    def top_card(self) -> UnoCard:
        if not self.discard_pile:
            raise ValueError("discard pile is empty")
        return self.discard_pile[-1]

    @property
    def is_finished(self) -> bool:
        return self.winner is not None

    def snapshot(self, reveal_hands: bool = True) -> dict:
        """Return a JSON-friendly state projection for a websocket payload."""
        return {
            "players": list(self.players),
            "hands": [[card.label() for card in hand] for hand in self.hands]
            if reveal_hands
            else [len(hand) for hand in self.hands],
            "top_card": self.top_card.label(),
            "current_player": self.current_player,
            "direction": self.direction,
            "chosen_color": self.chosen_color,
            "pending_draw": self.pending_draw,
            "winner": self.winner,
            "scores": list(self.scores),
        }


def create_deck() -> List[UnoCard]:
    """Build a standard 108-card UNO deck in canonical order."""
    deck: List[UnoCard] = []
    for color in COLORS:
        deck.append(UnoCard(color, "0"))
        for number in range(1, 10):
            deck.extend((UnoCard(color, str(number)), UnoCard(color, str(number))))
        for action in ("skip", "reverse", "draw2"):
            deck.extend((UnoCard(color, action), UnoCard(color, action)))
    deck.extend(UnoCard(WILD, value) for value in ("wild", "wild4") for _ in range(4))
    return deck


def card_points(card: UnoCard) -> int:
    """Return the round score contributed by a card left in a hand."""
    if card.value.isdigit():
        return int(card.value)
    if card.value in {"skip", "reverse", "draw2"}:
        return 20
    return 50


def _draw_one(state: UnoState) -> UnoCard:
    if not state.draw_pile:
        _reshuffle_discard(state)
    if not state.draw_pile:
        raise RuntimeError("no cards remaining in UNO draw pile")
    return state.draw_pile.pop()


def _reshuffle_discard(state: UnoState) -> None:
    """Recycle all but the top discard card into the draw pile."""
    if len(state.discard_pile) <= 1:
        return
    top = state.discard_pile[-1]
    recycled = state.discard_pile[:-1]
    state.discard_pile = [top]
    random.shuffle(recycled)
    state.draw_pile.extend(recycled)


def new_game(
    players: Sequence[str],
    *,
    cards_each: int = 7,
    seed: Optional[int] = None,
    first_player: int = 0,
) -> UnoState:
    """Create and deal a round for 2–10 players.

    The first discard is guaranteed to be a non-wild number/action card.  This
    keeps the opening turn deterministic and avoids an implicit opening effect.
    """
    if not 2 <= len(players) <= 10:
        raise ValueError("UNO supports 2 to 10 players")
    if cards_each < 1:
        raise ValueError("cards_each must be positive")
    if not 0 <= first_player < len(players):
        raise IndexError("first_player out of range")
    rng = random.Random(seed)
    deck = create_deck()
    rng.shuffle(deck)
    hands = [[] for _ in players]
    for _ in range(cards_each):
        for hand in hands:
            hand.append(deck.pop())
    # Find a non-wild opening card and move any cards above it back to the deck.
    opening_index = next(
        (index for index, card in enumerate(reversed(deck)) if not card.is_wild),
        None,
    )
    if opening_index is None:
        raise RuntimeError("deck has no opening card")
    actual_index = len(deck) - 1 - opening_index
    opening = deck.pop(actual_index)
    deck.append(opening)  # opening is popped by the state initialization below
    opening = deck.pop()
    state = UnoState(
        players=list(players),
        hands=hands,
        draw_pile=deck,
        discard_pile=[opening],
        current_player=first_player,
        scores=[0 for _ in players],
    )
    return state


def is_legal(card: UnoCard, top: UnoCard, chosen_color: Optional[str] = None, pending_draw: int = 0) -> bool:
    """Check whether ``card`` can be played on the current discard.

    Draw penalties are stackable.  A +2 can answer +2, and a +4 can answer +4.
    A wild card may always be played when there is no pending penalty.
    """
    if pending_draw:
        return card.value == ("draw2" if pending_draw % 2 == 0 else "wild4") or (
            pending_draw >= 4 and card.value == "wild4"
        )
    if card.is_wild:
        return True
    active_color = chosen_color or (top.color if top.color != WILD else None)
    return card.color == active_color or card.value == top.value


def legal_moves(state: UnoState, player_index: Optional[int] = None) -> List[int]:
    """Return hand indexes that are legal for the current player."""
    index = state.current_player if player_index is None else player_index
    if index != state.current_player:
        return []
    return [
        i
        for i, card in enumerate(state.hands[index])
        if is_legal(card, state.top_card, state.chosen_color, state.pending_draw)
    ]


def create_game(players: Sequence[str], **kwargs) -> UnoState:
    """Unified game-hub entry point for starting an UNO round."""
    return new_game(players, **kwargs)


def draw_cards(state: UnoState, player_index: int, count: int = 1) -> List[UnoCard]:
    """Draw cards for a player, resolving a pending penalty when applicable."""
    if state.is_finished:
        raise RuntimeError("round already finished")
    if player_index != state.current_player:
        raise ValueError("it is not this player's turn")
    if count < 1:
        raise ValueError("count must be positive")
    total = count + state.pending_draw
    drawn = [_draw_one(state) for _ in range(total)]
    state.hands[player_index].extend(drawn)
    state.pending_draw = 0
    return drawn


def next_player(state: UnoState, steps: int = 1) -> int:
    """Advance the turn pointer and return the new player index."""
    if steps < 0:
        raise ValueError("steps must be non-negative")
    state.current_player = (state.current_player + state.direction * steps) % len(state.players)
    return state.current_player


def play_card(
    state: UnoState,
    player_index: int,
    hand_index: int,
    *,
    chosen_color: Optional[str] = None,
) -> UnoCard:
    """Play one card and apply its action.  Returns the played card."""
    if state.is_finished:
        raise RuntimeError("round already finished")
    if player_index != state.current_player:
        raise ValueError("it is not this player's turn")
    hand = state.hands[player_index]
    if not 0 <= hand_index < len(hand):
        raise IndexError("hand_index out of range")
    card = hand[hand_index]
    if not is_legal(card, state.top_card, state.chosen_color, state.pending_draw):
        raise ValueError(f"illegal UNO play: {card.label()}")
    if card.value in WILD_VALUES:
        if chosen_color not in COLORS:
            raise ValueError("wild cards require chosen_color red/yellow/green/blue")
        state.chosen_color = chosen_color
    else:
        state.chosen_color = None
    hand.pop(hand_index)
    state.discard_pile.append(card)

    # Resolve action and turn movement.  Reverse acts as skip in a two-player game.
    if card.value == "draw2":
        state.pending_draw += 2
        next_player(state)
    elif card.value == "wild4":
        state.pending_draw += 4
        next_player(state)
    elif card.value == "skip":
        next_player(state, 2)
    elif card.value == "reverse":
        state.direction *= -1
        next_player(state, 2 if len(state.players) == 2 else 1)
    else:
        next_player(state)

    if not hand:
        state.winner = player_index
        state.scores[player_index] += score_round(state, player_index)
    return card


def score_round(state: UnoState, winner_index: int) -> int:
    """Return points in all opponents' hands and validate winner index."""
    if not 0 <= winner_index < len(state.players):
        raise IndexError("winner_index out of range")
    return sum(
        card_points(card)
        for index, hand in enumerate(state.hands)
        if index != winner_index
        for card in hand
    )


__all__ = [
    "COLORS",
    "UnoCard",
    "UnoState",
    "card_points",
    "create_deck",
    "create_game",
    "draw_cards",
    "is_legal",
    "legal_moves",
    "new_game",
    "next_player",
    "play_card",
    "score_round",
]

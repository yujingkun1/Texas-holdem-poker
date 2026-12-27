"""Mahjong rule engine for the multi-game hub.

This module intentionally keeps the state and rules framework-agnostic so it can be
used from Flask routes, Socket.IO handlers, or a future standalone service.  It
supports two selectable variants:

* ``shanma`` (山麻 / common Chinese mahjong) uses the full 136-tile wall.
* ``chuanma`` (川麻 / Sichuan mahjong) uses the 108 suited tiles and exposes the
  exchange-three and missing-suit actions used by the variant.

Tile identifiers are compact strings: ``1m``–``9m`` (characters), ``1p``–``9p``
(dots), ``1s``–``9s`` (bamboos), and honors ``E S W N P F C``.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import random
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

SUITS: Tuple[str, ...] = ("m", "p", "s")
HONORS: Tuple[str, ...] = ("E", "S", "W", "N", "P", "F", "C")
VARIANTS = {"shanma", "chuanma"}


class MahjongError(ValueError):
    """Raised for invalid tile, variant, or table action."""


def normalize_variant(variant: str) -> str:
    value = (variant or "shanma").strip().lower()
    aliases = {"山麻": "shanma", "川麻": "chuanma", "sichuan": "chuanma"}
    value = aliases.get(value, value)
    if value not in VARIANTS:
        raise MahjongError(f"unsupported mahjong variant: {variant}")
    return value


def variant_rules(variant: str = "shanma") -> Dict[str, object]:
    value = normalize_variant(variant)
    if value == "chuanma":
        return {
            "variant": value,
            "display_name": "川麻",
            "players": 4,
            "deck_size": 108,
            "honors": False,
            "exchange_three": True,
            "missing_suit": True,
            "allow_seven_pairs": False,
        }
    return {
        "variant": value,
        "display_name": "山麻",
        "players": 4,
        "deck_size": 136,
        "honors": True,
        "exchange_three": False,
        "missing_suit": False,
        "allow_seven_pairs": True,
    }


def tile_sort_key(tile: str) -> Tuple[int, int]:
    """Return a stable human-friendly ordering key for a tile identifier."""
    if len(tile) == 2 and tile[0].isdigit() and tile[1] in SUITS:
        return (SUITS.index(tile[1]), int(tile[0]))
    if tile in HONORS:
        return (len(SUITS), HONORS.index(tile) + 1)
    raise MahjongError(f"invalid tile: {tile}")


def validate_tile(tile: str, *, allow_honors: bool = True) -> str:
    if not isinstance(tile, str):
        raise MahjongError("tile must be a string")
    value = tile.strip()
    valid_suited = len(value) == 2 and value[0] in "123456789" and value[1] in SUITS
    valid_honor = value in HONORS
    if not valid_suited and not (allow_honors and valid_honor):
        raise MahjongError(f"invalid tile: {tile}")
    return value


def build_wall(variant: str = "shanma") -> List[str]:
    """Build an unshuffled wall with four copies of each tile."""
    rules = variant_rules(variant)
    tiles = [f"{rank}{suit}" for suit in SUITS for rank in range(1, 10)]
    if rules["honors"]:
        tiles.extend(HONORS)
    return [tile for tile in tiles for _ in range(4)]


def create_wall(variant: str = "shanma", seed: Optional[int] = None) -> List[str]:
    wall = build_wall(variant)
    random.Random(seed).shuffle(wall)
    return wall


def deal_hands(
    wall: Sequence[str],
    player_count: int = 4,
    hand_size: int = 13,
) -> Tuple[List[List[str]], List[str]]:
    """Deal ``hand_size`` tiles to each player in round-robin order.

    The returned hands are sorted for deterministic rendering.  The input wall is
    never mutated, making this helper convenient for tests and reconnects.
    """
    if player_count < 2 or player_count > 4:
        raise MahjongError("player_count must be between 2 and 4")
    if hand_size < 1:
        raise MahjongError("hand_size must be positive")
    needed = player_count * hand_size
    if len(wall) < needed:
        raise MahjongError("wall does not contain enough tiles")
    hands = [[] for _ in range(player_count)]
    for index in range(needed):
        hands[index % player_count].append(wall[index])
    for hand in hands:
        hand.sort(key=tile_sort_key)
    return hands, list(wall[needed:])


def draw_tile(hand: List[str], wall: List[str]) -> str:
    if not wall:
        raise MahjongError("wall is empty")
    tile = wall.pop(0)
    hand.append(tile)
    hand.sort(key=tile_sort_key)
    return tile


def discard_tile(hand: List[str], tile: str) -> None:
    value = validate_tile(tile)
    try:
        hand.remove(value)
    except ValueError as exc:
        raise MahjongError(f"tile not in hand: {value}") from exc


def _counts(tiles: Iterable[str], *, allow_honors: bool = True) -> Counter[str]:
    counts: Counter[str] = Counter()
    for tile in tiles:
        counts[validate_tile(tile, allow_honors=allow_honors)] += 1
    if any(count > 4 for count in counts.values()):
        raise MahjongError("a hand cannot contain more than four copies of a tile")
    return counts


def is_seven_pairs(tiles: Sequence[str], *, allow_honors: bool = True) -> bool:
    if len(tiles) != 14:
        return False
    counts = _counts(tiles, allow_honors=allow_honors)
    return len(counts) == 7 and all(count == 2 for count in counts.values())


def _is_sequence_start(tile: str) -> bool:
    return len(tile) == 2 and tile[0].isdigit() and tile[1] in SUITS and int(tile[0]) <= 7


def _can_form_melds(counts: Counter[str], melds_left: int) -> bool:
    if melds_left == 0:
        return not any(counts.values())
    current = next((tile for tile, count in counts.items() if count), None)
    if current is None:
        return False
    if counts[current] >= 3:
        counts[current] -= 3
        if _can_form_melds(counts, melds_left - 1):
            counts[current] += 3
            return True
        counts[current] += 3
    if _is_sequence_start(current):
        rank, suit = int(current[0]), current[1]
        sequence = (f"{rank}{suit}", f"{rank + 1}{suit}", f"{rank + 2}{suit}")
        if all(counts[tile] > 0 for tile in sequence):
            for tile in sequence:
                counts[tile] -= 1
            if _can_form_melds(counts, melds_left - 1):
                for tile in sequence:
                    counts[tile] += 1
                return True
            for tile in sequence:
                counts[tile] += 1
    return False


def is_standard_win(tiles: Sequence[str], *, allow_honors: bool = True) -> bool:
    """Check the standard four melds plus one pair Mahjong win pattern."""
    if len(tiles) != 14:
        return False
    counts = _counts(tiles, allow_honors=allow_honors)
    for pair_tile, count in list(counts.items()):
        if count < 2:
            continue
        counts[pair_tile] -= 2
        if _can_form_melds(counts, 4):
            counts[pair_tile] += 2
            return True
        counts[pair_tile] += 2
    return False


def can_win(
    hand: Sequence[str],
    incoming_tile: Optional[str] = None,
    *,
    variant: str = "shanma",
    allow_seven_pairs: Optional[bool] = None,
) -> bool:
    """Check a 13-tile hand plus an optional incoming tile."""
    rules = variant_rules(variant)
    tiles = list(hand)
    if incoming_tile is not None:
        try:
            tiles.append(validate_tile(incoming_tile, allow_honors=bool(rules["honors"])))
        except MahjongError:
            return False
    if len(tiles) != 14:
        return False
    honors = bool(rules["honors"])
    seven_pairs = rules["allow_seven_pairs"] if allow_seven_pairs is None else allow_seven_pairs
    if seven_pairs and is_seven_pairs(tiles, allow_honors=honors):
        return True
    return is_standard_win(tiles, allow_honors=honors)


def exchange_three(hand: List[str], tiles: Sequence[str]) -> List[str]:
    """Remove three same-suit tiles for 川麻换三张 and return them.

    The caller should pass exactly three tiles from one suit.  The hand is sorted
    after removal so the action can be broadcast directly to clients.
    """
    if len(tiles) != 3:
        raise MahjongError("exchange-three requires exactly three tiles")
    chosen = [validate_tile(tile, allow_honors=False) for tile in tiles]
    if len({tile[1] for tile in chosen}) != 1:
        raise MahjongError("exchange-three tiles must share one suit")
    if len(set(chosen)) != 3:
        raise MahjongError("exchange-three tiles must be distinct")
    for tile in chosen:
        if tile not in hand:
            raise MahjongError(f"tile not in hand: {tile}")
    for tile in chosen:
        hand.remove(tile)
    hand.sort(key=tile_sort_key)
    return chosen


def choose_missing_suit(hand: Sequence[str]) -> str:
    """Choose the suit with the fewest tiles, used as 川麻定缺 default advice."""
    counts = {suit: sum(1 for tile in hand if len(tile) == 2 and tile[1] == suit) for suit in SUITS}
    return min(SUITS, key=lambda suit: (counts[suit], SUITS.index(suit)))


def create_game(variant: str = "shanma", player_count: int = 4, seed: Optional[int] = None) -> "MahjongTable":
    """Create and start a ready-to-play four-seat Mahjong table."""
    table = MahjongTable(variant=variant, player_count=player_count)
    table.start(seed=seed)
    return table


def score_hand(
    tiles: Sequence[str],
    *,
    variant: str = "shanma",
    self_draw: bool = False,
    allow_seven_pairs: Optional[bool] = None,
) -> Dict[str, object]:
    """Return a compact, explainable scoring summary for a winning hand.

    This is an MVP score model suitable for lobby play and UI previews.  It keeps
    fan calculation deterministic and leaves room for a future configurable rules
    table without coupling the game hub to a single local scoring convention.
    """
    rules = variant_rules(variant)
    if not can_win(tiles, variant=variant, allow_seven_pairs=allow_seven_pairs):
        raise MahjongError("tiles do not form a winning hand")
    seven_pairs = bool((rules["allow_seven_pairs"] if allow_seven_pairs is None else allow_seven_pairs) and is_seven_pairs(tiles, allow_honors=bool(rules["honors"])))
    fan = 2 if seven_pairs else 1
    if self_draw:
        fan += 1
    return {
        "variant": rules["variant"],
        "pattern": "seven-pairs" if seven_pairs else "standard",
        "fan": fan,
        "base_points": fan,
        "total_points": fan * (3 if self_draw else 1),
        "self_draw": bool(self_draw),
    }


@dataclass
class MahjongTable:
    """Small in-memory table state used by the Flask game hub."""

    variant: str = "shanma"
    player_count: int = 4
    hands: List[List[str]] = field(default_factory=list)
    wall: List[str] = field(default_factory=list)
    discards: List[List[str]] = field(default_factory=list)
    missing_suits: Dict[int, str] = field(default_factory=dict)
    phase: str = "waiting"
    scores: List[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.variant = normalize_variant(self.variant)
        rules = variant_rules(self.variant)
        if self.player_count != rules["players"]:
            raise MahjongError("mahjong tables currently require four players")
        if not self.discards:
            self.discards = [[] for _ in range(self.player_count)]
        if not self.scores:
            self.scores = [0 for _ in range(self.player_count)]

    def start(self, seed: Optional[int] = None) -> None:
        self.wall = create_wall(self.variant, seed=seed)
        self.hands, self.wall = deal_hands(self.wall, self.player_count, 13)
        self.discards = [[] for _ in range(self.player_count)]
        self.missing_suits = {}
        self.phase = "exchange" if self.variant == "chuanma" else "playing"

    def draw(self, player: int) -> str:
        self._check_player(player)
        if self.phase not in {"playing", "exchange"}:
            raise MahjongError("table is not in a drawable phase")
        return draw_tile(self.hands[player], self.wall)

    def discard(self, player: int, tile: str) -> None:
        self._check_player(player)
        value = validate_tile(tile, allow_honors=self.variant == "shanma")
        if self.variant == "chuanma" and player in self.missing_suits:
            missing = self.missing_suits[player]
            if len(value) == 2 and value[1] == missing:
                raise MahjongError("cannot discard a tile from your missing suit after 定缺")
        discard_tile(self.hands[player], value)
        self.discards[player].append(value)

    def exchange(self, player: int, tiles: Sequence[str]) -> List[str]:
        self._check_player(player)
        if self.variant != "chuanma" or self.phase != "exchange":
            raise MahjongError("exchange-three is available only during 川麻 exchange phase")
        return exchange_three(self.hands[player], tiles)

    def set_missing_suit(self, player: int, suit: str) -> None:
        self._check_player(player)
        if self.variant != "chuanma" or suit not in SUITS:
            raise MahjongError("定缺 is available only for 川麻 and requires m, p, or s")
        self.missing_suits[player] = suit
        if len(self.missing_suits) == self.player_count:
            self.phase = "playing"

    def winner(self, player: int, incoming_tile: Optional[str] = None) -> Optional[Dict[str, object]]:
        self._check_player(player)
        if can_win(self.hands[player], incoming_tile, variant=self.variant):
            return score_hand(self.hands[player] + ([incoming_tile] if incoming_tile else []), variant=self.variant)
        return None

    def _check_player(self, player: int) -> None:
        if not isinstance(player, int) or not 0 <= player < self.player_count:
            raise MahjongError("invalid player index")


__all__ = [
    "HONORS",
    "MahjongError",
    "MahjongTable",
    "SUITS",
    "VARIANTS",
    "build_wall",
    "can_win",
    "choose_missing_suit",
    "create_game",
    "create_wall",
    "deal_hands",
    "discard_tile",
    "draw_tile",
    "exchange_three",
    "is_seven_pairs",
    "is_standard_win",
    "normalize_variant",
    "score_hand",
    "tile_sort_key",
    "validate_tile",
    "variant_rules",
]

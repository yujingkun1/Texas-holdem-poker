import itertools
import os
import random
import string
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from flask import Flask, jsonify, redirect, render_template, request
from flask_socketio import SocketIO, emit, join_room, leave_room

from game_hub import GAME_CATALOG, apply_action, create_session, get_session, join_session, serialize_session
from game_hub_socket import handle_hub_disconnect, register_hub_socket_events


def _detect_async_mode() -> str:
    forced = os.environ.get("SOCKETIO_ASYNC_MODE", "").strip().lower()
    if forced in {"gevent", "threading", "eventlet"}:
        return forced
    try:
        import gevent  # noqa: F401
        if "gunicorn" in os.environ.get("SERVER_SOFTWARE", "").lower() or os.environ.get("USE_GEVENT") == "1":
            return "gevent"
    except Exception:
        pass
    return "threading"


app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("POKER_SECRET_KEY", "royal-holdem-secret-key-2026")
ASYNC_MODE = _detect_async_mode()
socketio = SocketIO(
    app,
    cors_allowed_origins="*",
    async_mode=ASYNC_MODE,
    ping_timeout=25,
    ping_interval=10,
    max_http_buffer_size=1_000_000,
)
register_hub_socket_events(socketio)


ROOM_AUTO_DISBAND_OFFLINE_SECONDS = 30 * 60
ALL_IN_RUNOUT_DELAY_SECONDS = 1.05
DEFAULT_TURN_TIMEOUT = 30
MAX_ACTION_LOG = 80
MAX_CHAT_HISTORY = 60

SUITS = ["clubs", "diamonds", "hearts", "spades"]
RANKS = list(range(2, 15))
RANK_TO_NAME = {11: "jack", 12: "queen", 13: "king", 14: "ace"}
RANK_TO_SHORT = {11: "J", 12: "Q", 13: "K", 14: "A"}
SUIT_TO_SYMBOL = {"clubs": "♣", "diamonds": "♦", "hearts": "♥", "spades": "♠"}

HAND_RANK_ZH = {
    "royal-flush": "皇家同花顺",
    "straight-flush": "同花顺",
    "four-of-a-kind": "四条",
    "full-house": "葫芦",
    "flush": "同花",
    "straight": "顺子",
    "three-of-a-kind": "三条",
    "two-pair": "两对",
    "one-pair": "一对",
    "high-card": "高牌",
}

ALLOWED_AVATARS = ["🃏", "🦊", "🦁", "🐼", "🐯", "🎩", "👑", "🐉", "🦅", "🐺", "🤠", "🎭"]
ALLOWED_AVATAR_COLORS = [
    "#1f8f63", "#2b6cb0", "#b83280", "#c05621",
    "#805ad5", "#b7791f", "#c53030", "#0f766e",
]
ALLOWED_PROPS = {"tomato", "rose", "champagne", "bomb", "fish", "crown"}

BOT_PROFILES = [
    {"name": "AI·鲨鱼哥", "avatar": "🦅", "color": "#2b6cb0", "style": "shark"},
    {"name": "AI·稳健叔", "avatar": "🎩", "color": "#0f766e", "style": "nit"},
    {"name": "AI·狂人杰", "avatar": "🐉", "color": "#c53030", "style": "maniac"},
    {"name": "AI·读牌师", "avatar": "🎭", "color": "#805ad5", "style": "pro"},
    {"name": "AI·幸运星", "avatar": "🦊", "color": "#c05621", "style": "shark"},
    {"name": "AI·皇家猫", "avatar": "👑", "color": "#b7791f", "style": "pro"},
    {"name": "AI·铁头娃", "avatar": "🐺", "color": "#b83280", "style": "maniac"},
    {"name": "AI·熊猫侠", "avatar": "🐼", "color": "#1f8f63", "style": "nit"},
]


def get_base_path() -> str:
    env_base = os.environ.get("APP_BASE_PATH", "").strip().rstrip("/")
    header_base = request.headers.get("X-Script-Name", "").strip().rstrip("/")
    base = header_base or env_base
    if base and not base.startswith("/"):
        base = "/" + base
    return base


def _sanitize_avatar(avatar: str) -> str:
    a = (avatar or "").strip()
    return a if a in ALLOWED_AVATARS else ALLOWED_AVATARS[0]


def _sanitize_color(color: str) -> str:
    c = (color or "").strip().lower()
    return c if c in ALLOWED_AVATAR_COLORS else random.choice(ALLOWED_AVATAR_COLORS)


@dataclass
class Player:
    id: str
    name: str
    chips: int
    seat: int
    avatar: str = "🃏"
    avatar_color: str = "#1f8f63"
    is_bot: bool = False
    bot_style: str = ""
    sid: Optional[str] = None
    connected: bool = False
    ready: bool = False
    hand: List[Tuple[int, str]] = field(default_factory=list)
    current_bet: int = 0
    folded: bool = False
    all_in: bool = False
    in_hand: bool = False
    last_action: str = ""
    action_label: str = "waiting"
    action_tone: str = "neutral"
    fold_order: Optional[int] = None
    total_contribution: int = 0
    pending_leave: bool = False
    disconnected_at: Optional[float] = None
    # Stats
    total_buyin: int = 0
    hands_played: int = 0
    hands_won: int = 0
    biggest_pot: int = 0
    rebuy_count: int = 0
    # Voice state
    voice_joined: bool = False
    voice_muted: bool = True
    voice_speaking: bool = False
    voice_mode: str = "webrtc"
    # Post-hand show
    revealed_hand: bool = False


@dataclass
class Room:
    code: str
    host_id: str
    starting_chips: int
    big_blind: int
    max_players: int
    name: str = ""
    is_public: bool = True
    turn_timeout: int = DEFAULT_TURN_TIMEOUT
    allow_rebuy: bool = True
    players: List[Player] = field(default_factory=list)
    dealer_seat: Optional[int] = None
    hand_number: int = 0
    phase: str = "waiting"
    community_cards: List[Tuple[int, str]] = field(default_factory=list)
    pot: int = 0
    current_bet: int = 0
    min_raise: int = 0
    betting_round_aggression: int = 0
    turn_seat: Optional[int] = None
    turn_deadline: Optional[float] = None
    turn_token: int = 0
    pending_to_act: Set[str] = field(default_factory=set)
    fold_counter: int = 0
    hand_order_ids: List[str] = field(default_factory=list)
    last_display_order_ids: List[str] = field(default_factory=list)
    status_message: str = "等待玩家加入..."
    deck: List[Tuple[int, str]] = field(default_factory=list)
    game_active: bool = False
    reveal_all_hands: bool = False
    runout_start_board_count: Optional[int] = None
    runout_task_active: bool = False
    last_result: str = ""
    last_showdown: Dict[str, List[Tuple[int, str]]] = field(default_factory=dict)
    last_community_cards: List[Tuple[int, str]] = field(default_factory=list)
    last_player_cards: Dict[str, List[Tuple[int, str]]] = field(default_factory=dict)
    last_winner_ids: Set[str] = field(default_factory=set)
    last_folded_ids: Set[str] = field(default_factory=set)
    last_hand_names: Dict[str, str] = field(default_factory=dict)
    last_winning_cards: List[str] = field(default_factory=list)
    last_side_pot_summary: List[Dict] = field(default_factory=list)
    last_hand_had_showdown: bool = False
    last_pot_won: int = 0
    remaining_deck_for_rabbit: List[Tuple[int, str]] = field(default_factory=list)
    rabbit_cards: List[Tuple[int, str]] = field(default_factory=list)
    action_log: List[Dict] = field(default_factory=list)
    chat_history: List[Dict] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)


rooms: Dict[str, Room] = {}
state_lock = threading.RLock()
_workers_started = False
_workers_lock = threading.Lock()
_relay_rate_map: Dict[str, float] = {}


def append_log(room: Room, text: str, kind: str = "info") -> None:
    room.action_log.append({
        "id": f"{time.time():.4f}-{random.randint(100, 999)}",
        "ts": int(time.time() * 1000),
        "text": text,
        "kind": kind,
        "hand": room.hand_number,
    })
    if len(room.action_log) > MAX_ACTION_LOG:
        room.action_log = room.action_log[-MAX_ACTION_LOG:]


def all_players_offline_since(room: Room, now_ts: float) -> Optional[float]:
    humans = [p for p in room.players if not p.is_bot]
    if not humans:
        return room.created_at
    if any(player.connected for player in humans):
        return None
    timestamps = [player.disconnected_at if player.disconnected_at is not None else now_ts for player in humans]
    return max(timestamps) if timestamps else now_ts


def cleanup_fully_offline_rooms() -> None:
    now_ts = time.time()
    expired_codes: List[str] = []
    for code, room in list(rooms.items()):
        offline_since = all_players_offline_since(room, now_ts)
        if offline_since is None:
            continue
        if now_ts - offline_since >= ROOM_AUTO_DISBAND_OFFLINE_SECONDS:
            expired_codes.append(code)
    for code in expired_codes:
        rooms.pop(code, None)


def background_maintenance_loop() -> None:
    last_cleanup = time.time()
    while True:
        socketio.sleep(1.0)
        now_ts = time.time()
        with state_lock:
            if now_ts - last_cleanup >= 60:
                cleanup_fully_offline_rooms()
                last_cleanup = now_ts

            for room in list(rooms.values()):
                if (
                    room.game_active
                    and room.turn_timeout > 0
                    and room.turn_seat is not None
                    and room.turn_deadline is not None
                    and now_ts >= room.turn_deadline
                ):
                    turn_player = get_player_by_seat(room, room.turn_seat)
                    if turn_player and turn_player.id in room.pending_to_act and not turn_player.is_bot:
                        to_call = max(0, room.current_bet - turn_player.current_bet)
                        auto_act = "check" if to_call == 0 else "fold"
                        append_log(room, f"⏰ {turn_player.name} 思考超时，系统自动{'过牌' if auto_act == 'check' else '弃牌'}", "system")
                        handle_player_action(room, turn_player, auto_act, None)
                        if room.code in rooms:
                            broadcast_room_state(room)


def ensure_background_workers() -> None:
    global _workers_started
    if _workers_started or os.environ.get("POKER_DISABLE_WORKERS") == "1":
        return
    with _workers_lock:
        if _workers_started:
            return
        _workers_started = True
        socketio.start_background_task(background_maintenance_loop)


def generate_player_id() -> str:
    return "P" + "".join(random.choices(string.ascii_uppercase + string.digits, k=10))


def generate_room_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    while True:
        code = "".join(random.choices(alphabet, k=6))
        if code not in rooms:
            return code


def card_to_filename(card: Tuple[int, str]) -> str:
    rank, suit = card
    rank_name = str(rank) if rank <= 10 else RANK_TO_NAME[rank]
    return f"cards/{rank_name}_of_{suit}.png"


def card_to_short_text(card: Tuple[int, str]) -> str:
    rank, suit = card
    rank_text = str(rank) if rank <= 10 else RANK_TO_SHORT[rank]
    return f"{SUIT_TO_SYMBOL.get(suit, '?')}{rank_text}"


def rank_label(rank: int) -> str:
    return str(rank) if rank <= 10 else RANK_TO_SHORT[rank]


def build_deck() -> List[Tuple[int, str]]:
    return [(rank, suit) for suit in SUITS for rank in RANKS]


def get_player(room: Room, player_id: str) -> Optional[Player]:
    for player in room.players:
        if player.id == player_id:
            return player
    return None


def get_player_by_seat(room: Room, seat: int) -> Optional[Player]:
    for player in room.players:
        if player.seat == seat:
            return player
    return None


def remove_player_from_room(room: Room, player_id: str, reseat: bool = True) -> Optional[Player]:
    removed = get_player(room, player_id)
    if removed is None:
        return None
    room.players = [item for item in room.players if item.id != player_id]
    if reseat:
        for idx, item in enumerate(room.players):
            item.seat = idx
    humans = [p for p in room.players if not p.is_bot]
    if room.players and room.host_id == player_id:
        pool = humans if humans else room.players
        room.host_id = sorted(pool, key=lambda p: p.seat)[0].id
    return removed


def active_players(room: Room) -> List[Player]:
    return [player for player in room.players if not player.pending_leave]


def cleanup_pending_leavers(room: Room) -> None:
    room.players = sorted(active_players(room), key=lambda player: player.seat)
    for idx, player in enumerate(room.players):
        player.seat = idx
    if room.players and room.host_id not in {player.id for player in room.players}:
        humans = [p for p in room.players if not p.is_bot]
        room.host_id = (humans[0] if humans else room.players[0]).id


def next_available_seat(room: Room) -> int:
    used = {player.seat for player in room.players}
    seat = 0
    while seat in used:
        seat += 1
    return seat


def sort_seats_clockwise(seats: List[int], start_seat: Optional[int]) -> List[int]:
    ordered = sorted(seats)
    if not ordered or start_seat is None:
        return ordered
    for idx, seat in enumerate(ordered):
        if seat >= start_seat:
            return ordered[idx:] + ordered[:idx]
    return ordered


def next_seat_from(seats: List[int], from_seat: int) -> Optional[int]:
    ordered = sorted(seats)
    if not ordered:
        return None
    for seat in ordered:
        if seat > from_seat:
            return seat
    return ordered[0]


def set_player_status(player: Player, label: str, tone: str) -> None:
    player.action_label = label
    player.action_tone = tone


def reset_player_status(player: Player) -> None:
    if player.folded:
        set_player_status(player, "弃牌", "neutral")
        return
    if player.all_in:
        set_player_status(player, "ALL-IN", "all-in")
        return
    set_player_status(player, "等待中", "neutral")


def build_hand_order_ids(room: Room, ordered_seats: List[int]) -> List[str]:
    result: List[str] = []
    for seat in ordered_seats:
        player = get_player_by_seat(room, seat)
        if player is not None:
            result.append(player.id)
    return result


def eligible_players_for_hand(room: Room) -> List[Player]:
    return [player for player in active_players(room) if player.chips > 0]


def assign_position_labels(room: Room) -> Dict[int, str]:
    hand_players = [player for player in room.players if player.in_hand]
    if not hand_players or room.dealer_seat is None:
        return {}
    ordered_seats = sort_seats_clockwise([p.seat for p in hand_players], room.dealer_seat)
    labels: Dict[int, str] = {}
    count = len(ordered_seats)
    if count == 2:
        labels[ordered_seats[0]] = "BTN/SB"
        labels[ordered_seats[1]] = "BB"
        return labels
    labels[ordered_seats[0]] = "BTN"
    labels[ordered_seats[1]] = "SB"
    labels[ordered_seats[2]] = "BB"
    for idx in range(3, count):
        seat = ordered_seats[idx]
        if idx == 3:
            labels[seat] = "UTG"
        elif idx == count - 1:
            labels[seat] = "CO"
        elif idx == 4:
            labels[seat] = "UTG+1"
        else:
            labels[seat] = f"MP{idx - 4 + 1}"
    return labels


def set_turn_seat(room: Room, seat: Optional[int]) -> None:
    room.turn_seat = seat
    room.turn_token += 1
    if seat is not None and room.turn_timeout > 0:
        room.turn_deadline = time.time() + room.turn_timeout
    else:
        room.turn_deadline = None

    if seat is not None and room.game_active:
        turn_player = get_player_by_seat(room, seat)
        if turn_player and turn_player.is_bot and turn_player.id in room.pending_to_act:
            token = room.turn_token
            socketio.start_background_task(run_bot_turn, room.code, room.hand_number, turn_player.id, token)


def update_waiting_turn_status(room: Room) -> None:
    if not room.game_active or room.turn_seat is None:
        return
    turn_player = get_player_by_seat(room, room.turn_seat)
    if turn_player is None:
        return
    position_labels = assign_position_labels(room)
    position = position_labels.get(turn_player.seat, f"座位{turn_player.seat + 1}")
    room.status_message = f"轮到 {position} · {turn_player.name} 行动"


def players_remaining(room: Room) -> List[Player]:
    return [player for player in room.players if player.in_hand and not player.folded]


def players_can_act(room: Room) -> List[Player]:
    return [
        player
        for player in room.players
        if player.in_hand and not player.folded and not player.all_in
    ]


def reset_for_waiting(room: Room) -> None:
    cleanup_pending_leavers(room)
    room.phase = "waiting"
    room.community_cards = []
    room.pot = 0
    room.current_bet = 0
    room.min_raise = room.big_blind
    room.betting_round_aggression = 0
    room.turn_seat = None
    room.turn_deadline = None
    room.pending_to_act.clear()
    room.fold_counter = 0
    room.hand_order_ids = []
    room.deck = []
    room.game_active = False
    room.reveal_all_hands = False
    room.runout_start_board_count = None
    room.runout_task_active = False

    for player in room.players:
        # Bots auto-rebuy if busted and stay ready for next hand
        if player.is_bot:
            if player.chips <= 0 and room.allow_rebuy:
                player.chips = room.starting_chips
                player.total_buyin += room.starting_chips
                player.rebuy_count += 1
            player.ready = player.chips > 0
        else:
            player.ready = False
        player.hand = []
        player.current_bet = 0
        player.folded = False
        player.all_in = False
        player.in_hand = False
        player.last_action = ""
        player.fold_order = None
        player.total_contribution = 0
        reset_player_status(player)


def post_bet(room: Room, player: Player, amount: int) -> int:
    chips_to_post = min(amount, player.chips)
    player.chips -= chips_to_post
    player.current_bet += chips_to_post
    player.total_contribution += chips_to_post
    room.pot += chips_to_post
    if player.chips == 0:
        player.all_in = True
    return chips_to_post


def find_next_pending_seat(room: Room, from_seat: int) -> Optional[int]:
    pending_players = [
        player
        for player in room.players
        if player.id in room.pending_to_act and player.in_hand and not player.folded and not player.all_in
    ]
    if not pending_players:
        return None
    return next_seat_from([player.seat for player in pending_players], from_seat)


def choose_dealer_seat(room: Room, eligible: List[Player]) -> Optional[int]:
    eligible_seats = [player.seat for player in eligible]
    if not eligible_seats:
        return None
    if room.hand_number == 0:
        host = get_player(room, room.host_id)
        if host and host.chips > 0:
            return host.seat
        return sorted(eligible_seats)[0]
    if room.dealer_seat is None:
        return sorted(eligible_seats)[0]
    return next_seat_from(eligible_seats, room.dealer_seat)


def setup_new_hand(room: Room) -> bool:
    eligible = eligible_players_for_hand(room)
    if len(eligible) < 2:
        room.status_message = "有效玩家不足 2 人（需要筹码 > 0，可点击补码）"
        for player in room.players:
            if not player.is_bot:
                player.ready = False
        return False

    room.last_showdown = {}
    room.last_result = ""
    room.last_community_cards = []
    room.last_player_cards = {}
    room.last_winner_ids.clear()
    room.last_folded_ids.clear()
    room.last_hand_names = {}
    room.last_winning_cards = []
    room.last_side_pot_summary = []
    room.last_hand_had_showdown = False
    room.last_pot_won = 0
    room.remaining_deck_for_rabbit = []
    room.rabbit_cards = []
    room.last_display_order_ids = []

    for player in room.players:
        player.hand = []
        player.current_bet = 0
        player.folded = False
        player.all_in = False
        player.in_hand = player.chips > 0
        player.last_action = ""
        player.fold_order = None
        player.ready = False
        player.total_contribution = 0
        player.pending_leave = False
        player.revealed_hand = False
        if player.in_hand:
            player.hands_played += 1
        reset_player_status(player)

    dealer_seat = choose_dealer_seat(room, eligible)
    if dealer_seat is None:
        room.status_message = "无法分配庄家位置"
        return False

    room.dealer_seat = dealer_seat
    room.hand_number += 1
    room.phase = "preflop"
    room.community_cards = []
    room.pot = 0
    room.current_bet = 0
    room.min_raise = room.big_blind
    room.betting_round_aggression = 0
    room.game_active = True
    room.pending_to_act.clear()
    room.fold_counter = 0
    room.hand_order_ids = []
    room.deck = build_deck()
    room.reveal_all_hands = False
    room.runout_start_board_count = None
    room.runout_task_active = False
    random.shuffle(room.deck)

    hand_seats = sort_seats_clockwise([player.seat for player in eligible], dealer_seat)

    for _ in range(2):
        for seat in hand_seats:
            player = get_player_by_seat(room, seat)
            if player is not None:
                player.hand.append(room.deck.pop())

    if len(hand_seats) == 2:
        sb_seat, bb_seat = hand_seats[0], hand_seats[1]
    else:
        sb_seat, bb_seat = hand_seats[1], hand_seats[2]

    sb_player = get_player_by_seat(room, sb_seat)
    bb_player = get_player_by_seat(room, bb_seat)

    small_blind = max(1, room.big_blind // 2)
    if sb_player:
        posted_sb = post_bet(room, sb_player, small_blind)
        sb_player.last_action = f"小盲 {posted_sb}"
        set_player_status(sb_player, "ALL-IN" if sb_player.all_in else f"小盲 {posted_sb}", "all-in" if sb_player.all_in else "neutral")
    if bb_player:
        posted_bb = post_bet(room, bb_player, room.big_blind)
        bb_player.last_action = f"大盲 {posted_bb}"
        set_player_status(bb_player, "ALL-IN" if bb_player.all_in else f"大盲 {posted_bb}", "all-in" if bb_player.all_in else "neutral")

    room.current_bet = max(
        sb_player.current_bet if sb_player else 0,
        bb_player.current_bet if bb_player else 0,
    )
    room.betting_round_aggression = 1 if room.current_bet > 0 else 0

    append_log(room, f"━━ 第 #{room.hand_number} 局开始（盲注 {small_blind}/{room.big_blind}）━━", "hand")

    actable_ids = {
        player.id
        for player in room.players
        if player.in_hand and not player.folded and not player.all_in
    }
    room.pending_to_act = set(actable_ids)

    first_actor_seat = hand_seats[0] if len(hand_seats) == 2 else next_seat_from(hand_seats, bb_seat)
    if first_actor_seat is None:
        room.status_message = "无法确定首位行动玩家"
        return False

    first_actor = get_player_by_seat(room, first_actor_seat)
    if first_actor is None or first_actor.id not in room.pending_to_act:
        first_actor_seat = find_next_pending_seat(room, first_actor_seat)

    if first_actor_seat is not None:
        display_order_seats = sort_seats_clockwise(hand_seats, first_actor_seat)
        if dealer_seat in display_order_seats and (len(display_order_seats) <= 3 or first_actor_seat != dealer_seat):
            display_order_seats = [seat for seat in display_order_seats if seat != dealer_seat] + [dealer_seat]
        room.hand_order_ids = build_hand_order_ids(room, display_order_seats)

    set_turn_seat(room, first_actor_seat)
    auto_progress_if_needed(room)
    if room.game_active:
        update_waiting_turn_status(room)
    return True


def can_start_hand(room: Room) -> bool:
    visible_players = active_players(room)
    if room.game_active:
        return False
    if len(visible_players) < 2:
        return False
    # Players with 0 chips shouldn't block start if >=2 eligible players are ready,
    # or require all eligible players to be ready.
    eligible = eligible_players_for_hand(room)
    if len(eligible) < 2:
        return False
    if not all(player.ready for player in eligible):
        return False
    # Ensure at least one human player is ready (bots are auto-ready)
    humans = [p for p in eligible if not p.is_bot]
    if humans and not all(p.ready for p in humans):
        return False
    return True


def evaluate_5(cards: List[Tuple[int, str]]) -> Tuple[Tuple[int, ...], str]:
    ranks = sorted([card[0] for card in cards], reverse=True)
    suits = [card[1] for card in cards]

    count_by_rank: Dict[int, int] = {}
    for rank in ranks:
        count_by_rank[rank] = count_by_rank.get(rank, 0) + 1

    groups = sorted(
        [(count, rank) for rank, count in count_by_rank.items()],
        key=lambda item: (item[0], item[1]),
        reverse=True,
    )

    is_flush = len(set(suits)) == 1
    unique_ranks = sorted(set(ranks), reverse=True)
    is_straight = False
    straight_high = 0
    if len(unique_ranks) == 5:
        if unique_ranks[0] - unique_ranks[4] == 4:
            is_straight = True
            straight_high = unique_ranks[0]
        elif unique_ranks == [14, 5, 4, 3, 2]:
            is_straight = True
            straight_high = 5

    if is_flush and is_straight:
        if straight_high == 14:
            return (8, straight_high), "royal-flush"
        return (8, straight_high), "straight-flush"

    if groups[0][0] == 4:
        return (7, groups[0][1], groups[1][1]), "four-of-a-kind"

    if groups[0][0] == 3 and groups[1][0] == 2:
        return (6, groups[0][1], groups[1][1]), "full-house"

    if is_flush:
        return (5, *ranks), "flush"

    if is_straight:
        return (4, straight_high), "straight"

    if groups[0][0] == 3:
        three_rank = groups[0][1]
        kickers = sorted([rank for rank in ranks if rank != three_rank], reverse=True)
        return (3, three_rank, *kickers), "three-of-a-kind"

    if groups[0][0] == 2 and groups[1][0] == 2:
        high_pair = max(groups[0][1], groups[1][1])
        low_pair = min(groups[0][1], groups[1][1])
        kicker = [rank for rank in ranks if rank != high_pair and rank != low_pair][0]
        return (2, high_pair, low_pair, kicker), "two-pair"

    if groups[0][0] == 2:
        pair_rank = groups[0][1]
        kickers = sorted([rank for rank in ranks if rank != pair_rank], reverse=True)
        return (1, pair_rank, *kickers), "one-pair"

    return (0, *ranks), "high-card"


def evaluate_7_detailed(cards: List[Tuple[int, str]]) -> Tuple[Tuple[int, ...], str, List[Tuple[int, str]]]:
    best_rank: Optional[Tuple[int, ...]] = None
    best_name = "high-card"
    best_combo: List[Tuple[int, str]] = []

    if len(cards) < 5:
        return (0,), "high-card", list(cards)

    for combo in itertools.combinations(cards, 5):
        combo_list = list(combo)
        rank, name = evaluate_5(combo_list)
        if best_rank is None or rank > best_rank:
            best_rank = rank
            best_name = name
            best_combo = combo_list

    return best_rank or (0,), best_name, best_combo


def evaluate_7(cards: List[Tuple[int, str]]) -> Tuple[Tuple[int, ...], str]:
    rank, name, _ = evaluate_7_detailed(cards)
    return rank, name


def describe_live_hand(hole: List[Tuple[int, str]], community: List[Tuple[int, str]]) -> str:
    if len(hole) < 2:
        return ""
    if len(community) < 3:
        r1, s1 = hole[0]
        r2, s2 = hole[1]
        hi, lo = max(r1, r2), min(r1, r2)
        if r1 == r2:
            return f"口袋对子 {rank_label(r1)}{rank_label(r2)}"
        suited = "同花" if s1 == s2 else ""
        conn = "连张" if (hi - lo == 1 or (hi == 14 and lo == 2)) else ""
        tag = f"{suited}{conn}"
        if tag:
            return f"{tag} {rank_label(hi)}{rank_label(lo)}"
        return f"高牌 {rank_label(hi)}{rank_label(lo)}"

    rank_val, name, _ = evaluate_7_detailed(hole + community)
    zh = HAND_RANK_ZH.get(name, name)
    if name == "one-pair" and len(rank_val) >= 2:
        return f"一对 {rank_label(rank_val[1])}"
    if name == "two-pair" and len(rank_val) >= 3:
        return f"两对 {rank_label(rank_val[1])}&{rank_label(rank_val[2])}"
    if name == "three-of-a-kind" and len(rank_val) >= 2:
        return f"三条 {rank_label(rank_val[1])}"
    if name == "full-house" and len(rank_val) >= 3:
        return f"葫芦 {rank_label(rank_val[1])}带{rank_label(rank_val[2])}"
    if name == "four-of-a-kind" and len(rank_val) >= 2:
        return f"四条 {rank_label(rank_val[1])}"
    return zh


def end_hand(
    room: Room,
    result_text: str,
    reveal_cards: Optional[Dict[str, List[Tuple[int, str]]]] = None,
    winner_ids: Optional[Set[str]] = None,
    had_showdown: bool = False,
    hand_names: Optional[Dict[str, str]] = None,
    winning_cards: Optional[List[str]] = None,
    side_pot_summary: Optional[List[Dict]] = None,
    pot_won: int = 0,
) -> None:
    snapshot_cards = reveal_cards if reveal_cards is not None else {}

    room.last_result = result_text
    room.last_showdown = dict(snapshot_cards)
    room.last_player_cards = dict(snapshot_cards)
    room.last_community_cards = list(room.community_cards)
    room.last_winner_ids = set(winner_ids or set())
    room.last_folded_ids = {
        player.id for player in room.players if player.in_hand and player.folded
    }
    room.last_hand_names = dict(hand_names or {})
    room.last_winning_cards = list(winning_cards or [])
    room.last_side_pot_summary = list(side_pot_summary or [])
    room.last_hand_had_showdown = had_showdown
    room.last_pot_won = pot_won
    # Save remaining deck cards for Rabbit Hunt if hand ended before river
    if len(room.community_cards) < 5:
        room.remaining_deck_for_rabbit = list(room.deck)
    else:
        room.remaining_deck_for_rabbit = []
    room.rabbit_cards = []
    room.last_display_order_ids = [player.id for player in build_players_order(room)]

    for wid in room.last_winner_ids:
        wp = get_player(room, wid)
        if wp:
            wp.hands_won += 1
            if pot_won > wp.biggest_pot:
                wp.biggest_pot = pot_won

    append_log(room, f"🏆 {result_text}", "win")

    # Save each player's private hand snapshot so they can optionally "Show Hand" after non-showdown win
    for p in room.players:
        if p.in_hand and p.hand and p.id not in room.last_player_cards:
            # Keep privately in a hidden map via player.last_action? Better: store only revealed ones in last_showdown,
            # and keep all in_hand hands in last_player_cards (filtered per viewer in serializer!)
            room.last_player_cards[p.id] = list(p.hand)

    reset_for_waiting(room)
    room.status_message = "本局结束，点击准备开始下一局"


def settle_if_single_player_left(room: Room) -> bool:
    remaining = players_remaining(room)
    if len(remaining) != 1:
        return False

    winner = remaining[0]
    pot_value = room.pot
    winner.chips += room.pot
    room.pot = 0
    result = f"其余玩家已弃牌，{winner.name} 赢得底池 {pot_value}"
    # No showdown -> don't expose unshown cards automatically; winner can click "亮牌"
    end_hand(
        room,
        result,
        reveal_cards={},
        winner_ids={winner.id},
        had_showdown=False,
        pot_won=pot_value,
    )
    return True


def run_showdown(room: Room) -> None:
    contenders = players_remaining(room)
    if not contenders:
        end_hand(room, "本局结束", had_showdown=False)
        return

    evaluated = []
    reveal_cards: Dict[str, List[Tuple[int, str]]] = {
        player.id: list(player.hand)
        for player in contenders
        if player.hand
    }
    hand_names: Dict[str, str] = {}
    best_5_by_player: Dict[str, List[Tuple[int, str]]] = {}

    for player in contenders:
        rank_value, hand_name, best_5 = evaluate_7_detailed(player.hand + room.community_cards)
        evaluated.append((rank_value, hand_name, player))
        hand_names[player.id] = HAND_RANK_ZH.get(hand_name, hand_name)
        best_5_by_player[player.id] = best_5

    rank_by_player = {item[2].id: item[0] for item in evaluated}
    contributors = [player for player in room.players if player.total_contribution > 0]
    levels = sorted({player.total_contribution for player in contributors if player.total_contribution > 0})

    pot_slices: List[Tuple[int, List[Player]]] = []
    prev_level = 0
    for level in levels:
        involved = [player for player in contributors if player.total_contribution >= level]
        amount = (level - prev_level) * len(involved)
        eligible = [player for player in contenders if player.total_contribution >= level]
        if amount > 0 and eligible:
            pot_slices.append((amount, eligible))
        prev_level = level

    order_index = {pid: idx for idx, pid in enumerate(room.hand_order_ids)}
    all_winner_ids: Set[str] = set()
    main_pot_winner_ids: Set[str] = set()
    side_pot_summary: List[Dict] = []
    summary_parts: List[str] = []
    total_pot_distributed = 0

    for pot_idx, (amount, eligible) in enumerate(pot_slices):
        total_pot_distributed += amount
        best_rank = max(rank_by_player[player.id] for player in eligible)
        winners = [player for player in eligible if rank_by_player[player.id] == best_rank]
        winners = sorted(winners, key=lambda item: order_index.get(item.id, item.seat))

        split = amount // len(winners)
        remainder = amount % len(winners)

        winner_names = []
        for idx, winner in enumerate(winners):
            gain = split + (1 if idx < remainder else 0)
            winner.chips += gain
            all_winner_ids.add(winner.id)
            winner_names.append(winner.name)

        pot_label = "主池" if pot_idx == 0 else f"边池{pot_idx}"
        win_hand_zh = hand_names.get(winners[0].id, "")
        side_pot_summary.append({
            "label": pot_label,
            "amount": amount,
            "winners": winner_names,
            "hand": win_hand_zh,
        })
        if len(winner_names) == 1:
            summary_parts.append(f"{pot_label} {amount}：{winner_names[0]}（{win_hand_zh}）")
        else:
            summary_parts.append(f"{pot_label} {amount}：{'、'.join(winner_names)}平分（{win_hand_zh}）")

        if pot_idx == 0:
            main_pot_winner_ids = {winner.id for winner in winners}

    room.pot = 0

    winning_card_files: List[str] = []
    seen_wc: Set[str] = set()
    for wid in main_pot_winner_ids:
        for c in best_5_by_player.get(wid, []):
            fn = card_to_filename(c)
            if fn not in seen_wc:
                seen_wc.add(fn)
                winning_card_files.append(fn)

    result = "摊牌结算 · " + " ｜ ".join(summary_parts) if summary_parts else "摊牌结束，底池 0"

    end_hand(
        room,
        result,
        reveal_cards=reveal_cards,
        winner_ids=all_winner_ids or main_pot_winner_ids,
        had_showdown=True,
        hand_names=hand_names,
        winning_cards=winning_card_files,
        side_pot_summary=side_pot_summary,
        pot_won=total_pot_distributed,
    )


def deal_next_board_street(room: Room) -> bool:
    for player in room.players:
        if not player.in_hand:
            continue
        player.current_bet = 0
        player.last_action = ""
        reset_player_status(player)

    room.current_bet = 0
    room.min_raise = room.big_blind
    room.betting_round_aggression = 0

    if room.phase == "preflop":
        dealt = [room.deck.pop(), room.deck.pop(), room.deck.pop()]
        room.community_cards.extend(dealt)
        room.phase = "flop"
        append_log(room, f"🃏 翻牌 Flop：{' '.join(card_to_short_text(c) for c in dealt)}", "street")
        return True

    if room.phase == "flop":
        card = room.deck.pop()
        room.community_cards.append(card)
        room.phase = "turn"
        append_log(room, f"🃏 转牌 Turn：{card_to_short_text(card)}", "street")
        return True

    if room.phase == "turn":
        card = room.deck.pop()
        room.community_cards.append(card)
        room.phase = "river"
        append_log(room, f"🃏 河牌 River：{card_to_short_text(card)}", "street")
        return True

    return False


def advance_phase(room: Room) -> None:
    if not deal_next_board_street(room):
        run_showdown(room)
        return

    room.pending_to_act = {
        player.id
        for player in room.players
        if player.in_hand and not player.folded and not player.all_in
    }

    if not room.pending_to_act:
        auto_progress_if_needed(room)
        return

    in_hand_seats = [player.seat for player in room.players if player.in_hand]
    first_actor_seat = next_seat_from(in_hand_seats, room.dealer_seat if room.dealer_seat is not None else -1)

    if first_actor_seat is None:
        auto_progress_if_needed(room)
        return

    first_actor = get_player_by_seat(room, first_actor_seat)
    if first_actor is None or first_actor.id not in room.pending_to_act:
        first_actor_seat = find_next_pending_seat(room, first_actor_seat)

    set_turn_seat(room, first_actor_seat)
    update_waiting_turn_status(room)


def start_all_in_runout_if_needed(room: Room) -> bool:
    if not room.game_active:
        return False
    if room.runout_task_active:
        return True
    if room.phase not in {"preflop", "flop", "turn"}:
        return False
    if len(players_remaining(room)) < 2:
        return False
    if players_can_act(room):
        return False

    room.pending_to_act.clear()
    set_turn_seat(room, None)
    room.reveal_all_hands = True
    room.runout_start_board_count = len(room.community_cards)
    room.runout_task_active = True
    room.status_message = "🔥 ALL-IN 跑马！亮牌发完公共牌..."
    append_log(room, "🔥 全员 ALL-IN 跑马，亮出底牌！", "allin")

    socketio.start_background_task(run_all_in_runout, room.code, room.hand_number)
    return True


def run_all_in_runout(room_code: str, hand_number: int) -> None:
    socketio.sleep(ALL_IN_RUNOUT_DELAY_SECONDS)
    while True:
        with state_lock:
            room = rooms.get(room_code)
            if room is None or not room.game_active or room.hand_number != hand_number:
                return
            if not room.runout_task_active:
                return
            if room.phase == "river":
                room.runout_task_active = False
                run_showdown(room)
                if room.code in rooms:
                    broadcast_room_state(room)
                return
            dealt = deal_next_board_street(room)
            if not dealt:
                room.runout_task_active = False
                run_showdown(room)
                if room.code in rooms:
                    broadcast_room_state(room)
                return
            room.pending_to_act.clear()
            set_turn_seat(room, None)
            broadcast_room_state(room)
        socketio.sleep(ALL_IN_RUNOUT_DELAY_SECONDS)


def auto_progress_if_needed(room: Room) -> None:
    while room.game_active:
        if settle_if_single_player_left(room):
            return
        if start_all_in_runout_if_needed(room):
            return
        actable = players_can_act(room)
        if room.pending_to_act and actable:
            return
        if room.phase == "river":
            run_showdown(room)
            return
        advance_phase(room)


# ---------------- AI Bot Decision Engine ----------------

def _preflop_strength(hand: List[Tuple[int, str]]) -> float:
    if len(hand) < 2:
        return 0.3
    r1, s1 = hand[0]
    r2, s2 = hand[1]
    hi, lo = max(r1, r2), min(r1, r2)
    suited = s1 == s2
    gap = hi - lo
    score = 0.0
    if r1 == r2:
        score = 0.58 + (hi / 14.0) * 0.40
    else:
        score = ((hi + lo) / 28.0) * 0.55
        if hi == 14:
            score += 0.14
        elif hi >= 12:
            score += 0.07
        if suited:
            score += 0.08
        if gap <= 2:
            score += 0.06
        elif gap >= 5:
            score -= 0.07
    return max(0.05, min(0.98, score))


def _postflop_strength(hand: List[Tuple[int, str]], board: List[Tuple[int, str]]) -> float:
    rank_val, _ = evaluate_7(hand + board)
    cat = rank_val[0]
    base_map = {
        0: 0.22,
        1: 0.48,
        2: 0.72,
        3: 0.80,
        4: 0.86,
        5: 0.90,
        6: 0.95,
        7: 0.98,
        8: 0.99,
    }
    base = base_map.get(cat, 0.25)
    if cat == 1 and len(rank_val) >= 2:
        top_board = max((c[0] for c in board), default=10)
        if rank_val[1] >= top_board:
            base += 0.14
        else:
            base += (rank_val[1] / 14.0) * 0.08
    return min(0.99, base)


def decide_bot_action(room: Room, bot: Player) -> Tuple[str, Optional[int]]:
    to_call = max(0, room.current_bet - bot.current_bet)
    max_target = bot.current_bet + bot.chips
    min_target = room.current_bet + room.min_raise

    if len(room.community_cards) < 3:
        strength = _preflop_strength(bot.hand)
    else:
        strength = _postflop_strength(bot.hand, room.community_cards)

    # Style tuning
    style = bot.bot_style or "shark"
    aggression = {"nit": -0.08, "pro": 0.02, "shark": 0.06, "maniac": 0.16}.get(style, 0.0)
    bluff_prob = {"nit": 0.04, "pro": 0.12, "shark": 0.18, "maniac": 0.30}.get(style, 0.12)

    effective = strength + aggression + random.uniform(-0.08, 0.08)
    pot_odds = to_call / max(1, room.pot + to_call)

    can_raise = max_target > room.current_bet and bot.chips > to_call

    # Strong hand -> raise / bet
    if effective > 0.74 and can_raise and random.random() < 0.75:
        if effective > 0.90 and random.random() < 0.32:
            return "raise", max_target
        pot_bump = int(room.pot * random.choice([0.5, 0.66, 0.85]))
        desired = max(min_target, room.current_bet + max(room.big_blind, pot_bump))
        desired = min(max_target, (desired // max(1, room.big_blind)) * max(1, room.big_blind))
        if desired < min_target:
            desired = min(max_target, min_target)
        if desired > room.current_bet:
            return "raise", desired

    # Free check or probe bet
    if to_call == 0:
        if can_raise and (effective > 0.60 or random.random() < bluff_prob):
            bet_size = max(room.big_blind, int(room.pot * random.choice([0.33, 0.5])))
            target = min(max_target, max(min_target, bet_size))
            if target > room.current_bet:
                return "raise", target
        return "check", None

    # Facing a bet
    if effective > pot_odds + 0.14:
        if can_raise and random.random() < bluff_prob * 0.5:
            target = min(max_target, max(min_target, room.current_bet + room.big_blind * 2))
            if target > room.current_bet:
                return "raise", target
        return "call", None

    # Occasional bluff call on small bets
    if to_call <= room.big_blind and effective > 0.30:
        return "call", None

    return "fold", None


def run_bot_turn(room_code: str, hand_number: int, bot_id: str, token: int) -> None:
    delay = random.uniform(0.75, 1.55)
    socketio.sleep(delay)
    with state_lock:
        room = rooms.get(room_code)
        if not room or not room.game_active or room.hand_number != hand_number or room.turn_token != token:
            return
        bot = get_player(room, bot_id)
        if not bot or not bot.is_bot or room.turn_seat != bot.seat or bot.id not in room.pending_to_act:
            return
        action, amount = decide_bot_action(room, bot)
        err = handle_player_action(room, bot, action, amount)
        if err:
            to_call = max(0, room.current_bet - bot.current_bet)
            handle_player_action(room, bot, "check" if to_call == 0 else "fold", None)
        if room.code in rooms:
            broadcast_room_state(room)
            # Occasional fun bot emote on all-in
            if action == "raise" and bot.all_in:
                socketio.emit("table_emote", {
                    "player_id": bot.id,
                    "player_name": bot.name,
                    "emote": "🔥",
                    "label": "All-in 不服来战!",
                }, room=room.code)


def handle_player_action(room: Room, player: Player, action: str, amount: Optional[int]) -> Optional[str]:
    if not room.game_active:
        return "牌局未开始"
    if room.turn_seat != player.seat:
        return "还没轮到你行动"
    if player.id not in room.pending_to_act:
        return "当前无需行动"
    if player.folded or player.all_in or not player.in_hand:
        return "当前无法行动"

    to_call = max(0, room.current_bet - player.current_bet)

    if action == "fold":
        player.folded = True
        room.fold_counter += 1
        player.fold_order = room.fold_counter
        player.last_action = "fold"
        set_player_status(player, "弃牌", "neutral")
        room.pending_to_act.discard(player.id)
        append_log(room, f"{player.name} 弃牌", "fold")

    elif action == "check":
        if to_call != 0:
            return "当前有下注，不能过牌"
        player.last_action = "check"
        set_player_status(player, "过牌", "blue")
        room.pending_to_act.discard(player.id)
        append_log(room, f"{player.name} 过牌", "check")

    elif action == "call":
        if to_call == 0:
            player.last_action = "check"
            set_player_status(player, "过牌", "blue")
            room.pending_to_act.discard(player.id)
            append_log(room, f"{player.name} 过牌", "check")
        else:
            posted = post_bet(room, player, to_call)
            if player.all_in:
                player.last_action = f"all-in {posted}"
                set_player_status(player, "ALL-IN", "all-in")
                append_log(room, f"🔥 {player.name} 全下跟注 {posted}", "allin")
            else:
                player.last_action = f"call {posted}"
                set_player_status(player, f"跟注 {posted}", "amber")
                append_log(room, f"{player.name} 跟注 {posted}", "call")
            room.pending_to_act.discard(player.id)

    elif action == "raise":
        if amount is None:
            return "请输入加注金额"

        max_target = player.current_bet + player.chips
        if max_target <= room.current_bet:
            return "筹码不足，无法加注"
        if amount <= room.current_bet:
            return "加注目标必须大于当前下注"
        if amount > max_target:
            return "加注额超过拥有筹码"

        previous_current_bet = room.current_bet
        previous_min_raise = room.min_raise
        min_target = room.current_bet + room.min_raise

        is_all_in_target = amount == max_target
        if amount < min_target and not is_all_in_target:
            return f"最小需加注到 {min_target}"

        post_amount = amount - player.current_bet
        post_bet(room, player, post_amount)

        room.current_bet = amount
        raise_size = amount - previous_current_bet
        is_full_raise = raise_size >= previous_min_raise
        is_open_bet = previous_current_bet == 0

        if player.all_in:
            player.last_action = f"all-in {amount}"
            set_player_status(player, "ALL-IN", "all-in")
            append_log(room, f"🔥 {player.name} ALL-IN 到 {amount}！", "allin")
        elif is_open_bet:
            player.last_action = f"bet {amount}"
            set_player_status(player, f"下注 {amount}", "orange")
            append_log(room, f"{player.name} 下注 {amount}", "raise")
        else:
            if room.betting_round_aggression <= 1:
                player.last_action = f"raise {amount}"
                set_player_status(player, f"加注 {amount}", "red")
                append_log(room, f"{player.name} 加注到 {amount}", "raise")
            else:
                bet_level = room.betting_round_aggression + 1
                player.last_action = f"{bet_level}-bet {amount}"
                set_player_status(player, f"{bet_level}-Bet {amount}", "deep-red")
                append_log(room, f"⚡ {player.name} {bet_level}-Bet 到 {amount}", "raise")

        if is_full_raise:
            room.min_raise = raise_size
            room.betting_round_aggression = 1 if is_open_bet else max(2, room.betting_round_aggression + 1)
            room.pending_to_act = {
                other.id
                for other in room.players
                if other.in_hand and not other.folded and not other.all_in and other.id != player.id
            }
        else:
            room.pending_to_act.discard(player.id)

    else:
        return "不支持的操作"

    if settle_if_single_player_left(room):
        return None

    if room.pending_to_act:
        next_seat = find_next_pending_seat(room, player.seat)
        set_turn_seat(room, next_seat)
    else:
        set_turn_seat(room, None)

    auto_progress_if_needed(room)

    if not room.game_active:
        return None

    update_waiting_turn_status(room)
    return None


def get_room_by_sid(sid: str) -> Tuple[Optional[Room], Optional[Player]]:
    for room in rooms.values():
        for player in room.players:
            if player.sid == sid:
                return room, player
    return None, None


def build_players_order(room: Room) -> List[Player]:
    visible_players = active_players(room)
    if not visible_players:
        return []
    return sorted(visible_players, key=lambda player: player.seat)


def serialize_room_state(room: Room, viewer_id: str) -> Dict:
    viewer = get_player(room, viewer_id)
    position_labels = assign_position_labels(room)
    ordered_players = build_players_order(room)

    board_cards = room.community_cards if room.game_active else room.last_community_cards
    visible_players = active_players(room)

    player_states = []
    for player in ordered_players:
        is_turn = room.game_active and room.turn_seat == player.seat and player.id in room.pending_to_act

        if room.game_active:
            if player.id == viewer_id:
                cards = [card_to_filename(card) for card in player.hand]
            elif room.reveal_all_hands and player.in_hand and not player.folded:
                cards = [card_to_filename(card) for card in player.hand]
            elif player.in_hand and not player.folded:
                cards = ["hidden", "hidden"]
            else:
                cards = []
        else:
            # Showdown cards, explicitly revealed cards, or viewer's own cards
            if player.id in room.last_showdown or player.revealed_hand or player.id == viewer_id:
                cards = [card_to_filename(card) for card in room.last_player_cards.get(player.id, [])]
            else:
                cards = []

        is_winner = (not room.game_active) and (player.id in room.last_winner_ids)
        result_dim = (not room.game_active) and (player.id in room.last_folded_ids)

        if room.game_active:
            status_label = player.action_label or ("弃牌" if player.folded else ("ALL-IN" if player.all_in else "等待中"))
            status_tone = player.action_tone or ("all-in" if player.all_in else "neutral")
        else:
            if player.ready:
                status_label = "已准备"
                status_tone = "ready"
            elif player.is_bot or player.connected:
                status_label = "等待准备"
                status_tone = "neutral"
            else:
                status_label = "离线"
                status_tone = "neutral"

        if room.game_active and is_turn and not player.folded and not player.all_in:
            status_label = "思考中"
            status_tone = "option"

        net_profit = player.chips - player.total_buyin

        player_states.append({
            "id": player.id,
            "name": player.name,
            "avatar": player.avatar,
            "avatar_color": player.avatar_color,
            "seat": player.seat,
            "is_bot": player.is_bot,
            "bot_style": player.bot_style,
            "chips": player.chips,
            "current_bet": player.current_bet,
            "ready": player.ready,
            "folded": player.folded,
            "all_in": player.all_in,
            "in_hand": player.in_hand,
            "connected": True if player.is_bot else player.connected,
            "is_self": player.id == viewer_id,
            "is_host": player.id == room.host_id,
            "is_dealer": room.dealer_seat == player.seat and (room.game_active or room.hand_number > 0),
            "position": position_labels.get(player.seat, ""),
            "last_action": player.last_action,
            "status_label": status_label,
            "status_tone": status_tone,
            "cards": cards,
            "hand_rank_zh": room.last_hand_names.get(player.id, "") if not room.game_active else "",
            "is_turn": is_turn,
            "is_winner": is_winner,
            "result_dim": result_dim,
            "revealed_hand": player.revealed_hand,
            "voice_joined": player.voice_joined,
            "voice_muted": player.voice_muted,
            "voice_speaking": player.voice_speaking,
            "stats": {
                "total_buyin": player.total_buyin,
                "net_profit": net_profit,
                "hands_played": player.hands_played,
                "hands_won": player.hands_won,
                "biggest_pot": player.biggest_pot,
                "rebuy_count": player.rebuy_count,
            },
        })

    can_act = False
    required_call = 0
    min_raise_to = 0
    max_raise_to = 0
    call_is_all_in = False
    call_amount = 0
    my_hand_strength = ""

    if viewer and room.game_active:
        required_call = max(0, room.current_bet - viewer.current_bet)
        min_raise_to = room.current_bet + room.min_raise
        max_raise_to = viewer.current_bet + viewer.chips
        can_act = room.turn_seat == viewer.seat and viewer.id in room.pending_to_act
        if required_call > 0 and viewer.chips <= required_call:
            call_is_all_in = True
            call_amount = viewer.chips
        else:
            call_amount = required_call
        if viewer.in_hand and not viewer.folded and viewer.hand:
            my_hand_strength = describe_live_hand(viewer.hand, room.community_cards)
    elif viewer and not room.game_active and viewer.id in room.last_player_cards:
        my_hand_strength = describe_live_hand(room.last_player_cards[viewer.id], room.last_community_cards)

    can_show_hand = (
        (not room.game_active)
        and (viewer is not None)
        and (viewer.id in room.last_player_cards)
        and (viewer.id not in room.last_showdown)
        and (not viewer.revealed_hand)
    )

    can_rabbit_hunt = (
        (not room.game_active)
        and room.hand_number > 0
        and len(room.last_community_cards) < 5
        and len(room.remaining_deck_for_rabbit) >= (5 - len(room.last_community_cards))
        and not room.rabbit_cards
    )

    can_rebuy = (
        (not room.game_active)
        and room.allow_rebuy
        and (viewer is not None)
        and viewer.chips < room.starting_chips
    )

    turn_remaining = None
    if room.game_active and room.turn_deadline is not None:
        turn_remaining = max(0.0, room.turn_deadline - time.time())

    if room.game_active:
        status_message_view = room.status_message
    else:
        eligible_list = eligible_players_for_hand(room)
        ready_count = sum(1 for p in eligible_list if p.ready)
        total_count = len(visible_players)
        if total_count < 2:
            status_message_view = "等待更多玩家加入（也可点击右上角「+ AI 牌手」马上开局）"
        else:
            status_message_view = f"{ready_count}/{len(eligible_list)} 名玩家已准备"

    return {
        "room_code": room.code,
        "room_name": room.name,
        "host_id": room.host_id,
        "starting_chips": room.starting_chips,
        "big_blind": room.big_blind,
        "max_players": room.max_players,
        "is_public": room.is_public,
        "turn_timeout": room.turn_timeout,
        "turn_remaining": turn_remaining,
        "allow_rebuy": room.allow_rebuy,
        "player_count": len(visible_players),
        "hand_number": room.hand_number,
        "phase": room.phase,
        "game_active": room.game_active,
        "runout_start_board_count": room.runout_start_board_count if room.game_active else None,
        "community_cards": [card_to_filename(card) for card in board_cards],
        "rabbit_cards": [card_to_filename(card) for card in room.rabbit_cards] if not room.game_active else [],
        "winning_cards": room.last_winning_cards if not room.game_active else [],
        "side_pot_summary": room.last_side_pot_summary if not room.game_active else [],
        "last_pot_won": room.last_pot_won if not room.game_active else 0,
        "pot": room.pot,
        "current_bet": room.current_bet,
        "status_message": status_message_view,
        "last_result": room.last_result,
        "my_hand_strength": my_hand_strength,
        "action_log": room.action_log[-40:],
        "chat_history": room.chat_history[-40:],
        "players": player_states,
        "voice_peers": [
            {
                "id": p.id,
                "name": p.name,
                "muted": p.voice_muted,
                "speaking": p.voice_speaking,
                "mode": p.voice_mode,
            }
            for p in visible_players
            if p.voice_joined and p.connected and not p.is_bot
        ],
        "controls": {
            "can_leave": True,
            "can_ready": (not room.game_active) and (viewer is not None) and (viewer.chips > 0),
            "can_rebuy": can_rebuy,
            "can_show_hand": can_show_hand,
            "can_rabbit_hunt": can_rabbit_hunt,
            "can_act": can_act,
            "required_call": required_call,
            "call_amount": call_amount,
            "call_is_all_in": call_is_all_in,
            "min_raise_to": min_raise_to,
            "max_raise_to": max_raise_to,
            "viewer_is_host": viewer.id == room.host_id if viewer else False,
            "can_add_bot": (not room.game_active) and (viewer is not None) and (viewer.id == room.host_id) and (len(visible_players) < room.max_players),
        },
    }


def broadcast_room_state(room: Room) -> None:
    for player in room.players:
        if player.sid and not player.is_bot:
            socketio.emit("state_update", serialize_room_state(room, player.id), room=player.sid)


def bind_socket_to_player(room_code: str, player_id: str, sid: str) -> Tuple[bool, str]:
    code = (room_code or "").strip().upper()
    pid = (player_id or "").strip()
    if not code or not pid:
        return False, "缺少房间码或玩家ID"

    room = rooms.get(code)
    if room is None:
        return False, "房间不存在或已解散"

    player = get_player(room, pid)
    if player is None or player.pending_leave:
        return False, "玩家不在房间中"

    player.sid = sid
    player.connected = True
    player.disconnected_at = None
    join_room(code)
    if room.game_active:
        update_waiting_turn_status(room)
    else:
        room.status_message = f"{player.name} 已连接"
    broadcast_room_state(room)
    return True, ""


def _cleanup_player_voice(room: Room, player: Player) -> None:
    if player.voice_joined:
        player.voice_joined = False
        player.voice_muted = True
        player.voice_speaking = False
        socketio.emit("voice_peer_left", {"player_id": player.id, "player_name": player.name}, room=room.code)


# ---------------- HTTP Routes ----------------

@app.before_request
def _init_workers_hook():
    ensure_background_workers()


@app.route("/")
def index():
    return render_template(
        "index.html",
        base_path=get_base_path(),
        avatars=ALLOWED_AVATARS,
        avatar_colors=ALLOWED_AVATAR_COLORS,
    )


@app.route("/games")
def games_page():
    return render_template("games.html", base_path=get_base_path(), game_catalog=GAME_CATALOG)


@app.route("/room/<room_code>")
def game_page(room_code: str):
    code = room_code.strip().upper()
    player_id = request.args.get("player_id", "").strip()
    base_path = get_base_path()

    with state_lock:
        room = rooms.get(code)
        if room is None:
            return redirect(f"{base_path}/")
        player = get_player(room, player_id)
        if player is None or player.pending_leave:
            return redirect(f"{base_path}/?join={code}")

    return render_template(
        "game.html",
        room_code=code,
        player_id=player_id,
        base_path=base_path,
    )


@app.get("/api/health")
def health_api():
    with state_lock:
        return jsonify({
            "ok": True,
            "rooms": len(rooms),
            "async_mode": ASYNC_MODE,
        })


@app.get("/api/games/catalog")
def games_catalog_api():
    return jsonify({"ok": True, "games": GAME_CATALOG})


@app.post("/api/games/session")
def create_game_session_api():
    payload = request.get_json(silent=True) or {}
    try:
        session = create_session(
            payload.get("mode", "doudizhu"),
            host=(payload.get("host") or payload.get("username") or "玩家"),
            variant=payload.get("variant", "shanma"),
        )
    except (TypeError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "session": serialize_session(session)})


@app.get("/api/games/session/<session_id>")
def get_game_session_api(session_id: str):
    session = get_session(session_id)
    if session is None:
        return jsonify({"ok": False, "error": "游戏房间不存在或已过期"}), 404
    viewer = (request.args.get("player_id") or "p1").strip() or "p1"
    return jsonify({"ok": True, "session": serialize_session(session, viewer)})


@app.post("/api/games/session/<session_id>/join")
def join_game_session_api(session_id: str):
    session = get_session(session_id)
    if session is None:
        return jsonify({"ok": False, "error": "游戏房间不存在或已过期"}), 404
    payload = request.get_json(silent=True) or {}
    try:
        player = join_session(session, payload.get("name", "牌友"), payload.get("player_id", ""))
    except (TypeError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "player_id": player["id"], "session": serialize_session(session, player["id"])})


@app.post("/api/games/session/<session_id>/action")
def game_session_action_api(session_id: str):
    session = get_session(session_id)
    if session is None:
        return jsonify({"ok": False, "error": "游戏房间不存在或已过期"}), 404
    payload = request.get_json(silent=True) or {}
    player_id = (payload.get("player_id") or "p1").strip() or "p1"
    cards = payload.get("cards")
    if isinstance(cards, str):
        cards = [cards]
    try:
        state = apply_action(
            session,
            payload.get("action", ""),
            player_id=player_id,
            cards=cards if isinstance(cards, list) else None,
            card=payload.get("card", ""),
            color=payload.get("color", ""),
        )
    except (TypeError, ValueError, RuntimeError) as exc:
        return jsonify({"ok": False, "error": str(exc), "session": serialize_session(session, player_id)}), 400
    return jsonify({"ok": True, "session": state})


@app.get("/api/rooms")
def list_public_rooms():
    with state_lock:
        result = []
        for room in sorted(rooms.values(), key=lambda r: r.created_at, reverse=True):
            if not room.is_public:
                continue
            vis = active_players(room)
            host = get_player(room, room.host_id)
            voice_count = sum(1 for p in vis if p.voice_joined and p.connected and not p.is_bot)
            result.append({
                "room_code": room.code,
                "room_name": room.name or f"{host.name if host else '牌友'}的牌局",
                "host_name": host.name if host else "",
                "player_count": len(vis),
                "max_players": room.max_players,
                "starting_chips": room.starting_chips,
                "big_blind": room.big_blind,
                "game_active": room.game_active,
                "phase": room.phase,
                "voice_count": voice_count,
                "bot_count": sum(1 for p in vis if p.is_bot),
            })
        return jsonify({"ok": True, "rooms": result})


@app.post("/api/create_room")
def create_room():
    payload = request.get_json(silent=True) or {}
    username = (payload.get("username") or "").strip()
    player_id = (payload.get("player_id") or "").strip() or generate_player_id()
    avatar = _sanitize_avatar(payload.get("avatar"))
    avatar_color = _sanitize_color(payload.get("avatar_color"))
    room_name = (payload.get("room_name") or "").strip()[:24]
    is_public = bool(payload.get("is_public", True))
    allow_rebuy = bool(payload.get("allow_rebuy", True))

    try:
        starting_chips = int(payload.get("starting_chips", 2000))
        big_blind = int(payload.get("big_blind", 20))
        max_players = int(payload.get("max_players", 6))
        turn_timeout = int(payload.get("turn_timeout", DEFAULT_TURN_TIMEOUT))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "请输入有效的数字参数"}), 400

    if not username:
        return jsonify({"ok": False, "error": "请输入昵称"}), 400
    if len(username) > 20:
        return jsonify({"ok": False, "error": "昵称不能超过 20 个字符"}), 400
    if starting_chips <= 0 or starting_chips > 10_000_000:
        return jsonify({"ok": False, "error": "起始筹码需在 1 ~ 10,000,000 之间"}), 400
    if big_blind <= 0 or big_blind > starting_chips:
        return jsonify({"ok": False, "error": "大盲注必须大于 0 且不超过起始筹码"}), 400
    if max_players < 2 or max_players > 9:
        return jsonify({"ok": False, "error": "最大人数需在 2 ~ 9 之间"}), 400
    if turn_timeout not in {0, 15, 20, 30, 45, 60}:
        turn_timeout = DEFAULT_TURN_TIMEOUT

    with state_lock:
        room_code = generate_room_code()
        room = Room(
            code=room_code,
            host_id=player_id,
            starting_chips=starting_chips,
            big_blind=big_blind,
            max_players=max_players,
            name=room_name or f"{username}的德州牌桌",
            is_public=is_public,
            turn_timeout=turn_timeout,
            allow_rebuy=allow_rebuy,
            status_message="房间已创建，等待牌友加入",
        )
        room.players.append(
            Player(
                id=player_id,
                name=username,
                chips=starting_chips,
                total_buyin=starting_chips,
                seat=0,
                avatar=avatar,
                avatar_color=avatar_color,
                disconnected_at=time.time(),
            )
        )
        append_log(room, f"🎉 {username} 创建了牌桌（起始 {starting_chips}，盲注 {max(1, big_blind // 2)}/{big_blind}）", "system")
        rooms[room_code] = room

    return jsonify({"ok": True, "room_code": room_code, "player_id": player_id})


@app.post("/api/join_room")
def join_room_api():
    payload = request.get_json(silent=True) or {}
    room_code = (payload.get("room_code") or "").strip().upper()
    username = (payload.get("username") or "").strip()
    reconnect = bool(payload.get("reconnect"))
    player_id = (payload.get("player_id") or "").strip() or generate_player_id()
    avatar = _sanitize_avatar(payload.get("avatar"))
    avatar_color = _sanitize_color(payload.get("avatar_color"))

    if not room_code:
        return jsonify({"ok": False, "error": "请输入房间代码"}), 400
    if not username:
        return jsonify({"ok": False, "error": "请输入昵称"}), 400
    if len(username) > 20:
        return jsonify({"ok": False, "error": "昵称不能超过 20 个字符"}), 400

    with state_lock:
        room = rooms.get(room_code)
        if room is None:
            return jsonify({"ok": False, "error": "未找到该房间，请检查房间码"}), 400

        existing = get_player(room, player_id)
        if existing:
            if not existing.pending_leave:
                return jsonify({"ok": True, "room_code": room.code, "player_id": existing.id})

            existing.pending_leave = False
            existing.connected = False
            existing.sid = None
            existing.ready = False
            existing.in_hand = False
            existing.folded = False
            existing.last_action = ""
            existing.disconnected_at = time.time()
            if room.game_active:
                update_waiting_turn_status(room)
            else:
                room.status_message = f"{existing.name} 重返牌桌"
            return jsonify({"ok": True, "room_code": room.code, "player_id": existing.id, "rejoined": True})

        same_name_player = next(
            (player for player in active_players(room) if not player.is_bot and player.name.lower() == username.lower()),
            None,
        )
        if same_name_player is not None:
            if reconnect:
                return jsonify({
                    "ok": True,
                    "room_code": room.code,
                    "player_id": same_name_player.id,
                    "reconnected": True,
                })
            return jsonify({
                "ok": False,
                "error": f"房间内已有同名玩家「{same_name_player.name}」",
                "can_reconnect": True,
                "existing_player_id": same_name_player.id,
                "room_code": room.code,
            }), 409

        if len(active_players(room)) >= room.max_players:
            return jsonify({"ok": False, "error": "房间人数已满"}), 400

        new_player = Player(
            id=player_id,
            name=username,
            chips=room.starting_chips,
            total_buyin=room.starting_chips,
            seat=next_available_seat(room),
            avatar=avatar,
            avatar_color=avatar_color,
            disconnected_at=time.time(),
        )
        room.players.append(new_player)
        append_log(room, f"👋 {username} 加入了牌桌", "system")
        if room.game_active:
            update_waiting_turn_status(room)
        else:
            room.status_message = f"{username} 加入了牌桌"

    return jsonify({"ok": True, "room_code": room.code, "player_id": player_id})


@app.get("/api/room_state")
def room_state_api():
    room_code = (request.args.get("room_code") or "").strip().upper()
    player_id = (request.args.get("player_id") or "").strip()

    if not room_code or not player_id:
        return jsonify({"ok": False, "error": "缺少参数"}), 400

    with state_lock:
        room = rooms.get(room_code)
        if room is None:
            return jsonify({"ok": False, "error": "房间不存在"}), 400
        player = get_player(room, player_id)
        if player is None or player.pending_leave:
            return jsonify({"ok": False, "error": "玩家不在房间内"}), 400
        return jsonify({"ok": True, "state": serialize_room_state(room, player_id)})


# ---------------- Socket.IO Game Events ----------------

@socketio.on("connect")
def on_connect(auth=None):
    ensure_background_workers()
    room_code = (request.args.get("room_code") or "").strip().upper()
    player_id = (request.args.get("player_id") or "").strip()
    with state_lock:
        if room_code and player_id:
            ok, _ = bind_socket_to_player(room_code, player_id, request.sid)
            if not ok:
                return False
    return True


@socketio.on("attach_player")
def on_attach_player(data):
    payload = data or {}
    room_code = (payload.get("room_code") or payload.get("code") or "").strip().upper()
    player_id = (payload.get("player_id") or "").strip()
    with state_lock:
        ok, error = bind_socket_to_player(room_code, player_id, request.sid)
        if not ok:
            emit("action_error", {"message": error})
            return
        emit("attached", {"ok": True, "room_code": room_code, "player_id": player_id})


@socketio.on("disconnect")
def on_disconnect():
    if handle_hub_disconnect(request.sid, socketio):
        return
    with state_lock:
        room, player = get_room_by_sid(request.sid)
        if room is None or player is None:
            return
        _cleanup_player_voice(room, player)
        player.connected = False
        player.sid = None
        player.disconnected_at = time.time()
        if room.game_active:
            update_waiting_turn_status(room)
        else:
            room.status_message = f"{player.name} 暂时离线"
        broadcast_room_state(room)


@socketio.on("toggle_ready")
def on_toggle_ready(data):
    room_code = (data or {}).get("room_code", "").strip().upper()
    player_id = (data or {}).get("player_id", "").strip()
    with state_lock:
        room = rooms.get(room_code)
        if room is None:
            emit("action_error", {"message": "房间不存在"})
            return
        player = get_player(room, player_id)
        if player is None:
            emit("action_error", {"message": "玩家不存在"})
            return
        if room.game_active:
            emit("action_error", {"message": "牌局进行中无法切换准备状态"})
            return
        if player.chips <= 0:
            emit("action_error", {"message": "筹码为 0，请先点击「补码」再准备"})
            return

        player.ready = not player.ready
        # Keep bots ready
        for p in room.players:
            if p.is_bot and p.chips > 0:
                p.ready = True

        room.status_message = f"{player.name} {'已准备' if player.ready else '取消准备'}"
        if can_start_hand(room):
            setup_new_hand(room)
        broadcast_room_state(room)


@socketio.on("leave_room")
def on_leave_room(data):
    room_code = (data or {}).get("room_code", "").strip().upper()
    player_id = (data or {}).get("player_id", "").strip()
    with state_lock:
        room = rooms.get(room_code)
        if room is None:
            emit("action_error", {"message": "房间不存在"})
            return
        player = get_player(room, player_id)
        if player is None:
            emit("action_error", {"message": "玩家不存在"})
            return

        _cleanup_player_voice(room, player)
        leave_room(room_code)

        if room.game_active:
            player.connected = False
            player.sid = None
            player.disconnected_at = time.time()
            player.ready = False
            player.pending_leave = True

            if player.in_hand and not player.folded:
                player.folded = True
                room.fold_counter += 1
                player.fold_order = room.fold_counter
                set_player_status(player, "弃牌", "neutral")
                player.last_action = "left-fold"
                append_log(room, f"{player.name} 中途离开并弃牌", "fold")
            player.in_hand = False

            room.pending_to_act.discard(player.id)
            if room.turn_seat == player.seat:
                set_turn_seat(room, find_next_pending_seat(room, player.seat))

            emit("left_room", {"ok": True, "room_deleted": False})

            if settle_if_single_player_left(room):
                if room.code not in rooms:
                    return
            else:
                auto_progress_if_needed(room)
                if room.game_active:
                    update_waiting_turn_status(room)

            if room.players and room.host_id == player.id:
                candidates = [p for p in active_players(room) if not p.is_bot] or active_players(room)
                if candidates:
                    room.host_id = sorted(candidates, key=lambda x: x.seat)[0].id

            broadcast_room_state(room)
            return

        removed = remove_player_from_room(room, player_id, reseat=True)
        if removed is None:
            emit("action_error", {"message": "玩家不存在"})
            return

        remaining_humans = [p for p in room.players if not p.is_bot]
        if not room.players or not remaining_humans:
            rooms.pop(room.code, None)
            emit("left_room", {"ok": True, "room_deleted": True})
            return

        room.status_message = f"{removed.name} 离开了房间"
        append_log(room, f"👋 {removed.name} 离开了牌桌", "system")
        emit("left_room", {"ok": True, "room_deleted": False})
        broadcast_room_state(room)


@socketio.on("add_bot")
def on_add_bot(data):
    payload = data or {}
    room_code = (payload.get("room_code") or "").strip().upper()
    player_id = (payload.get("player_id") or "").strip()

    with state_lock:
        room = rooms.get(room_code)
        if not room:
            emit("action_error", {"message": "房间不存在"})
            return
        if room.game_active:
            emit("action_error", {"message": "牌局进行中无法添加 AI 牌手"})
            return
        if room.host_id != player_id:
            emit("action_error", {"message": "只有房主可以添加 AI 牌手"})
            return
        if len(active_players(room)) >= room.max_players:
            emit("action_error", {"message": "房间已满"})
            return

        existing_names = {p.name for p in room.players}
        profile = next((bp for bp in BOT_PROFILES if bp["name"] not in existing_names), None)
        if profile is None:
            idx = len([p for p in room.players if p.is_bot]) + 1
            profile = {"name": f"AI·牌手{idx}", "avatar": "🤖", "color": "#2b6cb0", "style": "shark"}

        bot = Player(
            id="BOT_" + "".join(random.choices(string.ascii_uppercase + string.digits, k=8)),
            name=profile["name"],
            chips=room.starting_chips,
            total_buyin=room.starting_chips,
            seat=next_available_seat(room),
            avatar=profile["avatar"],
            avatar_color=profile["color"],
            is_bot=True,
            bot_style=profile["style"],
            connected=True,
            ready=True,
        )
        room.players.append(bot)
        room.status_message = f"已加入 {bot.name}（自动准备）"
        append_log(room, f"🤖 {bot.name} 入座牌桌", "system")
        broadcast_room_state(room)


@socketio.on("rebuy_chips")
def on_rebuy_chips(data):
    payload = data or {}
    room_code = (payload.get("room_code") or "").strip().upper()
    player_id = (payload.get("player_id") or "").strip()

    with state_lock:
        room = rooms.get(room_code)
        if not room:
            emit("action_error", {"message": "房间不存在"})
            return
        if room.game_active:
            emit("action_error", {"message": "牌局结束后才能补码"})
            return
        if not room.allow_rebuy:
            emit("action_error", {"message": "当前房间未开启补码"})
            return
        player = get_player(room, player_id)
        if not player:
            emit("action_error", {"message": "玩家不存在"})
            return

        need = room.starting_chips - player.chips
        if need <= 0:
            emit("action_error", {"message": "你的筹码已达到或超过初始筹码"})
            return

        player.chips += need
        player.total_buyin += need
        player.rebuy_count += 1
        room.status_message = f"{player.name} 补充了 {need} 筹码"
        append_log(room, f"💰 {player.name} 补码 +{need}（当前 {player.chips}）", "system")
        broadcast_room_state(room)


@socketio.on("show_my_hand")
def on_show_my_hand(data):
    payload = data or {}
    room_code = (payload.get("room_code") or "").strip().upper()
    player_id = (payload.get("player_id") or "").strip()

    with state_lock:
        room = rooms.get(room_code)
        if not room or room.game_active:
            return
        player = get_player(room, player_id)
        if not player or player.id not in room.last_player_cards:
            return
        player.revealed_hand = True
        room.last_showdown[player.id] = list(room.last_player_cards[player.id])
        cards_txt = " ".join(card_to_short_text(c) for c in room.last_player_cards[player.id])
        append_log(room, f"👀 {player.name} 亮出了手牌：{cards_txt}", "system")
        broadcast_room_state(room)


@socketio.on("rabbit_hunt")
def on_rabbit_hunt(data):
    payload = data or {}
    room_code = (payload.get("room_code") or "").strip().upper()
    player_id = (payload.get("player_id") or "").strip()

    with state_lock:
        room = rooms.get(room_code)
        if not room or room.game_active:
            return
        player = get_player(room, player_id)
        if not player:
            return
        needed = 5 - len(room.last_community_cards)
        if needed <= 0 or room.rabbit_cards or len(room.remaining_deck_for_rabbit) < needed:
            return
        # Pop from end just like normal dealing
        deck_copy = list(room.remaining_deck_for_rabbit)
        rabbit = [deck_copy.pop() for _ in range(needed)]
        room.rabbit_cards = rabbit
        cards_txt = " ".join(card_to_short_text(c) for c in rabbit)
        append_log(room, f"🐰 {player.name} 触发猎兔，未发公共牌：{cards_txt}", "street")
        broadcast_room_state(room)


@socketio.on("gift_chips")
def on_gift_chips(data):
    payload = data or {}
    room_code = (payload.get("room_code") or "").strip().upper()
    from_player_id = (payload.get("player_id") or "").strip()
    to_player_id = (payload.get("to_player_id") or "").strip()
    try:
        amount = int(payload.get("amount"))
    except (TypeError, ValueError):
        emit("action_error", {"message": "请输入有效金额"})
        return

    with state_lock:
        room = rooms.get(room_code)
        if room is None:
            emit("action_error", {"message": "房间不存在"})
            return
        if room.game_active:
            emit("action_error", {"message": "牌局进行中无法赠送筹码"})
            return
        sender = get_player(room, from_player_id)
        target = get_player(room, to_player_id)
        if sender is None or target is None:
            emit("action_error", {"message": "玩家不存在"})
            return
        if sender.id == target.id:
            emit("action_error", {"message": "不能赠送给自己"})
            return
        if amount <= 0 or sender.chips < amount:
            emit("action_error", {"message": "筹码不足或金额无效"})
            return

        sender.chips -= amount
        target.chips += amount
        room.status_message = f"{sender.name} 赠送了 {amount} 筹码给 {target.name}"
        append_log(room, f"🎁 {sender.name} 赠送 {amount} 筹码给 {target.name}", "system")
        broadcast_room_state(room)


@socketio.on("kick_player")
def on_kick_player(data):
    payload = data or {}
    room_code = (payload.get("room_code") or "").strip().upper()
    host_id = (payload.get("player_id") or "").strip()
    target_id = (payload.get("target_player_id") or "").strip()

    with state_lock:
        room = rooms.get(room_code)
        if room is None:
            emit("action_error", {"message": "房间不存在"})
            return
        if room.game_active:
            emit("action_error", {"message": "牌局进行中无法移出玩家"})
            return
        if room.host_id != host_id:
            emit("action_error", {"message": "只有房主可以移出玩家"})
            return
        if target_id == host_id:
            emit("action_error", {"message": "不能移出自己"})
            return
        target = get_player(room, target_id)
        if target is None:
            emit("action_error", {"message": "目标玩家不存在"})
            return

        _cleanup_player_voice(room, target)
        target_sid = target.sid
        target_name = target.name
        remove_player_from_room(room, target_id)

        if target_sid:
            socketio.emit("kicked", {"message": "你已被房主移出房间"}, room=target_sid)

        if not room.players:
            rooms.pop(room.code, None)
            return

        room.status_message = f"{target_name} 已被移出房间"
        append_log(room, f"🚫 {target_name} 被移出牌桌", "system")
        broadcast_room_state(room)


@socketio.on("transfer_host")
def on_transfer_host(data):
    payload = data or {}
    room_code = (payload.get("room_code") or "").strip().upper()
    host_id = (payload.get("player_id") or "").strip()
    target_id = (payload.get("target_player_id") or "").strip()

    with state_lock:
        room = rooms.get(room_code)
        if room is None:
            emit("action_error", {"message": "房间不存在"})
            return
        if room.game_active:
            emit("action_error", {"message": "牌局进行中无法转让房主"})
            return
        if room.host_id != host_id:
            emit("action_error", {"message": "只有房主可以转让权限"})
            return
        target = get_player(room, target_id)
        if target is None or target.is_bot or target.id == host_id:
            emit("action_error", {"message": "无法转让给该玩家"})
            return

        room.host_id = target.id
        room.status_message = f"房主已转让给 {target.name}"
        append_log(room, f"👑 房主已转让给 {target.name}", "system")
        broadcast_room_state(room)


@socketio.on("update_room_settings")
def on_update_room_settings(data):
    payload = data or {}
    room_code = (payload.get("room_code") or "").strip().upper()
    host_id = (payload.get("player_id") or "").strip()

    with state_lock:
        room = rooms.get(room_code)
        if not room or room.game_active or room.host_id != host_id:
            emit("action_error", {"message": "仅房主可在牌局间隙修改设置"})
            return
        try:
            bb = int(payload.get("big_blind", room.big_blind))
            timeout = int(payload.get("turn_timeout", room.turn_timeout))
        except (TypeError, ValueError):
            emit("action_error", {"message": "参数无效"})
            return
        if bb <= 0 or bb > room.starting_chips:
            emit("action_error", {"message": "大盲注设置不合法"})
            return
        room.big_blind = bb
        room.turn_timeout = timeout if timeout in {0, 15, 20, 30, 45, 60} else room.turn_timeout
        room.allow_rebuy = bool(payload.get("allow_rebuy", room.allow_rebuy))
        room.is_public = bool(payload.get("is_public", room.is_public))
        append_log(room, f"⚙️ 房主更新设置：大盲 {room.big_blind} · 限时 {'不限' if room.turn_timeout == 0 else str(room.turn_timeout) + '秒'}", "system")
        broadcast_room_state(room)


@socketio.on("player_action")
def on_player_action(data):
    payload = data or {}
    room_code = (payload.get("room_code") or "").strip().upper()
    player_id = (payload.get("player_id") or "").strip()
    action = (payload.get("action") or "").strip().lower()
    amount_raw = payload.get("amount")

    amount: Optional[int] = None
    if amount_raw is not None and str(amount_raw).strip() != "":
        try:
            amount = int(amount_raw)
        except (TypeError, ValueError):
            emit("action_error", {"message": "加注金额无效"})
            return

    with state_lock:
        room = rooms.get(room_code)
        if room is None:
            emit("action_error", {"message": "房间不存在"})
            return
        player = get_player(room, player_id)
        if player is None:
            emit("action_error", {"message": "玩家不存在"})
            return

        error = handle_player_action(room, player, action, amount)
        if error:
            emit("action_error", {"message": error})
            return
        broadcast_room_state(room)


# ---------------- Social / Entertainment Events ----------------

@socketio.on("send_chat")
def on_send_chat(data):
    payload = data or {}
    room_code = (payload.get("room_code") or "").strip().upper()
    player_id = (payload.get("player_id") or "").strip()
    text = (payload.get("text") or "").strip()[:160]
    if not text:
        return

    with state_lock:
        room = rooms.get(room_code)
        if not room:
            return
        player = get_player(room, player_id)
        if not player:
            return
        msg = {
            "id": f"{time.time():.4f}-{random.randint(100, 999)}",
            "player_id": player.id,
            "player_name": player.name,
            "avatar": player.avatar,
            "text": text,
            "ts": int(time.time() * 1000),
        }
        room.chat_history.append(msg)
        if len(room.chat_history) > MAX_CHAT_HISTORY:
            room.chat_history = room.chat_history[-MAX_CHAT_HISTORY:]
        socketio.emit("chat_message", msg, room=room.code)


@socketio.on("send_emote")
def on_send_emote(data):
    payload = data or {}
    room_code = (payload.get("room_code") or "").strip().upper()
    player_id = (payload.get("player_id") or "").strip()
    emote = (payload.get("emote") or "").strip()[:8]
    label = (payload.get("label") or "").strip()[:24]
    if not emote and not label:
        return

    with state_lock:
        room = rooms.get(room_code)
        if not room:
            return
        player = get_player(room, player_id)
        if not player:
            return
        socketio.emit("table_emote", {
            "player_id": player.id,
            "player_name": player.name,
            "emote": emote,
            "label": label,
        }, room=room.code)


@socketio.on("throw_prop")
def on_throw_prop(data):
    payload = data or {}
    room_code = (payload.get("room_code") or "").strip().upper()
    player_id = (payload.get("player_id") or "").strip()
    target_id = (payload.get("target_player_id") or "").strip()
    prop = (payload.get("prop") or "").strip().lower()
    if prop not in ALLOWED_PROPS:
        return

    with state_lock:
        room = rooms.get(room_code)
        if not room:
            return
        sender = get_player(room, player_id)
        target = get_player(room, target_id)
        if not sender or not target or sender.id == target.id:
            return
        socketio.emit("table_throw", {
            "from_id": sender.id,
            "from_name": sender.name,
            "to_id": target.id,
            "to_name": target.name,
            "prop": prop,
        }, room=room.code)


# ---------------- Voice Chat Signaling & Relay ----------------

@socketio.on("voice_join")
def on_voice_join(data):
    payload = data or {}
    room_code = (payload.get("room_code") or "").strip().upper()
    player_id = (payload.get("player_id") or "").strip()
    muted = bool(payload.get("muted", False))
    mode = payload.get("mode", "webrtc")
    if mode not in {"webrtc", "relay"}:
        mode = "webrtc"

    with state_lock:
        room = rooms.get(room_code)
        if not room:
            return
        player = get_player(room, player_id)
        if not player or player.is_bot:
            return

        existing_peers = [
            {
                "id": p.id,
                "name": p.name,
                "muted": p.voice_muted,
                "speaking": p.voice_speaking,
                "mode": p.voice_mode,
            }
            for p in active_players(room)
            if p.id != player.id and p.voice_joined and p.connected and not p.is_bot
        ]

        player.voice_joined = True
        player.voice_muted = muted
        player.voice_speaking = False
        player.voice_mode = mode

        # Return existing voice peers to the joiner so the joiner initiates WebRTC offers cleanly
        emit("voice_joined_ok", {
            "peers": existing_peers,
            "mode": mode,
        })

        # Notify other peers in room
        socketio.emit(
            "voice_peer_joined",
            {
                "player_id": player.id,
                "player_name": player.name,
                "muted": player.voice_muted,
                "mode": player.voice_mode,
            },
            room=room.code,
            include_self=False,
        )
        broadcast_room_state(room)


@socketio.on("voice_leave")
def on_voice_leave(data):
    payload = data or {}
    room_code = (payload.get("room_code") or "").strip().upper()
    player_id = (payload.get("player_id") or "").strip()

    with state_lock:
        room = rooms.get(room_code)
        if not room:
            return
        player = get_player(room, player_id)
        if not player:
            return
        _cleanup_player_voice(room, player)
        broadcast_room_state(room)


@socketio.on("voice_state")
def on_voice_state(data):
    payload = data or {}
    room_code = (payload.get("room_code") or "").strip().upper()
    player_id = (payload.get("player_id") or "").strip()

    with state_lock:
        room = rooms.get(room_code)
        if not room:
            return
        player = get_player(room, player_id)
        if not player or not player.voice_joined:
            return

        if "muted" in payload:
            player.voice_muted = bool(payload["muted"])
        if "speaking" in payload:
            player.voice_speaking = bool(payload["speaking"]) and not player.voice_muted
        if payload.get("mode") in {"webrtc", "relay"}:
            player.voice_mode = payload["mode"]

        socketio.emit("voice_state_update", {
            "player_id": player.id,
            "muted": player.voice_muted,
            "speaking": player.voice_speaking,
            "mode": player.voice_mode,
        }, room=room.code)


@socketio.on("voice_signal")
def on_voice_signal(data):
    payload = data or {}
    room_code = (payload.get("room_code") or "").strip().upper()
    from_id = (payload.get("player_id") or "").strip()
    target_id = (payload.get("target_player_id") or "").strip()
    signal_type = (payload.get("signal_type") or "").strip()
    signal_payload = payload.get("payload")

    if signal_type not in {"offer", "answer", "ice"} or signal_payload is None:
        return

    with state_lock:
        room = rooms.get(room_code)
        if not room:
            return
        sender = get_player(room, from_id)
        target = get_player(room, target_id)
        if not sender or not target or not target.sid:
            return
        socketio.emit("voice_signal", {
            "from_player_id": sender.id,
            "from_player_name": sender.name,
            "signal_type": signal_type,
            "payload": signal_payload,
        }, room=target.sid)


@socketio.on("voice_relay_chunk")
def on_voice_relay_chunk(data):
    payload = data or {}
    room_code = (payload.get("room_code") or "").strip().upper()
    from_id = (payload.get("player_id") or "").strip()
    chunk = payload.get("data")
    sample_rate = int(payload.get("sample_rate") or 16000)

    if not chunk or not isinstance(chunk, str) or len(chunk) > 48000:
        return

    now = time.time()
    last_t = _relay_rate_map.get(from_id, 0.0)
    if now - last_t < 0.06:
        return
    _relay_rate_map[from_id] = now

    with state_lock:
        room = rooms.get(room_code)
        if not room:
            return
        sender = get_player(room, from_id)
        if not sender or not sender.voice_joined or sender.voice_muted:
            return
        for peer in active_players(room):
            if peer.id != sender.id and peer.voice_joined and peer.sid and not peer.is_bot:
                socketio.emit("voice_relay_chunk", {
                    "from_player_id": sender.id,
                    "data": chunk,
                    "sample_rate": sample_rate,
                }, room=peer.sid)


if __name__ == "__main__":
    ensure_background_workers()
    port = int(os.environ.get("PORT", "5000"))
    socketio.run(
        app,
        host="0.0.0.0",
        port=port,
        debug=os.environ.get("FLASK_DEBUG", "0") == "1",
        allow_unsafe_werkzeug=True,
    )

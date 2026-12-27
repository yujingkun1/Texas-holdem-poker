"""Multi-game hub for Royal Hold'em.

The hub keeps lightweight in-memory demo sessions for the new game modes.  The
rule engines live in game_modes/ and are used when available, while this module
provides a stable HTTP contract that the lobby UI and future Socket.IO clients
can share.
"""
from __future__ import annotations

import importlib
import random
import string
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


GAME_CATALOG: List[Dict[str, Any]] = [
    {"id": "texas-holdem", "name": "德州扑克", "players": "2–9", "status": "online", "path": "/"},
    {"id": "doudizhu", "name": "斗地主", "players": "3", "status": "realtime", "path": "/games?mode=doudizhu"},
    {"id": "baohuang", "name": "保皇", "players": "5", "status": "realtime", "path": "/games?mode=baohuang"},
    {"id": "gouji", "name": "够级", "players": "6", "status": "realtime", "path": "/games?mode=gouji"},
    {"id": "uno", "name": "UNO", "players": "2–10", "status": "realtime", "path": "/games?mode=uno"},
    {"id": "mahjong", "name": "麻将", "players": "4", "status": "realtime", "path": "/games?mode=mahjong"},
]

MODE_ALIASES = {
    "斗地主": "doudizhu", "dou dizhu": "doudizhu", "dou_dizhu": "doudizhu",
    "保皇": "baohuang", "够级": "gouji", "够級": "gouji",
    "麻将": "mahjong", "山麻": "mahjong", "川麻": "mahjong",
}
SUPPORTED_MODES = {"doudizhu", "baohuang", "gouji", "uno", "mahjong"}

@dataclass
class HubSession:
    id: str
    mode: str
    variant: str = ""
    host: str = "玩家"
    players: List[Dict[str, Any]] = field(default_factory=list)
    hands: Dict[str, List[str]] = field(default_factory=dict)
    draw_pile: List[str] = field(default_factory=list)
    discard_pile: List[str] = field(default_factory=list)
    current_index: int = 0
    last_play: List[str] = field(default_factory=list)
    chosen_color: str = ""
    status: str = "等待操作"
    winner: Optional[str] = None
    history: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    runtime: Any = field(default=None, repr=False)

    @property
    def current_player(self) -> str:
        return self.players[self.current_index % len(self.players)]["id"] if self.players else ""


_sessions: Dict[str, HubSession] = {}
_lock = threading.RLock()


def _engine(name: str):
    try:
        return importlib.import_module(f"game_modes.{name}")
    except Exception:
        return None


def _session_id() -> str:
    return uuid.uuid4().hex[:10].upper()


def _card_deck() -> List[str]:
    suits = ["♠", "♥", "♦", "♣"]
    ranks = ["3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A", "2"]
    return [f"{rank}{suit}" for rank in ranks for suit in suits] + ["小王", "大王"]


def _uno_deck() -> List[str]:
    colors = ["红", "黄", "绿", "蓝"]
    deck: List[str] = []
    for color in colors:
        deck.append(f"{color} 0")
        for value in ["1", "2", "3", "4", "5", "6", "7", "8", "9", "跳过", "反转", "+2"]:
            deck.extend([f"{color} {value}", f"{color} {value}"])
    deck.extend(["变色", "+4"] * 4)
    return deck


def _mahjong_tiles() -> List[str]:
    tiles = []
    for suit, label in [("万", "万"), ("条", "条"), ("筒", "筒")]:
        for n in range(1, 10):
            tiles.extend([f"{n}{label}"] * 4)
    for n in range(1, 8):
        tiles.extend([f"{n}字"] * 4)
    return tiles


def _label_card(card: Any) -> str:
    """Convert engine cards to the compact labels used by the browser UI."""
    if isinstance(card, str):
        return card
    if isinstance(card, (tuple, list)) and len(card) == 2:
        rank, suit = card
        ranks = {11: "J", 12: "Q", 13: "K", 14: "A", 15: "小王", 16: "大王"}
        if rank in (15, 16):
            return ranks[rank]
        suits = {"spades": "♠", "hearts": "♥", "diamonds": "♦", "clubs": "♣"}
        return f"{ranks.get(rank, rank)}{suits.get(suit, suit)}"
    label = getattr(card, "label", None)
    return label() if callable(label) else str(card)


def _tuple_card(label: str) -> tuple:
    value = str(label)
    if value in {"小王", "大王"}:
        return (15 if value == "小王" else 16, "joker-small" if value == "小王" else "joker-big")
    rank_text = value[:-1] if value and value[-1] in "♠♥♦♣" else "".join(ch for ch in value if ch.isdigit())
    suit_text = value[-1] if value and value[-1] in "♠♥♦♣" else "".join(ch for ch in value if not ch.isdigit())
    ranks = {"J": 11, "Q": 12, "K": 13, "A": 14, "小王": 15, "大王": 16}
    rank = ranks.get(rank_text, int(rank_text) if rank_text.isdigit() else None)
    suits = {"♠": "spades", "♥": "hearts", "♦": "diamonds", "♣": "clubs"}
    if rank is None:
        raise ValueError(f"无效牌面：{label}")
    return rank, suits.get(suit_text, suit_text)


def _players_for(mode: str, host: str) -> List[Dict[str, Any]]:
    count = {"doudizhu": 3, "baohuang": 5, "gouji": 6, "uno": 4, "mahjong": 4}[mode]
    return [{"id": "p1", "name": host or "玩家", "seat": 0, "is_bot": False, "connected": False, "sid": None,
             "voice_joined": False, "voice_muted": True, "voice_speaking": False, "voice_mode": "webrtc"}] + [
        {"id": f"p{i}", "name": f"AI {i}", "seat": i - 1, "is_bot": True, "connected": False, "sid": None,
         "voice_joined": False, "voice_muted": True, "voice_speaking": False, "voice_mode": "webrtc"}
        for i in range(2, count + 1)
    ]


def _deal(session: HubSession) -> None:
    random.shuffle(session.draw_pile)
    count = len(session.players)
    if session.mode == "doudizhu":
        for player in session.players:
            session.hands[player["id"]] = sorted(session.draw_pile[:17])
            del session.draw_pile[:17]
        session.metadata["底牌"] = session.draw_pile[:3]
        del session.draw_pile[:3]
    elif session.mode == "baohuang":
        for i, player in enumerate(session.players):
            take = 11 if i < 4 else 10
            session.hands[player["id"]] = sorted(session.draw_pile[:take])
            del session.draw_pile[:take]
        session.metadata["皇帝"] = "待定"
    elif session.mode == "gouji":
        for player in session.players:
            session.hands[player["id"]] = sorted(session.draw_pile[:18])
            del session.draw_pile[:18]
    elif session.mode == "uno":
        for player in session.players:
            session.hands[player["id"]] = session.draw_pile[:7]
            del session.draw_pile[:7]
        while session.draw_pile and (session.draw_pile[0].endswith("变色") or session.draw_pile[0].endswith("+4")):
            session.discard_pile.append(session.draw_pile.pop(0))
        if session.draw_pile:
            session.discard_pile.append(session.draw_pile.pop(0))
    elif session.mode == "mahjong":
        for player in session.players:
            take = 13 if player["id"] != "p1" else 14
            session.hands[player["id"]] = sorted(session.draw_pile[:take])
            del session.draw_pile[:take]
        session.metadata.update({"swap_three": None, "deficiency": None, "can_win": False})


def create_session(mode: str, host: str = "玩家", variant: str = "shanma") -> HubSession:
    mode = MODE_ALIASES.get((mode or "").strip().lower(), (mode or "").strip().lower())
    if mode not in SUPPORTED_MODES:
        raise ValueError("不支持的游戏模式")
    if mode == "mahjong":
        variant = "chuanma" if str(variant).lower() in {"chuanma", "川麻"} else "shanma"
    session = HubSession(id=_session_id(), mode=mode, variant=variant if mode == "mahjong" else "", host=host[:20] or "玩家")
    session.players = _players_for(mode, session.host)
    if mode in {"doudizhu", "baohuang", "gouji"}:
        module = _engine("cards_games")
        if module and callable(getattr(module, "create_game", None)):
            state = module.create_game(mode, players=len(session.players))
            session.metadata.update({k: v for k, v in state.items() if k not in {"hands", "kitty"}})
            session.metadata["kitty"] = [_label_card(c) for c in state.get("kitty", [])]
            session.hands = {p["id"]: [_label_card(c) for c in state["hands"][i]] for i, p in enumerate(session.players)}
            session.draw_pile = []
        else:
            session.draw_pile = _card_deck()
            _deal(session)
    elif mode == "uno":
        module = _engine("uno")
        if module and callable(getattr(module, "create_game", None)):
            names = [p["name"] for p in session.players]
            session.runtime = module.create_game(names, seed=random.randint(0, 2**31 - 1))
            session.hands = {p["id"]: [_label_card(c) for c in session.runtime.hands[i]] for i, p in enumerate(session.players)}
            session.draw_pile = [_label_card(c) for c in session.runtime.draw_pile]
            session.discard_pile = [_label_card(c) for c in session.runtime.discard_pile]
        else:
            session.draw_pile = _uno_deck()
            _deal(session)
    else:
        module = _engine("mahjong")
        if module and callable(getattr(module, "create_game", None)):
            session.runtime = module.create_game(variant=variant, seed=random.randint(0, 2**31 - 1))
            session.hands = {p["id"]: list(session.runtime.hands[i]) for i, p in enumerate(session.players)}
            session.draw_pile = list(session.runtime.wall)
            session.metadata.update({"phase": session.runtime.phase, "rules": module.variant_rules(variant)})
        else:
            session.draw_pile = _mahjong_tiles()
            _deal(session)
    session.status = f"{session.players[0]['name']} 的{dict((x['id'], x['name']) for x in GAME_CATALOG).get(mode, mode)}试玩房间已创建"
    session.history.append(session.status)
    with _lock:
        _sessions[session.id] = session
    return session


def get_session(session_id: str) -> Optional[HubSession]:
    with _lock:
        return _sessions.get((session_id or "").upper())


def get_player(session: HubSession, player_id: str) -> Optional[Dict[str, Any]]:
    return next((player for player in session.players if player["id"] == player_id), None)


def join_session(session: HubSession, name: str, player_id: str = "") -> Dict[str, Any]:
    """Attach a human to a reserved seat, or reconnect an existing player."""
    requested_id = (player_id or "").strip()
    if requested_id:
        existing = get_player(session, requested_id)
        if existing and not existing.get("is_bot"):
            if name.strip():
                existing["name"] = name.strip()[:20]
            return existing
    normalized = (name or "牌友").strip()[:20] or "牌友"
    duplicate = next((p for p in session.players if not p.get("is_bot") and p.get("name", "").lower() == normalized.lower()), None)
    if duplicate:
        return duplicate
    seat = next((p for p in session.players if p.get("is_bot")), None)
    if seat is None:
        raise ValueError("房间人数已满")
    seat["name"] = normalized
    seat["is_bot"] = False
    seat["connected"] = False
    seat["sid"] = None
    seat["voice_joined"] = False
    seat["voice_muted"] = True
    seat["voice_speaking"] = False
    session.history.append(f"{normalized} 加入了房间")
    session.status = f"{normalized} 已加入，轮到 {next(p['name'] for p in session.players if p['id'] == session.current_player)}"
    return seat


def _invoke_validator(module: Any, hand: List[Any], cards: List[Any], last_play: Optional[List[Any]] = None) -> bool:
    if module is None:
        return True
    for name in ("validate_play", "is_valid_play", "validate_move"):
        fn = getattr(module, name, None)
        if not callable(fn):
            continue
        for args in ((hand, cards), (cards,), (hand, cards, last_play or [])):
            try:
                result = fn(*args)
                return bool(result)
            except TypeError:
                continue
            except Exception:
                return False
    return True


def _uno_valid(card: str, top: str, chosen_color: str = "") -> bool:
    if not top:
        return True
    if card.startswith("变色") or card.startswith("+4"):
        return True
    color, _, value = card.partition(" ")
    top_color, _, top_value = top.partition(" ")
    return color == (chosen_color or top_color) or value == top_value


def _advance(session: HubSession, steps: int = 1) -> None:
    session.current_index = (session.current_index + steps) % len(session.players)


def _public_state(session: HubSession, viewer: str = "p1") -> Dict[str, Any]:
    public_players = [
        {key: player.get(key) for key in ("id", "name", "seat", "is_bot", "connected", "voice_joined", "voice_muted", "voice_speaking", "voice_mode")}
        for player in session.players
    ]
    voice_peers = [
        {"id": p["id"], "name": p["name"], "muted": p.get("voice_muted", True), "speaking": p.get("voice_speaking", False), "mode": p.get("voice_mode", "webrtc")}
        for p in session.players if p.get("voice_joined") and p.get("connected") and not p.get("is_bot")
    ]
    return {
        "id": session.id,
        "mode": session.mode,
        "variant": session.variant,
        "host": session.host,
        "players": public_players,
        "current_player": session.current_player,
        "current_player_name": next((p["name"] for p in session.players if p["id"] == session.current_player), ""),
        "your_player": viewer,
        "your_hand": list(session.hands.get(viewer, [])),
        "hand_counts": {pid: len(cards) for pid, cards in session.hands.items()},
        "top_discard": session.discard_pile[-1] if session.discard_pile else "",
        "last_play": session.last_play,
        "chosen_color": session.chosen_color,
        "status": session.status,
        "winner": session.winner,
        "history": session.history[-12:],
        "metadata": session.metadata,
        "draw_count": len(session.draw_pile),
        "voice_peers": voice_peers,
        "chat_history": list(session.metadata.get("chat_history", []))[-60:],
        "room_url": f"/games?session={session.id}",
    }


def serialize_session(session: HubSession, viewer: str = "p1") -> Dict[str, Any]:
    return _public_state(session, viewer)


def _auto_resolve_bots(session: HubSession) -> None:
    """Let AI seats take simple turns so a single visitor can keep playing."""
    if session.winner or session.current_player == "p1":
        return
    if session.mode in {"doudizhu", "baohuang", "gouji"}:
        module = _engine("cards_games")
        while not session.winner and session.current_player != "p1" and get_player(session, session.current_player).get("is_bot"):
            bot_id = session.current_player
            hand = session.hands[bot_id]
            previous = [_tuple_card(c) for c in session.last_play]
            choice = None
            for candidate in hand:
                candidate_cards = [_tuple_card(candidate)]
                if not previous or (module and getattr(module, "compare_play", lambda *_: False)(candidate_cards, previous)):
                    choice = candidate
                    break
            if choice is None:
                session.history.append(f"{next(p['name'] for p in session.players if p['id'] == bot_id)} 过牌")
                _advance(session)
                continue
            hand.remove(choice)
            session.last_play = [choice]
            session.history.append(f"{next(p['name'] for p in session.players if p['id'] == bot_id)} 出牌 {choice}")
            if not hand:
                session.winner = bot_id
                session.status = f"{next(p['name'] for p in session.players if p['id'] == bot_id)} 获胜"
                break
            _advance(session)
        if not session.winner and session.current_player == "p1":
            session.status = "轮到你行动"
    elif session.mode == "uno" and session.runtime is not None:
        module = _engine("uno")
        while not session.runtime.winner and session.runtime.current_player != 0 and session.players[session.runtime.current_player].get("is_bot"):
            index = session.runtime.current_player
            moves = module.legal_moves(session.runtime, index)
            if moves:
                module.play_card(session.runtime, index, moves[0], chosen_color="red")
            else:
                module.draw_cards(session.runtime, index, 1)
            if session.runtime.current_player == index:
                module.next_player(session.runtime)
        session.hands = {p["id"]: [_label_card(c) for c in session.runtime.hands[i]] for i, p in enumerate(session.players)}
        session.draw_pile = [_label_card(c) for c in session.runtime.draw_pile]
        session.discard_pile = [_label_card(c) for c in session.runtime.discard_pile]
        session.current_index = session.runtime.current_player
        session.chosen_color = session.runtime.chosen_color or ""
        if session.runtime.winner is not None:
            session.winner = session.players[session.runtime.winner]["id"]
            session.status = f"{session.players[session.runtime.winner]['name']} 赢得 UNO"
        elif session.current_player == "p1":
            session.status = "轮到你行动"
    elif session.mode == "mahjong" and session.runtime is not None:
        module = _engine("mahjong")
        while session.current_player != "p1" and get_player(session, session.current_player).get("is_bot"):
            index = session.current_index
            try:
                module.draw_tile(session.runtime.hands[index], session.runtime.wall)
                tile = session.runtime.hands[index][-1]
                module.discard_tile(session.runtime.hands[index], tile)
                session.runtime.discards[index].append(tile)
                session.history.append(f"{session.players[index]['name']} 摸打 {tile}")
            except Exception:
                pass
            _advance(session)
        session.hands = {p["id"]: list(session.runtime.hands[i]) for i, p in enumerate(session.players)}
        session.draw_pile = list(session.runtime.wall)
        session.status = "轮到你行动"


def apply_action(session: HubSession, action: str, player_id: str = "p1", cards: Optional[List[str]] = None, card: str = "", color: str = "") -> Dict[str, Any]:
    action = (action or "").strip().lower()
    if session.winner:
        raise ValueError("本局已经结束")
    if player_id not in session.hands:
        raise ValueError("玩家不存在")
    if session.current_player != player_id:
        raise ValueError("还没轮到该玩家")
    hand = session.hands[player_id]
    cards = list(cards or ([card] if card else []))

    if session.mode in {"doudizhu", "baohuang", "gouji"}:
        if action == "pass":
            session.status = f"{next(p['name'] for p in session.players if p['id'] == player_id)} 选择过牌"
            session.history.append(session.status)
            _advance(session)
            _auto_resolve_bots(session)
        elif action == "play":
            if not cards or any(c not in hand for c in cards):
                raise ValueError("请选择手牌中的牌")
            module = _engine("cards_games")
            hand_tuples = [_tuple_card(c) for c in hand]
            cards_tuples = [_tuple_card(c) for c in cards]
            previous_tuples = [_tuple_card(c) for c in session.last_play]
            if not _invoke_validator(module, hand_tuples, cards_tuples, previous_tuples):
                raise ValueError("这组牌不符合当前玩法")
            for c in cards:
                hand.remove(c)
            session.last_play = cards
            session.status = f"{next(p['name'] for p in session.players if p['id'] == player_id)} 出牌 {' '.join(cards)}"
            session.history.append(session.status)
            if not hand:
                session.winner = player_id
                session.status = f"{next(p['name'] for p in session.players if p['id'] == player_id)} 获胜"
            else:
                _advance(session)
            _auto_resolve_bots(session)
        else:
            raise ValueError("支持的动作：play 或 pass")
    elif session.mode == "uno":
        if session.runtime is not None:
            module = _engine("uno")
            index = next(i for i, p in enumerate(session.players) if p["id"] == player_id)
            if action == "draw":
                module.draw_cards(session.runtime, index, 1)
            elif action == "play":
                if len(cards) != 1:
                    raise ValueError("UNO 每次请选择一张手牌")
                hand_index = next((i for i, c in enumerate(session.runtime.hands[index]) if _label_card(c) == cards[0]), None)
                if hand_index is None:
                    raise ValueError("请选择手牌中的牌")
                module.play_card(session.runtime, index, hand_index, chosen_color=color or None)
            else:
                raise ValueError("支持的动作：play 或 draw")
            session.hands = {p["id"]: [_label_card(c) for c in session.runtime.hands[i]] for i, p in enumerate(session.players)}
            session.draw_pile = [_label_card(c) for c in session.runtime.draw_pile]
            session.discard_pile = [_label_card(c) for c in session.runtime.discard_pile]
            session.current_index = session.runtime.current_player
            session.chosen_color = session.runtime.chosen_color or ""
            session.metadata["pending_draw"] = session.runtime.pending_draw
            session.last_play = [cards[0]] if cards else []
            session.status = f"{next(p['name'] for p in session.players if p['id'] == player_id)} {'打出 ' + cards[0] if cards else '摸牌'}"
            session.history.append(session.status)
            if session.runtime.winner is not None:
                session.winner = session.players[session.runtime.winner]["id"]
                session.status = f"{session.players[session.runtime.winner]['name']} 赢得 UNO"
            _auto_resolve_bots(session)
            return _public_state(session, player_id)
        top = session.discard_pile[-1] if session.discard_pile else ""
        if action == "draw":
            if not session.draw_pile and len(session.discard_pile) > 1:
                session.draw_pile = session.discard_pile[:-1]
                session.discard_pile = session.discard_pile[-1:]
                random.shuffle(session.draw_pile)
            if session.draw_pile:
                hand.append(session.draw_pile.pop())
            session.status = f"{next(p['name'] for p in session.players if p['id'] == player_id)} 摸了一张牌"
            session.history.append(session.status)
            _advance(session)
        elif action == "play":
            if len(cards) != 1 or cards[0] not in hand:
                raise ValueError("UNO 每次请选择一张手牌")
            played = cards[0]
            if not _uno_valid(played, top, session.chosen_color):
                raise ValueError("这张牌不能接在当前牌面上")
            hand.remove(played)
            session.discard_pile.append(played)
            session.last_play = [played]
            session.chosen_color = color if played in {"变色", "+4"} else ""
            value = played.split(" ", 1)[-1]
            steps = -1 if value == "反转" else 2 if value == "跳过" else 1
            if value == "+2":
                session.metadata["pending_draw"] = 2
            elif value == "+4":
                session.metadata["pending_draw"] = 4
            session.status = f"{next(p['name'] for p in session.players if p['id'] == player_id)} 打出 {played}"
            session.history.append(session.status)
            if not hand:
                session.winner = player_id
                session.status = f"{next(p['name'] for p in session.players if p['id'] == player_id)} 赢得 UNO"
            else:
                _advance(session, steps)
        else:
            raise ValueError("支持的动作：play 或 draw")
    else:  # mahjong
        if action == "draw":
            if session.draw_pile:
                hand.append(session.draw_pile.pop())
                hand.sort()
            session.status = f"{next(p['name'] for p in session.players if p['id'] == player_id)} 摸牌"
            session.history.append(session.status)
        elif action == "discard":
            chosen = card or (cards[0] if cards else "")
            if chosen not in hand:
                raise ValueError("请选择手牌中的牌")
            hand.remove(chosen)
            session.discard_pile.append(chosen)
            session.last_play = [chosen]
            session.status = f"{next(p['name'] for p in session.players if p['id'] == player_id)} 打出 {chosen}"
            session.history.append(session.status)
            _advance(session)
            _auto_resolve_bots(session)
        elif action == "swap":
            if session.variant != "chuanma" or len(cards) != 3 or any(c not in hand for c in cards):
                raise ValueError("川麻换三张需要选择三张手牌")
            for c in cards:
                hand.remove(c)
            session.metadata["swap_three"] = cards
            session.status = "已完成换三张"
            session.history.append(session.status)
        elif action == "deficiency":
            if session.variant != "chuanma" or not card:
                raise ValueError("川麻定缺需要选择花色")
            session.metadata["deficiency"] = card
            session.status = f"已定缺：{card}"
            session.history.append(session.status)
        elif action == "win":
            module = _engine("mahjong")
            can_win = False
            for name in ("is_complete_hand", "can_hu", "is_winning_hand"):
                fn = getattr(module, name, None) if module else None
                if callable(fn):
                    try:
                        can_win = bool(fn(hand))
                        break
                    except Exception:
                        pass
            if len(hand) < 14 and not can_win:
                raise ValueError("牌张数量不足，暂不能胡牌")
            session.winner = player_id
            session.status = f"{next(p['name'] for p in session.players if p['id'] == player_id)} 胡牌"
            session.history.append(session.status)
        else:
            raise ValueError("支持的动作：draw、discard、swap、deficiency 或 win")
    return _public_state(session, player_id)

"""Socket.IO transport for the multi-game hub.

The rule state remains in game_hub.py. This module only handles room membership,
real-time state fan-out, chat, voice signaling, and reconnect bookkeeping.
"""
from __future__ import annotations

import random
import time
from typing import Dict, Optional, Tuple

from flask import request
from flask_socketio import emit, join_room, leave_room

from game_hub import apply_action, get_player, get_session, join_session, serialize_session


_sid_map: Dict[str, Tuple[str, str]] = {}
_relay_rate: Dict[str, float] = {}


def _room_name(session_id: str) -> str:
    return f"hub:{session_id.upper()}"


def _session_from_payload(payload):
    payload = payload or {}
    session_id = (payload.get("session_id") or payload.get("room_code") or "").strip().upper()
    return session_id, get_session(session_id)


def _emit_state(session, player_id: str, event: str = "hub_state"):
    emit(event, {"ok": True, "session": serialize_session(session, player_id)})


def _broadcast_with_socket(socketio, session):
    for player in session.players:
        sid = player.get("sid")
        if sid and player.get("connected"):
            socketio.emit("hub_state", {"ok": True, "session": serialize_session(session, player["id"])}, room=sid)


def register_hub_socket_events(socketio):
    @socketio.on("hub_join")
    def on_hub_join(data):
        session_id, session = _session_from_payload(data)
        if session is None:
            emit("hub_joined", {"ok": False, "error": "游戏房间不存在或已过期"})
            return
        payload = data or {}
        try:
            player = join_session(session, payload.get("name", "牌友"), payload.get("player_id", ""))
        except ValueError as exc:
            emit("hub_joined", {"ok": False, "error": str(exc)})
            return
        player["connected"] = True
        player["sid"] = request.sid
        _sid_map[request.sid] = (session.id, player["id"])
        join_room(_room_name(session.id))
        emit("hub_joined", {"ok": True, "player_id": player["id"], "session": serialize_session(session, player["id"])})
        socketio.emit("hub_presence", {"player_id": player["id"], "name": player["name"], "online": True}, room=_room_name(session.id))
        _broadcast_with_socket(socketio, session)

    @socketio.on("hub_action")
    def on_hub_action(data):
        session_id, session = _session_from_payload(data)
        if session is None:
            emit("hub_action_error", {"message": "游戏房间不存在或已过期"})
            return
        payload = data or {}
        player_id = (payload.get("player_id") or "").strip()
        player = get_player(session, player_id)
        if not player or player.get("sid") != request.sid:
            emit("hub_action_error", {"message": "请先加入该房间"})
            return
        cards = payload.get("cards")
        if isinstance(cards, str):
            cards = [cards]
        try:
            apply_action(session, payload.get("action", ""), player_id=player_id, cards=cards, card=payload.get("card", ""), color=payload.get("color", ""))
        except (TypeError, ValueError, RuntimeError) as exc:
            emit("hub_action_error", {"message": str(exc), "session": serialize_session(session, player_id)})
            return
        _broadcast_with_socket(socketio, session)

    @socketio.on("hub_chat")
    def on_hub_chat(data):
        session_id, session = _session_from_payload(data)
        if session is None:
            return
        payload = data or {}
        player = get_player(session, (payload.get("player_id") or "").strip())
        text = (payload.get("text") or "").strip()[:160]
        if not player or player.get("sid") != request.sid or not text:
            return
        msg = {"id": f"{time.time():.4f}-{random.randint(100, 999)}", "player_id": player["id"], "player_name": player["name"], "text": text, "ts": int(time.time() * 1000)}
        chat = session.metadata.setdefault("chat_history", [])
        chat.append(msg)
        del chat[:-60]
        socketio.emit("hub_chat_message", msg, room=_room_name(session.id))

    @socketio.on("hub_voice_join")
    def on_hub_voice_join(data):
        session_id, session = _session_from_payload(data)
        if session is None:
            return
        payload = data or {}
        player = get_player(session, (payload.get("player_id") or "").strip())
        if not player or player.get("sid") != request.sid or player.get("is_bot"):
            return
        peers = [{"id": p["id"], "name": p["name"], "muted": p.get("voice_muted", True), "speaking": p.get("voice_speaking", False), "mode": p.get("voice_mode", "webrtc")} for p in session.players if p.get("voice_joined") and p.get("connected") and not p.get("is_bot") and p["id"] != player["id"]]
        player["voice_joined"] = True
        player["voice_muted"] = bool(payload.get("muted", False))
        player["voice_speaking"] = False
        player["voice_mode"] = payload.get("mode") if payload.get("mode") in {"webrtc", "relay"} else "webrtc"
        emit("hub_voice_joined_ok", {"peers": peers, "mode": player["voice_mode"]})
        socketio.emit("hub_voice_peer_joined", {"player_id": player["id"], "player_name": player["name"], "muted": player["voice_muted"], "mode": player["voice_mode"]}, room=_room_name(session.id), include_self=False)
        _broadcast_with_socket(socketio, session)

    @socketio.on("hub_voice_leave")
    def on_hub_voice_leave(data):
        session_id, session = _session_from_payload(data)
        if session is None:
            return
        player = get_player(session, ((data or {}).get("player_id") or "").strip())
        if not player or player.get("sid") != request.sid:
            return
        player["voice_joined"] = False
        player["voice_muted"] = True
        player["voice_speaking"] = False
        socketio.emit("hub_voice_peer_left", {"player_id": player["id"], "player_name": player["name"]}, room=_room_name(session.id))
        _broadcast_with_socket(socketio, session)

    @socketio.on("hub_voice_state")
    def on_hub_voice_state(data):
        session_id, session = _session_from_payload(data)
        if session is None:
            return
        player = get_player(session, ((data or {}).get("player_id") or "").strip())
        if not player or player.get("sid") != request.sid or not player.get("voice_joined"):
            return
        player["voice_muted"] = bool(data.get("muted", player.get("voice_muted", True)))
        player["voice_speaking"] = bool(data.get("speaking", False)) and not player["voice_muted"]
        if data.get("mode") in {"webrtc", "relay"}:
            player["voice_mode"] = data["mode"]
        socketio.emit("hub_voice_state_update", {"player_id": player["id"], "muted": player["voice_muted"], "speaking": player["voice_speaking"], "mode": player["voice_mode"]}, room=_room_name(session.id))

    @socketio.on("hub_voice_signal")
    def on_hub_voice_signal(data):
        session_id, session = _session_from_payload(data)
        if session is None:
            return
        payload = data or {}
        sender = get_player(session, (payload.get("player_id") or "").strip())
        target = get_player(session, (payload.get("target_player_id") or "").strip())
        signal_type = payload.get("signal_type")
        if not sender or not target or sender.get("sid") != request.sid or not target.get("sid") or signal_type not in {"offer", "answer", "ice"}:
            return
        socketio.emit("hub_voice_signal", {"from_player_id": sender["id"], "from_player_name": sender["name"], "signal_type": signal_type, "payload": payload.get("payload")}, room=target["sid"])

    @socketio.on("hub_voice_relay_chunk")
    def on_hub_voice_relay_chunk(data):
        session_id, session = _session_from_payload(data)
        if session is None:
            return
        payload = data or {}
        sender = get_player(session, (payload.get("player_id") or "").strip())
        chunk = payload.get("data")
        if not sender or sender.get("sid") != request.sid or not sender.get("voice_joined") or sender.get("voice_muted") or not isinstance(chunk, str) or len(chunk) > 48000:
            return
        now = time.time()
        if now - _relay_rate.get(sender["id"], 0.0) < 0.06:
            return
        _relay_rate[sender["id"]] = now
        for peer in session.players:
            if peer.get("id") != sender["id"] and peer.get("sid") and peer.get("connected") and peer.get("voice_joined") and not peer.get("is_bot"):
                socketio.emit("hub_voice_relay_chunk", {"from_player_id": sender["id"], "data": chunk, "sample_rate": int(payload.get("sample_rate") or 16000)}, room=peer["sid"])


def handle_hub_disconnect(sid: str, socketio=None):
    info = _sid_map.pop(sid, None)
    if not info:
        return False
    session_id, player_id = info
    session = get_session(session_id)
    if session is None:
        return True
    player = get_player(session, player_id)
    if player:
        player["connected"] = False
        player["sid"] = None
        player["voice_joined"] = False
        player["voice_muted"] = True
        player["voice_speaking"] = False
        if socketio:
            socketio.emit("hub_presence", {"player_id": player_id, "name": player["name"], "online": False}, room=_room_name(session.id))
            socketio.emit("hub_voice_peer_left", {"player_id": player_id, "player_name": player["name"]}, room=_room_name(session.id))
            _broadcast_with_socket(socketio, session)
    return True

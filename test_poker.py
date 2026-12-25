import os

os.environ["POKER_DISABLE_WORKERS"] = "1"

import app as poker_app


def _reset():
    with poker_app.state_lock:
        poker_app.rooms.clear()


def test_hand_evaluator():
    # Royal Flush
    rank, name, best5 = poker_app.evaluate_7_detailed([
        (14, "spades"), (13, "spades"), (12, "spades"), (11, "spades"), (10, "spades"),
        (2, "hearts"), (3, "clubs"),
    ])
    assert name == "royal-flush"
    assert len(best5) == 5

    # Full House
    rank, name, best5 = poker_app.evaluate_7_detailed([
        (13, "spades"), (13, "hearts"), (13, "diamonds"), (9, "clubs"), (9, "spades"),
        (4, "hearts"), (2, "clubs"),
    ])
    assert name == "full-house"
    assert "葫芦" in poker_app.describe_live_hand([(13, "spades"), (13, "hearts")], [
        (13, "diamonds"), (9, "clubs"), (9, "spades"),
    ])

    # Wheel Straight A-2-3-4-5
    rank, name, _ = poker_app.evaluate_7_detailed([
        (14, "spades"), (2, "hearts"), (3, "diamonds"), (4, "clubs"), (5, "spades"),
        (10, "hearts"), (12, "clubs"),
    ])
    assert name == "straight"
    assert rank == (4, 5)


def test_http_api_and_subpath():
    _reset()
    client = poker_app.app.test_client()

    # Subpath base_path rendering
    resp = client.get("/", headers={"X-Script-Name": "/poker"})
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert 'window.__BASE_PATH__ = "/poker"' in html
    assert '/poker/static/js/home.js' in html

    # Create room
    r = client.post("/api/create_room", json={
        "username": "Alice",
        "avatar": "🦊",
        "avatar_color": "#2b6cb0",
        "room_name": "测试语音局",
        "starting_chips": 2000,
        "big_blind": 20,
        "max_players": 6,
        "turn_timeout": 30,
        "is_public": True,
        "allow_rebuy": True,
    })
    assert r.status_code == 200
    data = r.get_json()
    assert data["ok"]
    code = data["room_code"]
    p1 = data["player_id"]

    # Public rooms list
    rl = client.get("/api/rooms").get_json()
    assert rl["ok"] and len(rl["rooms"]) == 1
    assert rl["rooms"][0]["room_code"] == code

    # Join second player
    r2 = client.post("/api/join_room", json={"room_code": code, "username": "Bob", "avatar": "🦁"})
    assert r2.status_code == 200
    p2 = r2.get_json()["player_id"]

    # Duplicate name returns 409 reconnect hint
    r_dup = client.post("/api/join_room", json={"room_code": code, "username": "Bob"})
    assert r_dup.status_code == 409
    assert r_dup.get_json()["can_reconnect"] is True

    # Game page renders with subpath and local socket.io
    gp = client.get(f"/room/{code}?player_id={p1}", headers={"X-Script-Name": "/poker"})
    assert gp.status_code == 200
    ghtml = gp.data.decode("utf-8")
    assert '/poker/static/js/socket.io.min.js' in ghtml
    assert '/poker/static/js/voice.js' in ghtml
    assert p1 and p2


def test_socketio_game_voice_social_rabbit():
    _reset()
    http = poker_app.app.test_client()
    c1_data = http.post("/api/create_room", json={
        "username": "Alice", "starting_chips": 1000, "big_blind": 20, "max_players": 6,
    }).get_json()
    code = c1_data["room_code"]
    p1 = c1_data["player_id"]

    c2_data = http.post("/api/join_room", json={"room_code": code, "username": "Bob"}).get_json()
    p2 = c2_data["player_id"]

    s1 = poker_app.socketio.test_client(poker_app.app)
    s2 = poker_app.socketio.test_client(poker_app.app)

    s1.emit("attach_player", {"room_code": code, "player_id": p1})
    s2.emit("attach_player", {"room_code": code, "player_id": p2})
    s1.get_received()
    s2.get_received()

    # Voice join + signaling + relay
    s1.emit("voice_join", {"room_code": code, "player_id": p1, "muted": False, "mode": "webrtc"})
    s2.emit("voice_join", {"room_code": code, "player_id": p2, "muted": False, "mode": "webrtc"})
    s2_msgs = s2.get_received()
    joined_ok = [m for m in s2_msgs if m["name"] == "voice_joined_ok"]
    assert joined_ok and len(joined_ok[0]["args"][0]["peers"]) == 1
    assert joined_ok[0]["args"][0]["peers"][0]["id"] == p1

    # Offer signaling forwarded to target only
    s1.get_received()
    s2.emit("voice_signal", {
        "room_code": code, "player_id": p2, "target_player_id": p1,
        "signal_type": "offer", "payload": {"type": "offer", "sdp": "fake-sdp"},
    })
    s1_sig = [m for m in s1.get_received() if m["name"] == "voice_signal"]
    assert len(s1_sig) == 1
    assert s1_sig[0]["args"][0]["from_player_id"] == p2

    # Relay chunk forwarded
    s1.emit("voice_relay_chunk", {"room_code": code, "player_id": p1, "data": "AAAA", "sample_rate": 16000})
    s2_rel = [m for m in s2.get_received() if m["name"] == "voice_relay_chunk"]
    assert len(s2_rel) == 1

    # Chat, Emote, Throw prop
    s1.emit("send_chat", {"room_code": code, "player_id": p1, "text": "开局开麦！"})
    s1.emit("send_emote", {"room_code": code, "player_id": p1, "emote": "🔥", "label": "冲!"})
    s1.emit("throw_prop", {"room_code": code, "player_id": p1, "target_player_id": p2, "prop": "tomato"})
    s2_social = s2.get_received()
    names = {m["name"] for m in s2_social}
    assert {"chat_message", "table_emote", "table_throw"}.issubset(names)

    # Start hand & fold immediately -> test show_my_hand + rabbit_hunt
    s1.emit("toggle_ready", {"room_code": code, "player_id": p1})
    s2.emit("toggle_ready", {"room_code": code, "player_id": p2})

    state1 = http.get(f"/api/room_state?room_code={code}&player_id={p1}").get_json()["state"]
    assert state1["game_active"] is True
    assert state1["phase"] == "preflop"

    actor = next(p for p in state1["players"] if p["is_turn"])
    actor_sock = s1 if actor["id"] == p1 else s2
    winner_id = p2 if actor["id"] == p1 else p1
    winner_sock = s2 if winner_id == p2 else s1

    actor_sock.emit("player_action", {"room_code": code, "player_id": actor["id"], "action": "fold"})
    post = http.get(f"/api/room_state?room_code={code}&player_id={winner_id}").get_json()["state"]
    assert post["game_active"] is False
    assert post["controls"]["can_show_hand"] is True
    assert post["controls"]["can_rabbit_hunt"] is True

    # Trigger show_my_hand & rabbit_hunt
    winner_sock.emit("show_my_hand", {"room_code": code, "player_id": winner_id})
    winner_sock.emit("rabbit_hunt", {"room_code": code, "player_id": winner_id})
    after_fun = http.get(f"/api/room_state?room_code={code}&player_id={actor['id']}").get_json()["state"]
    assert len(after_fun["rabbit_cards"]) == 5
    winner_view = next(p for p in after_fun["players"] if p["id"] == winner_id)
    assert len(winner_view["cards"]) == 2

    # Add AI Bot & Rebuy
    s1.emit("add_bot", {"room_code": code, "player_id": p1})
    after_bot = http.get(f"/api/room_state?room_code={code}&player_id={p1}").get_json()["state"]
    assert any(p["is_bot"] for p in after_bot["players"])

    # Voice leave
    s1.emit("voice_leave", {"room_code": code, "player_id": p1})
    s2.disconnect()
    s1.disconnect()


if __name__ == "__main__":
    test_hand_evaluator()
    test_http_api_and_subpath()
    test_socketio_game_voice_social_rabbit()
    print("ALL TESTS PASSED!")

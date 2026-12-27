import os

os.environ["POKER_DISABLE_WORKERS"] = "1"

import app as poker_app


def test_catalog_and_games_page():
    client = poker_app.app.test_client()
    catalog = client.get("/api/games/catalog").get_json()
    assert catalog["ok"]
    assert {item["id"] for item in catalog["games"]} >= {"doudizhu", "baohuang", "gouji", "uno", "mahjong"}
    html = client.get("/games", headers={"X-Script-Name": "/poker"})
    assert html.status_code == 200
    body = html.data.decode("utf-8")
    assert "/poker/static/js/games.js" in body
    assert "川麻" in body


def test_session_lifecycle_for_all_modes():
    client = poker_app.app.test_client()
    for mode in ("doudizhu", "baohuang", "gouji", "uno"):
        created = client.post("/api/games/session", json={"mode": mode, "host": "测试玩家"})
        assert created.status_code == 200, created.data
        session = created.get_json()["session"]
        assert session["mode"] == mode
        assert session["your_hand"]
        action = "draw" if mode == "uno" else "pass"
        acted = client.post(f"/api/games/session/{session['id']}/action", json={"action": action})
        assert acted.status_code == 200, acted.data


def test_mahjong_variants_and_action():
    client = poker_app.app.test_client()
    for variant in ("shanma", "chuanma"):
        created = client.post("/api/games/session", json={"mode": "mahjong", "variant": variant})
        assert created.status_code == 200
        session = created.get_json()["session"]
        assert session["variant"] == variant
        tile = session["your_hand"][0]
        acted = client.post(
            f"/api/games/session/{session['id']}/action",
            json={"action": "discard", "card": tile},
        )
        assert acted.status_code == 200, acted.data


def test_socketio_multiplayer_state_chat_and_voice():
    client = poker_app.app.test_client()
    created = client.post("/api/games/session", json={"mode": "doudizhu", "host": "Alice"}).get_json()["session"]
    code = created["id"]
    s1 = poker_app.socketio.test_client(poker_app.app)
    s2 = poker_app.socketio.test_client(poker_app.app)
    assert s1.is_connected() and s2.is_connected()

    s1.emit("hub_join", {"session_id": code, "player_id": "p1", "name": "Alice"})
    joined1 = [m for m in s1.get_received() if m["name"] == "hub_joined"]
    assert joined1 and joined1[0]["args"][0]["ok"]
    s2.emit("hub_join", {"session_id": code, "name": "Bob"})
    joined2 = [m for m in s2.get_received() if m["name"] == "hub_joined"]
    assert joined2 and joined2[0]["args"][0]["player_id"] == "p2"

    alice_card = joined1[0]["args"][0]["session"]["your_hand"][0]
    s1.emit("hub_action", {"session_id": code, "player_id": "p1", "action": "play", "cards": [alice_card]})
    states2 = [m for m in s2.get_received() if m["name"] == "hub_state"]
    assert states2 and states2[-1]["args"][0]["session"]["current_player"] == "p2"

    s1.emit("hub_chat", {"session_id": code, "player_id": "p1", "text": "你好，牌友"})
    chat = [m for m in s2.get_received() if m["name"] == "hub_chat_message"]
    assert chat and chat[-1]["args"][0]["text"] == "你好，牌友"

    s1.emit("hub_voice_join", {"session_id": code, "player_id": "p1", "muted": True, "mode": "webrtc"})
    voice1 = [m for m in s1.get_received() if m["name"] == "hub_voice_joined_ok"]
    assert voice1
    s2.emit("hub_voice_join", {"session_id": code, "player_id": "p2", "muted": True, "mode": "webrtc"})
    voice2 = [m for m in s2.get_received() if m["name"] == "hub_voice_joined_ok"]
    assert voice2 and voice2[-1]["args"][0]["peers"][0]["id"] == "p1"
    s1.disconnect()
    s2.disconnect()

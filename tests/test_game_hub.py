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

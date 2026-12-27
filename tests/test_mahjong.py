import pytest

from game_modes.mahjong import (
    MahjongError,
    MahjongTable,
    build_wall,
    can_win,
    choose_missing_suit,
    create_wall,
    deal_hands,
    exchange_three,
    is_seven_pairs,
    is_standard_win,
    score_hand,
    variant_rules,
)


def test_variant_wall_sizes_and_deterministic_shuffle():
    assert len(build_wall("shanma")) == 136
    assert len(build_wall("chuanma")) == 108
    assert create_wall("shanma", seed=7) == create_wall("shanma", seed=7)
    assert create_wall("chuanma", seed=7) == create_wall("chuanma", seed=7)


def test_deal_hands_keeps_wall_and_counts():
    wall = create_wall("shanma", seed=1)
    hands, remaining = deal_hands(wall)
    assert [len(hand) for hand in hands] == [13, 13, 13, 13]
    assert len(remaining) == 84
    assert len(wall) == 136


def test_standard_win_and_seven_pairs():
    winning = [
        "1m", "2m", "3m", "4m", "5m", "6m", "7m", "8m", "9m",
        "E", "E", "E", "P", "P",
    ]
    assert is_standard_win(winning)
    assert can_win(winning[:13], "P")
    pairs = ["1m", "1m", "2m", "2m", "3m", "3m", "4p", "4p", "5p", "5p", "6s", "6s", "E", "E"]
    assert is_seven_pairs(pairs)
    assert can_win(pairs[:13], pairs[-1])


def test_chuanma_does_not_allow_honors():
    honors_hand = ["1m", "2m", "3m", "4m", "5m", "6m", "7m", "8m", "9m", "E", "E", "E", "P", "P"]
    assert not can_win(honors_hand[:13], honors_hand[-1], variant="chuanma")


def test_exchange_three_and_choose_missing_suit():
    hand = ["1m", "2m", "3m", "4p", "5p", "6p", "7s", "8s", "9s"]
    assert exchange_three(hand, ["1m", "2m", "3m"]) == ["1m", "2m", "3m"]
    assert "1m" not in hand
    assert choose_missing_suit(hand) == "m"
    with pytest.raises(MahjongError):
        exchange_three(hand, ["4p", "7s", "5p"])


def test_table_lifecycle_for_both_variants():
    shan = MahjongTable("shanma")
    shan.start(seed=2)
    assert shan.phase == "playing"
    assert len(shan.hands) == 4
    assert len(shan.wall) == 84
    shan.draw(0)
    assert len(shan.hands[0]) == 14

    chuan = MahjongTable("chuanma")
    chuan.start(seed=3)
    assert chuan.phase == "exchange"
    chuan.exchange(0, chuan.hands[0][:3])
    chuan.set_missing_suit(0, "m")
    assert chuan.phase == "exchange"
    for player in range(1, 4):
        chuan.set_missing_suit(player, "p")
    assert chuan.phase == "playing"


def test_score_hand_is_explainable():
    hand = ["1m", "2m", "3m", "4m", "5m", "6m", "7m", "8m", "9m", "E", "E", "E", "P", "P"]
    summary = score_hand(hand, self_draw=True)
    assert summary["pattern"] == "standard"
    assert summary["self_draw"] is True
    assert summary["fan"] == 2


def test_invalid_variant_is_rejected():
    with pytest.raises(MahjongError):
        variant_rules("unknown")

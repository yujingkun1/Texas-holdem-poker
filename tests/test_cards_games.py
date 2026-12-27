import random

from game_modes.cards_games import (
    GAME_MODES,
    classify_play,
    compare_play,
    deal_baohuang,
    deal_doudizhu,
    deal_gouji,
    make_deck,
    next_player,
    score_round,
    validate_play,
)


def test_deck_sizes_and_deals_are_stable():
    assert len(make_deck(rng=random.Random(1))) == 54
    ddz = deal_doudizhu(rng=random.Random(2))
    assert [len(h) for h in ddz["hands"]] == [17, 17, 17]
    assert len(ddz["kitty"]) == 3
    bh = deal_baohuang(rng=random.Random(3))
    assert [len(h) for h in bh["hands"]] == [20] * 5
    assert len(bh["kitty"]) == 8
    gj = deal_gouji(rng=random.Random(4))
    assert [len(h) for h in gj["hands"]] == [18] * 6


def c(rank, suit="spades"):
    return rank, suit


def test_classification_and_comparison():
    assert classify_play([c(7)]).kind == "single"
    assert classify_play([c(8), c(8, "hearts")]).kind == "pair"
    assert classify_play([c(9), c(9, "hearts"), c(9, "clubs")]).kind == "triple"
    assert classify_play([c(3), c(4), c(5), c(6), c(7)]).kind == "straight"
    assert classify_play([c(15, "joker-small"), c(16, "joker-big")]).kind == "rocket"
    assert compare_play([c(10)], [c(9)])
    assert compare_play([c(3), c(3, "hearts"), c(3, "clubs"), c(3, "diamonds")], [c(14)])
    assert not compare_play([c(8), c(8, "hearts")], [c(7)])


def test_validate_play_requires_cards_in_hand():
    hand = [c(5), c(5, "hearts"), c(7)]
    assert validate_play(hand, [c(5), c(5, "hearts")]).kind == "pair"
    assert validate_play(hand, [c(5), c(9)]) is None


def test_turn_and_scores():
    assert next_player(5, 6) == 0
    assert next_player(0, 6, skip=1, direction=-1) == 4
    assert score_round("doudizhu", winner=0, players=3) == [2, -1, -1]
    assert score_round("gouji", winner=2, players=6) == [-1, -1, 5, -1, -1, -1]
    assert set(GAME_MODES) == {"doudizhu", "baohuang", "gouji"}

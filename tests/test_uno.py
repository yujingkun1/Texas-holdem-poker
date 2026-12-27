from game_modes.uno import (
    COLORS,
    UnoCard,
    card_points,
    create_deck,
    draw_cards,
    is_legal,
    new_game,
    play_card,
)


def test_standard_deck_has_108_cards_and_expected_wilds():
    deck = create_deck()
    assert len(deck) == 108
    assert sum(card.value == "wild" for card in deck) == 4
    assert sum(card.value == "wild4" for card in deck) == 4
    assert sum(card.color == color and card.value == "0" for card in deck for color in COLORS) == 4


def test_new_game_deals_seven_and_non_wild_opening():
    state = new_game(["a", "b", "c"], seed=11)
    assert [len(hand) for hand in state.hands] == [7, 7, 7]
    assert not state.top_card.is_wild
    assert len(state.draw_pile) + len(state.discard_pile) + sum(map(len, state.hands)) == 108


def test_wild_requires_chosen_color_and_sets_it():
    state = new_game(["a", "b"], seed=4)
    # Replace the current player's hand with a deterministic wild card.
    state.hands[0] = [UnoCard("wild", "wild")]
    played = play_card(state, 0, 0, chosen_color="green")
    assert played.is_wild
    assert state.chosen_color == "green"


def test_action_cards_apply_turn_and_draw_penalty():
    state = new_game(["a", "b", "c"], seed=3)
    state.hands[0] = [UnoCard("red", "draw2"), UnoCard("red", "9")]
    state.discard_pile = [UnoCard("red", "5")]
    play_card(state, 0, 0)
    assert state.pending_draw == 2
    assert state.current_player == 1
    assert is_legal(UnoCard("blue", "draw2"), state.top_card, state.chosen_color, state.pending_draw)
    drawn = draw_cards(state, 1)
    assert len(drawn) == 3
    assert state.pending_draw == 0


def test_scoring_values():
    assert card_points(UnoCard("red", "9")) == 9
    assert card_points(UnoCard("red", "reverse")) == 20
    assert card_points(UnoCard("wild", "wild4")) == 50

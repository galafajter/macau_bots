import random

from core.card import Suit, Value
from core.player import BalancingPlayer, ChangeSuitPlayer, DualThresholdPlayer, ThresholdPlayer
from tests.helpers import card


def test_threshold_plays_from_the_real_hand_in_aggressive_mode():
    player = ThresholdPlayer("threshold", threshold=5, rng=random.Random(1))
    passive = card(Suit.HEART, Value.FIVE)
    functional = card(Suit.HEART, Value.TWO)
    player.hand = [passive, functional]
    player.evaluate_hand_for_playable_cards(player.hand)

    move = player.make_move()

    assert move == functional
    assert move not in player.hand
    assert passive in player.hand
    assert player.params == {"threshold": 5}


def test_threshold_uses_cautious_mode_above_the_threshold():
    player = ThresholdPlayer("threshold", threshold=0, rng=random.Random(1))
    passive = card(Suit.HEART, Value.FIVE)
    functional = card(Suit.HEART, Value.TWO)
    player.hand = [passive, functional]
    player.evaluate_hand_for_playable_cards(player.hand)

    assert player.make_move() == passive


def test_dual_threshold_records_params_and_removes_the_selected_card():
    player = DualThresholdPlayer("dual", threshold_lb=5, threshold_ub=10, rng=random.Random(2))
    passive = card(Suit.CLUBS, Value.SIX)
    functional = card(Suit.CLUBS, Value.THREE)
    player.hand = [passive, functional]
    player.evaluate_hand_for_playable_cards(player.hand)

    move = player.make_move()

    assert move == functional
    assert len(player.hand) == 1
    assert player.params == {"threshold_lb": 5, "threshold_ub": 10}


def test_balancing_counts_the_full_hand_not_only_playable_cards():
    player = BalancingPlayer("balance", rng=random.Random(3))
    heart = card(Suit.HEART, Value.NINE)
    club = card(Suit.CLUBS, Value.FIVE)
    player.hand = [
        heart,
        card(Suit.HEART, Value.TEN),
        card(Suit.HEART, Value.EIGHT),
        club,
    ]
    player.evaluate_hand_for_playable_cards([heart, club])

    assert player.make_move() == heart


def test_change_suit_uses_the_dominant_remaining_suit():
    player = ChangeSuitPlayer("change", rng=random.Random(4))
    ace = card(Suit.SPADES, Value.ACE)
    player.hand = [
        ace,
        card(Suit.HEART, Value.NINE),
        card(Suit.HEART, Value.TEN),
        card(Suit.CLUBS, Value.FIVE),
    ]
    player.evaluate_hand_for_playable_cards([ace])

    assert player.make_move() == ace
    assert player.make_suit_demand() == Suit.HEART

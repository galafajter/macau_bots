import random

import pytest

from core.card import Suit, Value
from core.game_state import GameState
from core.player import MonteCarloRLPlayer, RLPlayer, RandomPlayer
from core.rl import TabularMonteCarloPolicy, action_key, learning_action_key, observation_key
from tests.helpers import DummyPlayer, card, make_deck


def _state_for(player):
    players = [player, RandomPlayer("opponent", rng=random.Random(2))]
    player.hand = [
        card(Suit.HEART, Value.NINE),
        card(Suit.HEART, Value.TEN),
        card(Suit.CLUBS, Value.FIVE),
    ]
    player.evaluate_hand_for_playable_cards(player.hand[:2])
    players[1].hand = [card(Suit.SPADES, Value.SEVEN)]
    return GameState(
        deck=make_deck([card(Suit.HEART, Value.EIGHT)], [card(Suit.DIAMOND, Value.NINE)]),
        players=players,
        current_player_index=0,
    )


def _observation_state(opponent_card, deck_card):
    player = DummyPlayer("player")
    opponent = DummyPlayer("opponent")
    player.hand = [card(Suit.HEART, Value.NINE), card(Suit.CLUBS, Value.FIVE)]
    player.evaluate_hand_for_playable_cards(player.hand[:1])
    opponent.hand = [opponent_card]
    return GameState(
        deck=make_deck([card(Suit.HEART, Value.EIGHT)], [deck_card]),
        players=[player, opponent],
        current_player_index=0,
    )


def test_observation_uses_public_features_not_hidden_card_identities():
    first = _observation_state(card(Suit.CLUBS, Value.TWO), card(Suit.SPADES, Value.THREE))
    second = _observation_state(card(Suit.DIAMOND, Value.KING), card(Suit.CLUBS, Value.ACE))

    assert observation_key(first, 0) == observation_key(second, 0)
    second.deck.stack_of_placed_cards[0] = card(Suit.HEART, Value.SEVEN)
    assert observation_key(first, 0) == observation_key(second, 0)
    second.deck.stack_of_placed_cards[0] = card(Suit.CLUBS, Value.EIGHT)
    assert observation_key(first, 0) != observation_key(second, 0)


def test_observation_contains_the_available_action_families():
    state = _observation_state(card(Suit.CLUBS, Value.TWO), card(Suit.SPADES, Value.THREE))
    before = observation_key(state, 0)

    state.current_player.evaluate_hand_for_playable_cards([])

    assert "available_action_families" in before
    assert observation_key(state, 0) != before


def test_learning_action_categories_generalize_equivalent_cards():
    state = _observation_state(card(Suit.CLUBS, Value.TWO), card(Suit.SPADES, Value.THREE))

    first = learning_action_key(card(Suit.CLUBS, Value.NINE), state)
    second = learning_action_key(card(Suit.DIAMOND, Value.NINE), state)

    assert first == second
    assert first.startswith("passive_NINE:")


def test_monte_carlo_update_is_first_visit_and_discounts_returns():
    policy = TabularMonteCarloPolicy(alpha=0.5, gamma=0.5)

    result = policy.update_episode([("s", "a"), ("s", "a"), ("s2", "b")], terminal_reward=1.0)

    assert result["updates"] == 2
    assert policy.q_value("s", "a") == 0.125
    assert policy.q_value("s2", "b") == 0.5
    assert policy.visits["s"]["a"] == 1
    assert policy.visits["s2"]["b"] == 1


def test_policy_selection_respects_q_values_and_legal_action_set():
    policy = TabularMonteCarloPolicy()
    policy.set_q_value("state", "a", 1.0)
    policy.set_q_value("state", "b", -1.0)

    assert policy.select_action("state", ["a", "b"], random.Random(1), epsilon=0.0) == "a"
    assert policy.select_action("state", ["a", "b"], random.Random(1), epsilon=1.0) in {"a", "b"}
    with pytest.raises(ValueError):
        policy.select_action("state", [], random.Random(1))


def test_policy_json_roundtrip_preserves_values_and_fingerprint(tmp_path):
    policy = TabularMonteCarloPolicy(alpha=0.2, gamma=0.9)
    policy.set_q_value("state", action_key(card(Suit.HEART, Value.NINE)), 0.75)
    path = tmp_path / "policy.json"

    fingerprint = policy.save(path)
    loaded = TabularMonteCarloPolicy.load(path)

    assert loaded.to_dict() == policy.to_dict()
    assert loaded.fingerprint() == fingerprint
    with pytest.raises(ValueError):
        TabularMonteCarloPolicy.from_dict({"algorithm": "wrong"})
    incompatible = policy.to_dict()
    incompatible["observation"] = "old"
    with pytest.raises(ValueError, match="incompatible"):
        TabularMonteCarloPolicy.from_dict(incompatible)


def test_legacy_rl_player_action_interface_is_preserved():
    player = RLPlayer("legacy", rng=random.Random(1))
    state = _state_for(player)
    selected = player.playable_hand[1]
    player.set_action(1)

    assert player.make_move_with_state(state) == selected
    assert player.get_params() == {}


def test_player_uses_learned_values_for_real_legal_cards():
    policy = TabularMonteCarloPolicy()
    player = MonteCarloRLPlayer("rl", rng=random.Random(6), policy=policy, training=False)
    state = _state_for(player)
    state_key = observation_key(state, 0, player.playable_hand)
    preferred = player.playable_hand[0]
    other = player.playable_hand[1]
    preferred_key = learning_action_key(preferred, state)
    other_key = learning_action_key(other, state)
    policy.set_q_value(state_key, preferred_key, 1.0)
    policy.set_q_value(state_key, other_key, -1.0)

    assert player.make_move_with_state(state) == preferred


def test_training_player_records_only_successful_legal_actions_and_updates():
    policy = TabularMonteCarloPolicy(alpha=1.0)
    player = MonteCarloRLPlayer("rl", rng=random.Random(3), policy=policy, training=True, epsilon=0.0)
    state = _state_for(player)
    legal = list(player.playable_hand)
    player.start_episode()

    move = player.make_move_with_state(state)
    result = player.finish_episode(winner_pos=0, player_index=0)

    assert move in legal
    assert move not in player.hand
    assert result["reward"] == 1.0
    assert result["updates"] == 1
    assert policy.action_count == 1


def test_evaluation_player_does_not_change_policy():
    policy = TabularMonteCarloPolicy()
    policy.set_q_value("state", "a", 1.0)
    before = policy.fingerprint()
    player = MonteCarloRLPlayer("rl", rng=random.Random(4), policy=policy, training=False)
    state = _state_for(player)

    player.make_move_with_state(state)
    result = player.finish_episode(winner_pos=1, player_index=0)

    assert result["updates"] == 0
    assert result["reward"] == -1.0
    assert policy.fingerprint() == before
    assert player.trajectory == []


def test_rl_demand_heuristics_use_the_remaining_hand():
    player = MonteCarloRLPlayer("rl", rng=random.Random(5))
    player.hand = [
        card(Suit.HEART, Value.NINE),
        card(Suit.HEART, Value.TEN),
        card(Suit.CLUBS, Value.FIVE),
        card(Suit.CLUBS, Value.SIX),
        card(Suit.CLUBS, Value.SEVEN),
    ]

    assert player.make_suit_demand() == Suit.CLUBS
    assert player.make_value_demand() in {Value.FIVE, Value.SIX, Value.SEVEN}

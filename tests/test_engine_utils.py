import random

import pytest

from core.card import Suit, Value
from core.engine_utils import (
    apply_action,
    clone_state,
    determinize_state,
    rollout_rewards,
    state_fingerprint,
)
from core.game_state import GameState
from core.macau_game import MacauGame
from core.player import GeneticPlayer, RandomPlayer
from tests.helpers import card, make_deck


def _controlled_state(player=None):
    current = player or RandomPlayer("current", rng=random.Random(1))
    players = [
        current,
        RandomPlayer("second", rng=random.Random(2)),
        RandomPlayer("third", rng=random.Random(3)),
    ]
    current.hand = [card(Suit.HEART, Value.NINE)]
    players[1].hand = [card(Suit.CLUBS, Value.FIVE)]
    players[2].hand = [card(Suit.SPADES, Value.SIX)]
    deck = make_deck(
        [card(Suit.HEART, Value.EIGHT)],
        [card(Suit.DIAMOND, Value.TEN)],
    )
    return GameState(deck=deck, players=players, current_player_index=0)


def test_forced_action_changes_only_the_cloned_state():
    state = _controlled_state()
    played = state.current_player.hand[0]
    source_hand = list(state.current_player.hand)

    result = apply_action(state, played, random.Random(10))

    assert state.current_player.hand == source_hand
    assert result.players[0].hand == []
    assert result.deck.top_stack_card == played


def test_forced_pass_draws_without_touching_the_source():
    state = _controlled_state()
    state.current_player.hand.append(card(Suit.HEART, Value.TEN))
    source_hand = list(state.current_player.hand)

    result = apply_action(state, None, random.Random(11))

    assert state.current_player.hand == source_hand
    assert len(result.players[0].hand) == len(source_hand) + 1


def test_forced_illegal_action_is_rejected():
    state = _controlled_state()
    illegal = card(Suit.CLUBS, Value.FIVE)

    with pytest.raises(ValueError, match="not legal"):
        apply_action(state, illegal, random.Random(12))


def test_forced_pass_still_resolves_the_lucky_card_and_pending_war():
    state = _controlled_state()
    state.deck.stack_of_placed_cards = [card(Suit.HEART, Value.TWO)]
    state.deck.drawing_cards = [card(Suit.CLUBS, Value.FIVE), card(Suit.DIAMOND, Value.SIX)]
    state.effect_active = True
    state.cards_to_draw = 2

    result = apply_action(state, None, random.Random(13))

    assert result.lucky_drawn is True
    assert len(result.players[0].hand) == 3
    assert result.cards_to_draw == 0
    assert len(state.players[0].hand) == 1
    assert len(state.deck.drawing_cards) == 2


def test_clone_has_independent_mutable_containers_and_random_players():
    source = _controlled_state(GeneticPlayer("genetic", rng=random.Random(4)))
    cloned = clone_state(source, random.Random(5))

    cloned.players[0].hand.clear()
    cloned.deck.drawing_cards.clear()
    cloned.blocked_turns_per_player[1] = 2

    assert len(source.players[0].hand) == 1
    assert len(source.deck.drawing_cards) == 1
    assert source.blocked_turns_per_player == {}
    assert isinstance(cloned.players[0], RandomPlayer)


def test_determinization_preserves_visible_cards_and_all_52_cards():
    for viewer in range(3):
        players = [RandomPlayer(str(index), rng=random.Random(index)) for index in range(3)]
        game = MacauGame(players, 4, rng=random.Random(100 + viewer), starting_player=viewer)
        state = game.game_state
        assert state.current_player_index == viewer
        visible_hand = list(state.players[viewer].hand)
        visible_stack = list(state.deck.stack_of_placed_cards)

        world = determinize_state(state, viewer, random.Random(200 + viewer))

        assert world.players[viewer].hand == visible_hand
        assert world.deck.stack_of_placed_cards == visible_stack
        assert [len(player.hand) for player in world.players] == [len(player.hand) for player in state.players]
        cards = [card for player in world.players for card in player.hand]
        cards += world.deck.drawing_cards + world.deck.stack_of_placed_cards
        keys = [(card.suit, card.value) for card in cards]
        assert len(keys) == 52
        assert len(set(keys)) == 52


def test_rollout_returns_a_reward_for_every_player():
    players = [RandomPlayer(str(index), rng=random.Random(index)) for index in range(3)]
    state = MacauGame(players, 3, rng=random.Random(20)).game_state

    rewards = rollout_rewards(state, random.Random(21), max_moves=8)

    assert len(rewards) == 3
    assert all(0.0 <= reward <= 1.0 for reward in rewards)


def test_fingerprint_changes_when_state_changes():
    state = _controlled_state()
    before = state_fingerprint(state)

    assert state_fingerprint(state) == before
    state.players[0].draw_card(card(Suit.CLUBS, Value.SEVEN))
    assert state_fingerprint(state) != before

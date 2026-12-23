import random

import pytest

from core.card import Suit, Value
from core.game_state import GameState
from core.mcts import MCTSSearch
from core.macau_game import MacauGame
from core.player import BayesianPlayer, GeneticPlayer, MCTSPlayer, RandomPlayer
from tests.helpers import NullLogger, card, make_deck


ADVANCED_CASES = [
    (BayesianPlayer, {"rollouts": 1, "rollout_moves": 3}),
    (GeneticPlayer, {"population_size": 4, "generations": 1, "elite_size": 1}),
    (MCTSPlayer, {"simulations": 4, "max_depth": 1, "rollout_moves": 3}),
]


def _state_for(player):
    players = [
        player,
        RandomPlayer("second", rng=random.Random(2)),
        RandomPlayer("third", rng=random.Random(3)),
    ]
    player.hand = [
        card(Suit.HEART, Value.NINE),
        card(Suit.HEART, Value.TEN),
        card(Suit.CLUBS, Value.FIVE),
    ]
    player.evaluate_hand_for_playable_cards(player.hand[:2])
    players[1].hand = [card(Suit.CLUBS, Value.SIX)]
    players[2].hand = [card(Suit.SPADES, Value.SEVEN)]
    deck = make_deck(
        [card(Suit.HEART, Value.EIGHT)],
        [card(Suit.DIAMOND, Value.NINE)],
    )
    return GameState(deck=deck, players=players, current_player_index=0)


@pytest.mark.parametrize("player_class,kwargs", ADVANCED_CASES)
def test_advanced_strategy_returns_a_legal_move_without_mutating_opponents(player_class, kwargs):
    player = player_class("advanced", rng=random.Random(10), **kwargs)
    state = _state_for(player)
    legal_cards = list(player.playable_hand)
    opponents_before = [list(other.hand) for other in state.players[1:]]
    deck_before = list(state.deck.drawing_cards)

    move = player.make_move_with_state(state)

    assert move is None or move in legal_cards
    if move is not None:
        assert move not in player.hand
    assert [other.hand for other in state.players[1:]] == opponents_before
    assert state.deck.drawing_cards == deck_before
    assert player.params


@pytest.mark.parametrize("player_class,kwargs", ADVANCED_CASES)
def test_advanced_strategy_is_reproducible_with_injected_rng(player_class, kwargs):
    first_player = player_class("advanced", rng=random.Random(77), **kwargs)
    second_player = player_class("advanced", rng=random.Random(77), **kwargs)
    first_state = _state_for(first_player)
    second_state = _state_for(second_player)

    first_move = first_player.make_move_with_state(first_state)
    second_move = second_player.make_move_with_state(second_state)

    assert first_move == second_move
    assert [card.suit for card in first_player.hand] == [card.suit for card in second_player.hand]
    assert [card.value for card in first_player.hand] == [card.value for card in second_player.hand]


def test_mcts_prefers_an_immediate_win_over_passing():
    players = [
        RandomPlayer("root", rng=random.Random(1)),
        RandomPlayer("second", rng=random.Random(2)),
        RandomPlayer("third", rng=random.Random(3)),
    ]
    winning_card = card(Suit.HEART, Value.NINE)
    players[0].hand = [winning_card]
    players[1].hand = [card(Suit.CLUBS, Value.FIVE), card(Suit.CLUBS, Value.SIX)]
    players[2].hand = [card(Suit.SPADES, Value.SEVEN), card(Suit.SPADES, Value.EIGHT)]
    state = GameState(
        make_deck([card(Suit.HEART, Value.EIGHT)], [card(Suit.DIAMOND, Value.TEN)]),
        players,
        0,
    )

    action = MCTSSearch(
        simulations=32,
        max_depth=1,
        rollout_moves=2,
        determinize=False,
    ).search(state, 0, random.Random(9))

    assert action == winning_card


@pytest.mark.parametrize("player_class,kwargs", ADVANCED_CASES)
def test_advanced_strategy_runs_inside_a_complete_game(player_class, kwargs):
    players = [
        player_class("advanced", rng=random.Random(30), **kwargs),
        RandomPlayer("second", rng=random.Random(31)),
        RandomPlayer("third", rng=random.Random(32)),
    ]
    game = MacauGame(players, 2, rng=random.Random(33))

    result = game.play(NullLogger())

    assert isinstance(result, str)
    cards = [card for player in players for card in player.hand]
    cards += game.game_state.deck.drawing_cards + game.game_state.deck.stack_of_placed_cards
    assert len(cards) == 52

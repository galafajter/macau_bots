from abc import ABC, abstractmethod
from collections import Counter
import random
from typing import List, Optional

from core import rules
from core.card import Card, Suit, Value


class Player(ABC):
    def __init__(self, name: str, rng=None):
        self.name = name
        self.hand: List[Card] = []
        self.playable_hand: List[Card] = []
        self.params: dict = {}
        self.rng = rng if rng is not None else random

    def __str__(self):
        return f"{self.__class__.__name__}: {self.name}"

    def __repr__(self):
        return f"{self.__class__.__name__}: {self.name}"

    def set_rng(self, rng):
        self.rng = rng

    def _choice(self, values):
        values = list(values)
        return self.rng.choice(values) if values else None

    def _derive_rng(self):
        return random.Random(self.rng.randrange(0, 1 << 63))

    def _state_index(self, state) -> int:
        for index, player in enumerate(state.players):
            if player is self:
                return index
        return state.current_player_index

    def _play_selected(self, action: Optional[Card]) -> Optional[Card]:
        if action is None:
            return None
        card = next((candidate for candidate in self.playable_hand if candidate == action), None)
        if card is None:
            raise ValueError(f"Selected card is not playable for {self.name}: {action}")
        return self.play_card(card)

    def get_strategy_name(self):
        return self.__class__.__name__

    def get_params(self):
        return self.params

    def draw_card(self, card: Card):
        self.hand.append(card)

    def evaluate_hand_for_playable_cards(self, playable_cards: List[Card]):
        self.playable_hand = [card for card in self.hand if card in playable_cards]

    def make_value_demand(self) -> Value:
        return self._choice([Value.FIVE, Value.SIX, Value.SEVEN, Value.EIGHT, Value.NINE, Value.TEN])

    def make_suit_demand(self) -> Suit:
        return self._choice(list(Suit))

    def play_card(self, card: Card) -> Optional[Card]:
        if card in self.hand:
            self.hand.remove(card)
            return card
        return None

    def make_move_with_state(self, state) -> Optional[Card]:
        return self.make_move()

    def _play_random(self) -> Optional[Card]:
        card = self._choice(self.playable_hand)
        return self.play_card(card) if card is not None else None

    def _play_aggressive(self) -> Optional[Card]:
        functional = [card for card in self.playable_hand if rules.is_functional(card)]
        card = self._choice(functional or self.playable_hand)
        return self.play_card(card) if card is not None else None

    def _play_cautious(self) -> Optional[Card]:
        passive = [card for card in self.playable_hand if not rules.is_functional(card)]
        card = self._choice(passive or self.playable_hand)
        return self.play_card(card) if card is not None else None

    @abstractmethod
    def make_move(self) -> Optional[Card]:
        raise NotImplementedError


class RandomPlayer(Player):
    def make_move(self) -> Optional[Card]:
        return self._play_random()


class AggressivePlayer(Player):
    def __init__(self, name: str, rng=None):
        super().__init__(name, rng=rng)
        self.aggressive_cards = rules.functional_cards()

    def make_move(self) -> Optional[Card]:
        return self._play_aggressive()


class CautiousPlayer(Player):
    def __init__(self, name: str, rng=None):
        super().__init__(name, rng=rng)
        self.cautious_cards = rules.nonfunctional_cards()

    def make_move(self) -> Optional[Card]:
        return self._play_cautious()


class ThresholdPlayer(Player):
    def __init__(self, name: str, threshold: int = 3, rng=None):
        super().__init__(name, rng=rng)
        if threshold < 0:
            raise ValueError("Threshold must be non-negative")
        self.threshold = threshold
        self.params = {"threshold": threshold}

    def make_move(self) -> Optional[Card]:
        if not self.playable_hand:
            return None
        if len(self.hand) <= self.threshold:
            return self._play_aggressive()
        return self._play_cautious()


class DualThresholdPlayer(Player):
    def __init__(self, name: str, threshold_lb: int = 3, threshold_ub: int = 10, rng=None):
        super().__init__(name, rng=rng)
        if threshold_lb < 0 or threshold_ub < 0:
            raise ValueError("Thresholds must be non-negative")
        if threshold_lb > threshold_ub:
            raise ValueError("Upper bound threshold must be larger than lower bound threshold")
        self.threshold_lb = threshold_lb
        self.threshold_ub = threshold_ub
        self.params = {"threshold_lb": threshold_lb, "threshold_ub": threshold_ub}

    def make_move(self) -> Optional[Card]:
        if not self.playable_hand:
            return None
        if len(self.hand) <= self.threshold_lb or len(self.hand) >= self.threshold_ub:
            return self._play_aggressive()
        return self._play_cautious()


class BalancingPlayer(Player):
    def make_move(self) -> Optional[Card]:
        if not self.playable_hand:
            return None
        frequency = Counter(card.suit for card in self.hand)
        if not frequency:
            frequency = Counter(card.suit for card in self.playable_hand)
        playable_suits = {card.suit for card in self.playable_hand}
        highest_frequency = max(frequency[suit] for suit in playable_suits)
        candidates = [card for card in self.playable_hand if frequency[card.suit] == highest_frequency]
        return self.play_card(self._choice(candidates))


class ChangeSuitPlayer(Player):
    def make_move(self) -> Optional[Card]:
        if not self.playable_hand:
            return None
        aces = [card for card in self.playable_hand if card.value == Value.ACE]
        if aces and self._has_dominant_suit():
            return self.play_card(self._choice(aces))
        return self._play_random()

    def make_suit_demand(self) -> Suit:
        frequency = Counter(card.suit for card in self.hand)
        if not frequency:
            return self._choice(list(Suit))
        highest_frequency = max(frequency.values())
        dominant_suits = [suit for suit in Suit if frequency[suit] == highest_frequency]
        return self._choice(dominant_suits)

    def _has_dominant_suit(self) -> bool:
        frequency = Counter(card.suit for card in self.hand if card.value != Value.ACE)
        if not frequency:
            return False
        highest_frequency = max(frequency.values())
        return list(frequency.values()).count(highest_frequency) == 1


class BayesianPlayer(Player):
    def __init__(
        self,
        name: str,
        rng=None,
        alpha: float = 1.0,
        beta: float = 1.0,
        rollouts: int = 2,
        rollout_moves: int = 24,
        thompson: bool = False,
    ):
        super().__init__(name, rng=rng)
        if alpha <= 0 or beta <= 0:
            raise ValueError("alpha and beta must be positive")
        if rollouts < 1 or rollout_moves < 0:
            raise ValueError("rollouts must be positive and rollout_moves non-negative")
        self.alpha = alpha
        self.beta = beta
        self.rollouts = rollouts
        self.rollout_moves = rollout_moves
        self.thompson = thompson
        self.params = {
            "alpha": alpha,
            "beta": beta,
            "rollouts": rollouts,
            "rollout_moves": rollout_moves,
            "thompson": thompson,
        }

    def make_move(self) -> Optional[Card]:
        return self._play_random()

    def make_move_with_state(self, state) -> Optional[Card]:
        if not self.playable_hand:
            return None
        if len(self.playable_hand) == 1:
            return self.play_card(self.playable_hand[0])
        from core.bayesian import bayesian_action

        action = bayesian_action(
            state,
            self._state_index(state),
            self._derive_rng(),
            list(self.playable_hand),
            alpha=self.alpha,
            beta=self.beta,
            rollouts=self.rollouts,
            rollout_moves=self.rollout_moves,
            thompson=self.thompson,
        )
        return self._play_selected(action)


class GeneticPlayer(Player):
    def __init__(
        self,
        name: str,
        rng=None,
        population_size: int = 8,
        generations: int = 3,
        mutation_rate: float = 0.15,
        elite_size: int = 2,
        rollouts: int = 0,
        rollout_moves: int = 20,
    ):
        super().__init__(name, rng=rng)
        if population_size < 1 or generations < 0:
            raise ValueError("population_size must be positive and generations non-negative")
        if not 0.0 <= mutation_rate <= 1.0:
            raise ValueError("mutation_rate must be between 0 and 1")
        if not 1 <= elite_size <= population_size:
            raise ValueError("elite_size must be between 1 and population_size")
        if rollouts < 0 or rollout_moves < 0:
            raise ValueError("rollouts and rollout_moves must be non-negative")
        self.population_size = population_size
        self.generations = generations
        self.mutation_rate = mutation_rate
        self.elite_size = elite_size
        self.rollouts = rollouts
        self.rollout_moves = rollout_moves
        self.params = {
            "population_size": population_size,
            "generations": generations,
            "mutation_rate": mutation_rate,
            "elite_size": elite_size,
            "rollouts": rollouts,
            "rollout_moves": rollout_moves,
        }

    def make_move(self) -> Optional[Card]:
        return self._play_random()

    def make_move_with_state(self, state) -> Optional[Card]:
        if not self.playable_hand:
            return None
        if len(self.playable_hand) == 1:
            return self.play_card(self.playable_hand[0])
        from core.genetic_search import genetic_action

        action = genetic_action(
            state,
            self._state_index(state),
            self._derive_rng(),
            list(self.playable_hand),
            population_size=self.population_size,
            generations=self.generations,
            mutation_rate=self.mutation_rate,
            elite_size=self.elite_size,
            rollouts=self.rollouts,
            rollout_moves=self.rollout_moves,
        )
        return self._play_selected(action)


class MCTSPlayer(Player):
    def __init__(
        self,
        name: str,
        rng=None,
        simulations: int = 16,
        max_depth: int = 2,
        rollout_moves: int = 40,
        exploration: float = 1.4,
        determinize: bool = True,
    ):
        super().__init__(name, rng=rng)
        if simulations < 1 or max_depth < 1 or rollout_moves < 0 or exploration < 0:
            raise ValueError("Invalid MCTS budget")
        self.simulations = simulations
        self.max_depth = max_depth
        self.rollout_moves = rollout_moves
        self.exploration = exploration
        self.determinize = determinize
        self.params = {
            "simulations": simulations,
            "max_depth": max_depth,
            "rollout_moves": rollout_moves,
            "exploration": exploration,
            "determinize": determinize,
        }

    def make_move(self) -> Optional[Card]:
        return self._play_random()

    def make_move_with_state(self, state) -> Optional[Card]:
        if not self.playable_hand:
            return None
        from core.mcts import mcts_action

        action = mcts_action(
            state,
            self._state_index(state),
            self._derive_rng(),
            simulations=self.simulations,
            max_depth=self.max_depth,
            rollout_moves=self.rollout_moves,
            exploration=self.exploration,
            determinize=self.determinize,
        )
        return self._play_selected(action)


class RLPlayer(Player):
    def __init__(self, name: str, rng=None):
        super().__init__(name, rng=rng)
        self._pending_action: int = 0

    def set_action(self, action: int):
        self._pending_action = action

    def make_move(self) -> Optional[Card]:
        if not self.playable_hand or self._pending_action >= len(self.playable_hand):
            return None
        return self.play_card(self.playable_hand[self._pending_action])

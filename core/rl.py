from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from pathlib import Path
from typing import Iterable, Mapping

from core import rules
from core.card import Card, Suit, Value


POLICY_ALGORITHM = "tabular-monte-carlo"
POLICY_VERSION = 1
OBSERVATION_VERSION = "public-tabular-v4"
ACTION_SPACE_VERSION = "legal-card-category-v1"


def _canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _small_bucket(value: int) -> int:
    return min(max(value, 0), 2)


def _hand_bucket(value: int) -> str:
    if value <= 0:
        return "0"
    if value <= 2:
        return "1-2"
    if value <= 5:
        return "3-5"
    return "6+"


def _war_bucket(value: int) -> str:
    if value <= 0:
        return "0"
    if value <= 2:
        return "1-2"
    if value <= 5:
        return "3-5"
    return "6+"


def _top_rank_group(card: Card | None) -> str | None:
    if card is None:
        return None
    if card.value in (Value.TWO, Value.THREE, Value.FOUR):
        return "low"
    if card.value in (Value.JACK, Value.QUEEN, Value.KING, Value.ACE):
        return "high"
    return "middle"


def action_key(card: Card) -> str:
    return f"{card.value.name}_{card.suit.name}"


def action_family(card: Card) -> str:
    if not rules.is_functional(card):
        return "passive"
    families = {
        Value.TWO: "war",
        Value.THREE: "war",
        Value.FOUR: "block",
        Value.JACK: "value_demand",
        Value.QUEEN: "queen",
        Value.KING: "king_war",
        Value.ACE: "suit_demand",
    }
    return families[card.value]


def learning_action_key(card: Card, state) -> str:
    stack = state.deck.stack_of_placed_cards
    top_card = stack[-1] if stack else None
    if top_card is None:
        match = "none"
    elif card.suit == top_card.suit and card.value == top_card.value:
        match = "both"
    elif card.suit == top_card.suit:
        match = "suit"
    elif card.value == top_card.value:
        match = "rank"
    else:
        match = "other"

    if not rules.is_functional(card):
        category = f"passive_{card.value.name}"
    elif card.value == Value.KING:
        category = f"king_{card.suit.name}"
    else:
        category = card.value.name.lower()
    return f"{category}:{match}"


def observation_key(state, player_index: int, playable_hand: Iterable[Card] | None = None) -> str:
    if not 0 <= player_index < len(state.players):
        raise ValueError("player_index must point to an existing player")
    player = state.players[player_index]
    playable = list(player.playable_hand if playable_hand is None else playable_hand)
    stack = state.deck.stack_of_placed_cards
    top_card = stack[-1] if stack else None
    player_count = len(state.players)
    direction = state.turn_direction
    opponent_hand_sizes = [
        _small_bucket(len(state.players[(player_index + direction * offset) % player_count].hand))
        for offset in range(1, player_count)
    ]
    suit_counts = Counter(card.suit for card in player.hand)
    if suit_counts:
        highest_frequency = max(suit_counts.values())
        dominant = [suit for suit in Suit if suit_counts[suit] == highest_frequency]
        dominant_suit = dominant[0].name if len(dominant) == 1 else "tie"
    else:
        dominant_suit = "empty"
    deck_size = len(state.deck.drawing_cards)
    deck_state = "empty" if deck_size == 0 else "low" if deck_size <= 5 else "many"
    payload = {
        "version": OBSERVATION_VERSION,
        "player_count": player_count,
        "hand_size": _hand_bucket(len(player.hand)),
        "dominant_suit": dominant_suit,
        "suit_diversity": _small_bucket(len(suit_counts)),
        "functional_cards": _small_bucket(sum(rules.is_functional(card) for card in player.hand)),
        "playable_cards": _small_bucket(len(playable)),
        "available_action_families": sorted({action_family(card) for card in playable}),
        "top_rank_group": _top_rank_group(top_card),
        "top_suit": top_card.suit.name if top_card is not None else None,
        "deck_state": deck_state,
        "stack_state": "single" if len(stack) <= 1 else "multiple",
        "opponent_hand_sizes": opponent_hand_sizes,
        "effect_active": state.effect_active,
        "execute_effect": state.execute_effect,
        "cards_to_draw": _war_bucket(state.cards_to_draw),
        "block_count": _small_bucket(state.block_count),
        "demanded_suit": state.demanded_suit.name if state.demanded_suit is not None else None,
        "demanded_value": state.demanded_value.name if state.demanded_value is not None else None,
        "demand_turns_left": _small_bucket(state.demand_turns_left),
        "turn_direction": direction,
        "blocked_turns": bool(state.blocked_turns_per_player),
    }
    return _canonical_json(payload)


def episode_reward(winner_pos: int | None, player_index: int) -> float:
    if winner_pos is None:
        return 0.0
    return 1.0 if winner_pos == player_index else -1.0


class TabularMonteCarloPolicy:
    def __init__(self, alpha: float = 0.1, gamma: float = 1.0, initial_q: float = 0.0):
        if not 0.0 < alpha <= 1.0:
            raise ValueError("alpha must be in (0, 1]")
        if not 0.0 <= gamma <= 1.0:
            raise ValueError("gamma must be in [0, 1]")
        if not math.isfinite(initial_q):
            raise ValueError("initial_q must be finite")
        self.alpha = float(alpha)
        self.gamma = float(gamma)
        self.initial_q = float(initial_q)
        self.q_values: dict[str, dict[str, float]] = {}
        self.visits: dict[str, dict[str, int]] = {}

    @property
    def state_count(self) -> int:
        return len(self.q_values)

    @property
    def action_count(self) -> int:
        return sum(len(actions) for actions in self.q_values.values())

    def q_value(self, state_key: str, action: str) -> float:
        return self.q_values.get(state_key, {}).get(action, self.initial_q)

    def set_q_value(self, state_key: str, action: str, value: float) -> None:
        if not math.isfinite(value):
            raise ValueError("Q value must be finite")
        self.q_values.setdefault(state_key, {})[action] = float(value)
        self.visits.setdefault(state_key, {}).setdefault(action, 0)

    def select_action(self, state_key: str, actions: Iterable[str], rng, epsilon: float = 0.0) -> str:
        if not 0.0 <= epsilon <= 1.0:
            raise ValueError("epsilon must be in [0, 1]")
        unique_actions = list(dict.fromkeys(actions))
        if not unique_actions:
            raise ValueError("At least one action is required")
        if epsilon > 0.0 and rng.random() < epsilon:
            return rng.choice(unique_actions)
        values = {action: self.q_value(state_key, action) for action in unique_actions}
        best_value = max(values.values())
        best_actions = [action for action in unique_actions if values[action] == best_value]
        return rng.choice(best_actions)

    def update_episode(self, trajectory: list[tuple[str, str]], terminal_reward: float) -> dict:
        if not math.isfinite(terminal_reward):
            raise ValueError("terminal_reward must be finite")
        if not trajectory:
            return {"updates": 0, "q_states": self.state_count, "q_actions": self.action_count}

        returns = [0.0] * len(trajectory)
        running_return = float(terminal_reward)
        for index in range(len(trajectory) - 1, -1, -1):
            returns[index] = running_return
            running_return *= self.gamma

        visited: set[tuple[str, str]] = set()
        updates = 0
        for (state_key, action), episode_return in zip(trajectory, returns):
            transition = (state_key, action)
            if transition in visited:
                continue
            visited.add(transition)
            old_value = self.q_value(state_key, action)
            new_value = old_value + self.alpha * (episode_return - old_value)
            self.q_values.setdefault(state_key, {})[action] = new_value
            state_visits = self.visits.setdefault(state_key, {})
            state_visits[action] = state_visits.get(action, 0) + 1
            updates += 1
        return {"updates": updates, "q_states": self.state_count, "q_actions": self.action_count}

    def to_dict(self) -> dict:
        return {
            "algorithm": POLICY_ALGORITHM,
            "version": POLICY_VERSION,
            "observation": OBSERVATION_VERSION,
            "action_space": ACTION_SPACE_VERSION,
            "params": {
                "alpha": self.alpha,
                "gamma": self.gamma,
                "initial_q": self.initial_q,
            },
            "q_values": {state: dict(actions) for state, actions in self.q_values.items()},
            "visits": {state: dict(actions) for state, actions in self.visits.items()},
        }

    @classmethod
    def from_dict(cls, payload: Mapping) -> TabularMonteCarloPolicy:
        if payload.get("algorithm") != POLICY_ALGORITHM or payload.get("version") != POLICY_VERSION:
            raise ValueError("Unsupported RL policy format")
        if payload.get("observation") != OBSERVATION_VERSION or payload.get("action_space") != ACTION_SPACE_VERSION:
            raise ValueError("Policy observation or action space is incompatible")
        params = payload.get("params")
        if not isinstance(params, Mapping):
            raise ValueError("Policy params are missing")
        policy = cls(
            alpha=params["alpha"],
            gamma=params["gamma"],
            initial_q=params.get("initial_q", 0.0),
        )
        q_values = payload.get("q_values", {})
        visits = payload.get("visits", {})
        if not isinstance(q_values, Mapping) or not isinstance(visits, Mapping):
            raise ValueError("Invalid Q-table format")
        for state, actions in q_values.items():
            if not isinstance(state, str) or not isinstance(actions, Mapping):
                raise ValueError("Invalid Q-table state")
            for action, value in actions.items():
                if not isinstance(action, str) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    raise ValueError("Invalid Q-table value")
                policy.set_q_value(state, action, float(value))
        for state, actions in visits.items():
            if not isinstance(state, str) or not isinstance(actions, Mapping):
                raise ValueError("Invalid visit table")
            for action, count in actions.items():
                if not isinstance(action, str) or not isinstance(count, int) or count < 0:
                    raise ValueError("Invalid visit count")
                policy.visits.setdefault(state, {})[action] = count
        return policy

    def fingerprint(self) -> str:
        return hashlib.sha256(_canonical_json(self.to_dict()).encode("utf-8")).hexdigest()

    def save(self, path: str | Path) -> str:
        output_path = Path(path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(_canonical_json(self.to_dict()) + "\n", encoding="utf-8")
        return self.fingerprint()

    @classmethod
    def load(cls, path: str | Path) -> TabularMonteCarloPolicy:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(payload, Mapping):
            raise ValueError("Policy file must contain a JSON object")
        return cls.from_dict(payload)

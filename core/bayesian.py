from typing import Optional

from core.card import Card
from core.engine_utils import evaluate_action
from core.game_state import GameState


def bayesian_action(
    state: GameState,
    root_index: int,
    rng,
    actions: list[Optional[Card]],
    alpha: float = 1.0,
    beta: float = 1.0,
    rollouts: int = 2,
    rollout_moves: int = 24,
    thompson: bool = False,
) -> Optional[Card]:
    if alpha <= 0 or beta <= 0:
        raise ValueError("alpha and beta must be positive")
    if rollouts < 1:
        raise ValueError("rollouts must be positive")
    if rollout_moves < 0:
        raise ValueError("rollout_moves must be non-negative")
    if not actions:
        return None

    scored_actions = []
    for action in actions:
        reward = evaluate_action(
            state,
            action,
            root_index,
            rng,
            rollouts=rollouts,
            max_moves=rollout_moves,
            determinize=True,
        )
        successes = reward * rollouts
        failures = rollouts - successes
        posterior_alpha = alpha + successes
        posterior_beta = beta + failures
        score = (
            rng.betavariate(posterior_alpha, posterior_beta)
            if thompson
            else posterior_alpha / (posterior_alpha + posterior_beta)
        )
        scored_actions.append((score, action))

    best_score = max(score for score, _ in scored_actions)
    best_actions = [action for score, action in scored_actions if score == best_score]
    return rng.choice(best_actions)

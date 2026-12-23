import math
from dataclasses import dataclass, field
from typing import Optional

from core.card import Card
from core.engine_utils import (
    apply_action,
    clone_state,
    determinize_state,
    legal_actions,
    rollout_rewards,
    terminal_rewards,
)
from core.game_state import GameState


@dataclass
class MCTSNode:
    state: GameState
    parent: Optional["MCTSNode"] = None
    action: Optional[Card] = None
    depth: int = 0
    children: list["MCTSNode"] = field(default_factory=list)
    untried_actions: list[Optional[Card]] = field(default_factory=list)
    visits: int = 0
    value_sums: list[float] = field(default_factory=list)

    def __post_init__(self):
        if not self.value_sums:
            self.value_sums = [0.0 for _ in self.state.players]

    def mean_value(self, player_index: int) -> float:
        return self.value_sums[player_index] / self.visits if self.visits else 0.0


class MCTSSearch:
    def __init__(
        self,
        simulations: int = 16,
        max_depth: int = 2,
        rollout_moves: int = 40,
        exploration: float = 1.4,
        determinize: bool = True,
    ):
        if simulations < 1:
            raise ValueError("simulations must be positive")
        if max_depth < 1:
            raise ValueError("max_depth must be positive")
        if rollout_moves < 0:
            raise ValueError("rollout_moves must be non-negative")
        if exploration < 0:
            raise ValueError("exploration must be non-negative")
        self.simulations = simulations
        self.max_depth = max_depth
        self.rollout_moves = rollout_moves
        self.exploration = exploration
        self.determinize = determinize

    def search(self, state: GameState, root_index: int, rng) -> Optional[Card]:
        if not 0 <= root_index < len(state.players):
            raise ValueError("root_index must point to an existing player")
        if state.current_player_index != root_index:
            raise ValueError("root_index must be the current player")
        root_state = determinize_state(state, root_index, rng) if self.determinize else clone_state(state, rng)
        actions = legal_actions(root_state, include_pass=True)
        if not actions:
            return None
        if len(actions) == 1:
            return actions[0]

        root = MCTSNode(state=root_state, untried_actions=list(actions))
        for _ in range(self.simulations):
            self._simulate(root, rng)
        if not root.children:
            return rng.choice(actions)

        best_visits = max(child.visits for child in root.children)
        candidates = [child for child in root.children if child.visits == best_visits]
        best_value = max(child.mean_value(root_index) for child in candidates)
        candidates = [child for child in candidates if child.mean_value(root_index) == best_value]
        return rng.choice(candidates).action

    def _simulate(self, root: MCTSNode, rng) -> None:
        node = root
        path = [root]
        while terminal_rewards(node.state) is None and node.depth < self.max_depth:
            if node.untried_actions:
                action_index = rng.randrange(len(node.untried_actions))
                action = node.untried_actions.pop(action_index)
                next_state = apply_action(node.state, action, rng)
                child = MCTSNode(
                    state=next_state,
                    parent=node,
                    action=action,
                    depth=node.depth + 1,
                    untried_actions=legal_actions(next_state, include_pass=True),
                )
                node.children.append(child)
                node = child
                path.append(node)
                break
            if not node.children:
                break
            node = self._select_child(node, rng)
            path.append(node)

        rewards = terminal_rewards(node.state)
        if rewards is None:
            rewards = rollout_rewards(node.state, rng, self.rollout_moves)
        for visited_node in path:
            visited_node.visits += 1
            for index, reward in enumerate(rewards):
                visited_node.value_sums[index] += reward

    def _select_child(self, node: MCTSNode, rng) -> MCTSNode:
        unvisited = [child for child in node.children if child.visits == 0]
        if unvisited:
            return rng.choice(unvisited)
        player_index = node.state.current_player_index
        log_visits = math.log(max(node.visits, 1))

        def score(child: MCTSNode) -> float:
            exploitation = child.mean_value(player_index)
            exploration = self.exploration * math.sqrt(log_visits / child.visits)
            return exploitation + exploration

        best_score = max(score(child) for child in node.children)
        candidates = [child for child in node.children if score(child) == best_score]
        return rng.choice(candidates)


def mcts_action(
    state: GameState,
    root_index: int,
    rng,
    simulations: int = 16,
    max_depth: int = 2,
    rollout_moves: int = 40,
    exploration: float = 1.4,
    determinize: bool = True,
) -> Optional[Card]:
    return MCTSSearch(
        simulations=simulations,
        max_depth=max_depth,
        rollout_moves=rollout_moves,
        exploration=exploration,
        determinize=determinize,
    ).search(state, root_index, rng)

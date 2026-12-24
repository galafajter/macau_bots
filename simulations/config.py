import hashlib
import json
from dataclasses import dataclass, field
from itertools import combinations, permutations, product
from typing import Iterable, Mapping, Sequence

from core.player import (
    AggressivePlayer,
    BalancingPlayer,
    BayesianPlayer,
    CautiousPlayer,
    ChangeSuitPlayer,
    DualThresholdPlayer,
    GeneticPlayer,
    MCTSPlayer,
    MonteCarloRLPlayer,
    RandomPlayer,
    ThresholdPlayer,
)


RULES_VERSION = "macau-rules-v1"
SIMULATION_VERSION = "1"
STRATEGY_REGISTRY: dict[str, type] = {
    "Cautious": CautiousPlayer,
    "Aggressive": AggressivePlayer,
    "Random": RandomPlayer,
    "Threshold": ThresholdPlayer,
    "DualThreshold": DualThresholdPlayer,
    "Balancing": BalancingPlayer,
    "ChangeSuit": ChangeSuitPlayer,
    "Bayesian": BayesianPlayer,
    "Genetic": GeneticPlayer,
    "MCTS": MCTSPlayer,
    "RL": MonteCarloRLPlayer,
}


def canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def stable_hash(value) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class PlayerSpec:
    strategy: str
    params: Mapping = field(default_factory=dict)
    name: str | None = None

    def __post_init__(self):
        if self.strategy not in STRATEGY_REGISTRY:
            raise ValueError(f"Unknown strategy: {self.strategy}")
        if not isinstance(self.params, Mapping):
            raise TypeError("params must be a mapping")
        params = dict(self.params)
        if self.strategy == "RL" and params.get("policy_path") is not None:
            from core.rl import TabularMonteCarloPolicy

            policy = TabularMonteCarloPolicy.load(params["policy_path"])
            fingerprint = policy.fingerprint()
            if params.get("policy_sha256") not in (None, fingerprint):
                raise ValueError("policy_sha256 does not match the policy file")
            params["policy_sha256"] = fingerprint
        object.__setattr__(self, "params", params)
        canonical_json(self.params)

    def to_dict(self) -> dict:
        payload = {"strategy": self.strategy, "params": dict(self.params)}
        if self.name is not None:
            payload["name"] = self.name
        return payload


@dataclass(frozen=True)
class SimulationConfig:
    players: tuple[PlayerSpec, ...]
    cards: int = 5
    rules_version: str = RULES_VERSION
    config_id: str = ""

    def __post_init__(self):
        object.__setattr__(self, "players", tuple(self.players))
        if len(self.players) < 2:
            raise ValueError("A simulation config needs at least two players")
        if self.cards < 1:
            raise ValueError("cards must be positive")
        if not self.rules_version:
            raise ValueError("rules_version must not be empty")
        calculated_id = stable_hash(self.payload())
        if self.config_id and self.config_id != calculated_id:
            raise ValueError("config_id does not match the config payload")
        object.__setattr__(self, "config_id", calculated_id)

    def payload(self) -> dict:
        return {
            "players": [player.to_dict() for player in self.players],
            "cards": self.cards,
            "rules_version": self.rules_version,
        }

    @property
    def config_json(self) -> str:
        return canonical_json(self.payload())


def build_configs(
    player_counts: Sequence[int],
    strategies: Sequence[str] | None = None,
    cards: int = 5,
    params_by_strategy: Mapping[str, Mapping] | None = None,
    rules_version: str = RULES_VERSION,
    permutations_enabled: bool = False,
    allow_replacement: bool = False,
) -> list[SimulationConfig]:
    strategy_names = list(strategies) if strategies is not None else list(STRATEGY_REGISTRY)
    unknown = [name for name in strategy_names if name not in STRATEGY_REGISTRY]
    if unknown:
        raise ValueError(f"Unknown strategies: {', '.join(unknown)}")
    params_by_strategy = params_by_strategy or {}
    unknown_params = [name for name in params_by_strategy if name not in strategy_names]
    if unknown_params:
        raise ValueError(f"Params supplied for unselected strategies: {', '.join(unknown_params)}")

    configs = []
    for count in player_counts:
        if count < 2:
            raise ValueError("player_counts must contain values of at least two")
        combinations_for_count: Iterable[tuple[str, ...]]
        if allow_replacement:
            combinations_for_count = product(strategy_names, repeat=count)
        elif permutations_enabled:
            combinations_for_count = permutations(strategy_names, count)
        else:
            combinations_for_count = combinations(strategy_names, count)
        for combination in combinations_for_count:
            specs = tuple(
                PlayerSpec(strategy=name, params=dict(params_by_strategy.get(name, {})))
                for name in combination
            )
            configs.append(SimulationConfig(players=specs, cards=cards, rules_version=rules_version))
    return configs

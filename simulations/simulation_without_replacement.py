import argparse
import json
from itertools import combinations

from simulations.config import (
    RULES_VERSION,
    STRATEGY_REGISTRY,
    PlayerSpec,
    SimulationConfig,
    build_configs,
    canonical_json,
)
from simulations.export import export_run
from simulations.runner import run_simulation


PLAYER_COUNTS = [3, 4, 5]
SIMULATIONS_PER_CONFIG = 100
DB_PATH = "./data/simulations.db"
N_CARDS = 5
DEFAULT_STRATEGIES = [
    "Cautious",
    "Aggressive",
    "Random",
    "Threshold",
    "DualThreshold",
    "Balancing",
    "ChangeSuit",
]


def generate_configs(registry, player_counts):
    items = list(registry.items())
    configs = []
    for count in player_counts:
        if count > len(items):
            continue
        for combo in combinations(items, count):
            configs.append(list(combo))
    return configs


def run_config(args: tuple) -> dict:
    config, n_sims, db_path, n_cards = args
    specs = []
    for name, player_class in config:
        strategy = name if name in STRATEGY_REGISTRY else player_class.__name__.removesuffix("Player")
        specs.append(PlayerSpec(strategy=strategy))
    simulation_config = SimulationConfig(players=tuple(specs), cards=n_cards)
    return run_simulation(
        [simulation_config],
        games_per_config=n_sims,
        base_seed=0,
        db_path=db_path,
        workers=1,
    )


def _comma_separated(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run reproducible Macau strategy simulations")
    parser.add_argument("--seed", type=int, default=0, help="Base seed for derived per-game seeds")
    parser.add_argument("--games", type=int, default=SIMULATIONS_PER_CONFIG, help="Games per configuration")
    parser.add_argument("--players", default="3", help="Comma-separated player counts")
    parser.add_argument("--strategies", default=",".join(DEFAULT_STRATEGIES), help="Comma-separated names or 'all'")
    parser.add_argument("--cards", type=int, default=N_CARDS, help="Initial cards per player")
    parser.add_argument("--workers", type=int, default=1, help="Number of worker processes")
    parser.add_argument("--db-path", default=DB_PATH, help="SQLite output path")
    parser.add_argument("--json-out", default="./data/simulations.json", help="JSON export path")
    parser.add_argument("--csv-out", default="./data/simulations.csv", help="CSV export path")
    parser.add_argument("--params", default="{}", help="JSON object mapping strategy names to constructor params")
    parser.add_argument("--rules-version", default=RULES_VERSION)
    parser.add_argument("--permutations", action="store_true", help="Include every seat ordering")
    parser.add_argument("--allow-replacement", action="store_true", help="Allow repeated strategies at the table")
    parser.add_argument("--include-traces", action="store_true", help="Include full trace events in JSON and SQLite")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    strategy_names = list(STRATEGY_REGISTRY) if args.strategies == "all" else _comma_separated(args.strategies)
    player_counts = [int(value) for value in _comma_separated(args.players)]
    try:
        params = json.loads(args.params)
    except json.JSONDecodeError as error:
        parser.error(f"--params must be valid JSON: {error}")
    if not isinstance(params, dict):
        parser.error("--params must be a JSON object")

    configs = build_configs(
        player_counts=player_counts,
        strategies=strategy_names,
        cards=args.cards,
        params_by_strategy=params,
        rules_version=args.rules_version,
        permutations_enabled=args.permutations,
        allow_replacement=args.allow_replacement,
    )
    if not configs:
        parser.error("The selected strategies and player counts produced no configurations")
    run = run_simulation(
        configs,
        games_per_config=args.games,
        base_seed=args.seed,
        db_path=args.db_path,
        workers=args.workers,
        include_traces=args.include_traces,
    )
    export_run(run, args.json_out, args.csv_out)
    print(f"Experiment: {run['experiment_id']}")
    print(f"Games: {len(run['games'])}")
    print(f"JSON: {args.json_out}")
    print(f"CSV: {args.csv_out}")
    print(canonical_json(run["summary"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

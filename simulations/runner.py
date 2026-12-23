from dataclasses import dataclass
from multiprocessing import Pool
from typing import Sequence

from core.engine_utils import make_rng, random_seed, state_fingerprint
from core.macau_game import MacauGame
from simulations.config import (
    SIMULATION_VERSION,
    STRATEGY_REGISTRY,
    SimulationConfig,
    stable_hash,
)
from simulations.export import summarize_games
from simulations.store import SimulationStore


@dataclass(frozen=True)
class GameTask:
    experiment_id: str
    config: SimulationConfig
    game_index: int
    seed: int
    starting_player: int
    include_trace: bool = False


class TraceLogger:
    def __init__(self):
        self.events: list[dict] = []
        self.winner_pos: int | None = None
        self.total_moves: int = 0
        self._before: dict | None = None

    def init_log(self, state):
        self.events = [
            {
                "event": "init",
                "starting_player": state.current_player_index,
                "state_hash": state_fingerprint(state),
            }
        ]
        self.winner_pos = None
        self.total_moves = 0
        self._before = None

    def in_game_log_before(self, state, move_num):
        self._before = {
            "event": "before",
            "move": move_num,
            "player": state.current_player_index,
            "state_hash": state_fingerprint(state),
        }
        self.events.append(self._before)

    def in_game_log_after(self, state):
        if self._before is None:
            raise RuntimeError("in_game_log_before must be called first")
        self.events.append(
            {
                "event": "after",
                "move": self._before["move"],
                "player": self._before["player"],
                "action": state.action,
                "state_hash": state_fingerprint(state),
            }
        )

    def endgame_log(self, winner_pos, total_moves):
        self.winner_pos = winner_pos
        self.total_moves = total_moves
        self.events.append({"event": "end", "winner_position": winner_pos, "total_moves": total_moves})

    def trace_hash(self) -> str:
        return stable_hash(self.events)


def derive_seed(base_seed: int, config_id: str, game_index: int) -> int:
    return random_seed("macau-bots", SIMULATION_VERSION, base_seed, config_id, game_index)


def create_players(config: SimulationConfig, seed: int):
    players = []
    for position, spec in enumerate(config.players):
        player_class = STRATEGY_REGISTRY[spec.strategy]
        name = spec.name or f"{spec.strategy}_{position}"
        players.append(
            player_class(
                name=name,
                rng=make_rng(seed, "player", position),
                **dict(spec.params),
            )
        )
    return players


def run_game_task(task: GameTask) -> dict:
    players = create_players(task.config, task.seed)
    game = MacauGame(
        players=players,
        number_of_cards_per_player=task.config.cards,
        rng=make_rng(task.seed, "deck"),
        starting_player=task.starting_player,
    )
    logger = TraceLogger()
    result = game.play(logger)
    player_metadata = [
        {
            "position": position,
            "name": player.name,
            "strategy": spec.strategy,
            "class": player.get_strategy_name(),
            "params": dict(player.get_params() or {}),
        }
        for position, (player, spec) in enumerate(zip(players, task.config.players))
    ]
    game_result = {
        "experiment_id": task.experiment_id,
        "config_id": task.config.config_id,
        "game_index": task.game_index,
        "seed": task.seed,
        "starting_player": task.starting_player,
        "rules_version": task.config.rules_version,
        "cards": task.config.cards,
        "result": result,
        "status": "stalemate" if result == "stalemate" else "completed",
        "winner_position": logger.winner_pos,
        "total_moves": logger.total_moves,
        "state_hash": state_fingerprint(game.game_state),
        "trace_hash": logger.trace_hash(),
        "config_json": task.config.config_json,
        "players": player_metadata,
    }
    if task.include_trace:
        game_result["trace"] = logger.events
    return game_result


def run_simulation(
    configs: Sequence[SimulationConfig],
    games_per_config: int = 100,
    base_seed: int = 0,
    db_path: str | None = "./data/simulations.db",
    workers: int = 1,
    include_traces: bool = False,
) -> dict:
    configs = list(configs)
    if not configs:
        raise ValueError("At least one config is required")
    if games_per_config < 1:
        raise ValueError("games_per_config must be positive")
    if not -(1 << 63) <= base_seed < (1 << 63):
        raise ValueError("base_seed must fit in a SQLite INTEGER")
    if workers < 1:
        raise ValueError("workers must be positive")
    config_ids = [config.config_id for config in configs]
    if len(set(config_ids)) != len(config_ids):
        raise ValueError("Duplicate config IDs are not allowed")

    experiment = {
        "simulation_version": SIMULATION_VERSION,
        "base_seed": base_seed,
        "games_per_config": games_per_config,
        "configs": [
            {"config_id": config.config_id, **config.payload()}
            for config in configs
        ],
    }
    experiment_id = stable_hash(experiment)
    tasks = [
        GameTask(
            experiment_id=experiment_id,
            config=config,
            game_index=game_index,
            seed=derive_seed(base_seed, config.config_id, game_index),
            starting_player=game_index % len(config.players),
            include_trace=include_traces,
        )
        for config in configs
        for game_index in range(games_per_config)
    ]

    if workers == 1:
        games = [run_game_task(task) for task in tasks]
    else:
        with Pool(processes=workers) as pool:
            games = list(pool.imap_unordered(run_game_task, tasks))
    games.sort(key=lambda game: (game["config_id"], game["game_index"]))

    if db_path is not None:
        with SimulationStore(db_path) as store:
            store.save_run(experiment_id, experiment, games)
    return {
        "experiment_id": experiment_id,
        "experiment": experiment,
        "games": games,
        "summary": summarize_games(games),
    }


def load_simulation(db_path: str, experiment_id: str) -> dict:
    with SimulationStore(db_path) as store:
        run = store.load_run(experiment_id)
    if run is None:
        raise KeyError(f"Unknown experiment: {experiment_id}")
    run["summary"] = summarize_games(run["games"])
    return run


run_experiment = run_simulation

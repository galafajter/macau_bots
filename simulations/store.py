import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from simulations.config import canonical_json


class SimulationStore:
    def __init__(self, db_path: str):
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(db_path)
        self.connection.execute("PRAGMA foreign_keys = ON")
        self._create_tables()

    def _create_tables(self):
        with self.connection:
            self.connection.execute(
                """
                CREATE TABLE IF NOT EXISTS simulation_experiments (
                    experiment_id TEXT PRIMARY KEY,
                    base_seed INTEGER NOT NULL,
                    games_per_config INTEGER NOT NULL,
                    experiment_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            self.connection.execute(
                """
                CREATE TABLE IF NOT EXISTS simulation_games (
                    experiment_id TEXT NOT NULL,
                    config_id TEXT NOT NULL,
                    game_index INTEGER NOT NULL,
                    seed INTEGER NOT NULL,
                    starting_player INTEGER NOT NULL,
                    result TEXT NOT NULL,
                    status TEXT NOT NULL,
                    winner_position INTEGER,
                    total_moves INTEGER NOT NULL,
                    state_hash TEXT NOT NULL,
                    trace_hash TEXT NOT NULL,
                    config_json TEXT NOT NULL,
                    players_json TEXT NOT NULL,
                    trace_json TEXT,
                    PRIMARY KEY (experiment_id, config_id, game_index),
                    FOREIGN KEY (experiment_id) REFERENCES simulation_experiments(experiment_id)
                        ON DELETE CASCADE
                )
                """
            )

    def save_run(self, experiment_id: str, experiment: dict, games: list[dict]):
        base_seed = experiment["base_seed"]
        games_per_config = experiment["games_per_config"]
        with self.connection:
            self.connection.execute(
                """
                INSERT OR REPLACE INTO simulation_experiments
                    (experiment_id, base_seed, games_per_config, experiment_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    experiment_id,
                    base_seed,
                    games_per_config,
                    canonical_json(experiment),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
            self.connection.execute(
                "DELETE FROM simulation_games WHERE experiment_id = ?",
                (experiment_id,),
            )
            self.connection.executemany(
                """
                INSERT INTO simulation_games (
                    experiment_id, config_id, game_index, seed, starting_player,
                    result, status, winner_position, total_moves, state_hash, trace_hash,
                    config_json, players_json, trace_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        experiment_id,
                        game["config_id"],
                        game["game_index"],
                        game["seed"],
                        game["starting_player"],
                        game["result"],
                        game["status"],
                        game["winner_position"],
                        game["total_moves"],
                        game["state_hash"],
                        game["trace_hash"],
                        game["config_json"],
                        canonical_json(game["players"]),
                        canonical_json(game["trace"]) if "trace" in game else None,
                    )
                    for game in games
                ],
            )

    def load_run(self, experiment_id: str) -> dict | None:
        experiment_row = self.connection.execute(
            "SELECT experiment_json FROM simulation_experiments WHERE experiment_id = ?",
            (experiment_id,),
        ).fetchone()
        if experiment_row is None:
            return None
        rows = self.connection.execute(
            """
            SELECT config_id, game_index, seed, starting_player, result, status,
                   winner_position, total_moves, state_hash, trace_hash,
                   config_json, players_json, trace_json
            FROM simulation_games
            WHERE experiment_id = ?
            ORDER BY config_id, game_index
            """,
            (experiment_id,),
        ).fetchall()
        games = []
        for row in rows:
            config = json.loads(row[10])
            game = {
                "experiment_id": experiment_id,
                "config_id": row[0],
                "game_index": row[1],
                "seed": row[2],
                "starting_player": row[3],
                "rules_version": config["rules_version"],
                "cards": config["cards"],
                "result": row[4],
                "status": row[5],
                "winner_position": row[6],
                "total_moves": row[7],
                "state_hash": row[8],
                "trace_hash": row[9],
                "config_json": row[10],
                "players": json.loads(row[11]),
            }
            if row[12] is not None:
                game["trace"] = json.loads(row[12])
            games.append(game)
        return {
            "experiment_id": experiment_id,
            "experiment": json.loads(experiment_row[0]),
            "games": games,
        }

    def list_experiments(self) -> list[dict]:
        rows = self.connection.execute(
            """
            SELECT experiment_id, base_seed, games_per_config, experiment_json, created_at
            FROM simulation_experiments
            ORDER BY created_at, experiment_id
            """
        ).fetchall()
        return [
            {
                "experiment_id": row[0],
                "base_seed": row[1],
                "games_per_config": row[2],
                "experiment": json.loads(row[3]),
                "created_at": row[4],
            }
            for row in rows
        ]

    def close(self):
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

import csv
import json
from pathlib import Path

from simulations.config import canonical_json


def summarize_games(games: list[dict]) -> dict:
    total_games = len(games)
    stalemates = sum(game["status"] == "stalemate" for game in games)
    strategy_stats: dict[str, dict] = {}
    for game in games:
        for player in game["players"]:
            strategy = player["strategy"]
            stats = strategy_stats.setdefault(
                strategy,
                {"games": 0, "wins": 0, "stalemates": 0, "total_moves": 0},
            )
            stats["games"] += 1
            stats["total_moves"] += game["total_moves"]
            stats["wins"] += game["winner_position"] == player["position"]
            stats["stalemates"] += game["status"] == "stalemate"

    for stats in strategy_stats.values():
        games_played = stats["games"]
        stats["win_rate"] = stats["wins"] / games_played if games_played else 0.0
        stats["stalemate_rate"] = stats["stalemates"] / games_played if games_played else 0.0
        stats["average_moves"] = stats["total_moves"] / games_played if games_played else 0.0

    return {
        "total_games": total_games,
        "stalemates": stalemates,
        "stalemate_rate": stalemates / total_games if total_games else 0.0,
        "average_moves": sum(game["total_moves"] for game in games) / total_games if total_games else 0.0,
        "strategies": {name: strategy_stats[name] for name in sorted(strategy_stats)},
    }


def _run_payload(run: dict) -> dict:
    experiment = {key: value for key, value in run["experiment"].items() if key != "created_at"}
    return {
        "experiment_id": run["experiment_id"],
        "experiment": experiment,
        "summary": summarize_games(run["games"]),
        "games": run["games"],
    }


def export_json(run: dict, path: str) -> Path:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(canonical_json(_run_payload(run)) + "\n", encoding="utf-8")
    return output_path


def export_csv(run: dict, path: str) -> Path:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "experiment_id",
        "config_id",
        "game_index",
        "seed",
        "starting_player",
        "result",
        "status",
        "winner_position",
        "total_moves",
        "state_hash",
        "trace_hash",
        "rules_version",
        "cards",
        "config_json",
        "player_position",
        "player_name",
        "strategy",
        "player_class",
        "params_json",
        "is_winner",
        "is_stalemate",
    ]
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for game in run["games"]:
            config = json.loads(game["config_json"])
            for player in game["players"]:
                writer.writerow(
                    {
                        "experiment_id": run["experiment_id"],
                        "config_id": game["config_id"],
                        "game_index": game["game_index"],
                        "seed": game["seed"],
                        "starting_player": game["starting_player"],
                        "result": game["result"],
                        "status": game["status"],
                        "winner_position": game["winner_position"],
                        "total_moves": game["total_moves"],
                        "state_hash": game["state_hash"],
                        "trace_hash": game["trace_hash"],
                        "rules_version": config["rules_version"],
                        "cards": config["cards"],
                        "config_json": game["config_json"],
                        "player_position": player["position"],
                        "player_name": player["name"],
                        "strategy": player["strategy"],
                        "player_class": player["class"],
                        "params_json": canonical_json(player["params"]),
                        "is_winner": int(game["winner_position"] == player["position"]),
                        "is_stalemate": int(game["status"] == "stalemate"),
                    }
                )
    return output_path


def export_run(run: dict, json_path: str, csv_path: str) -> dict:
    export_json(run, json_path)
    export_csv(run, csv_path)
    return summarize_games(run["games"])

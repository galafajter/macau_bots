import csv
import json

from simulations.config import PlayerSpec, SimulationConfig, build_configs, canonical_json
from simulations.export import export_csv, export_json
from simulations.runner import derive_seed, load_simulation, run_simulation
from simulations.simulation_without_replacement import main


def _configs(cards=2):
    return build_configs(
        player_counts=[3],
        strategies=["Random", "Aggressive", "Cautious"],
        cards=cards,
    )


def test_config_ids_and_derived_seeds_are_stable():
    first = SimulationConfig(
        players=(
            PlayerSpec("Threshold", {"threshold": 4}),
            PlayerSpec("Random"),
        )
    )
    second = SimulationConfig(
        players=(
            PlayerSpec("Threshold", {"threshold": 4}),
            PlayerSpec("Random"),
        )
    )
    different = SimulationConfig(
        players=(
            PlayerSpec("Threshold", {"threshold": 5}),
            PlayerSpec("Random"),
        )
    )

    assert first.config_id == second.config_id
    assert first.config_id != different.config_id
    assert first.config_json == canonical_json(first.payload())
    assert derive_seed(10, first.config_id, 2) == derive_seed(10, first.config_id, 2)
    assert 0 <= derive_seed(10, first.config_id, 2) < 2**63


def test_results_are_independent_of_worker_count_and_rotate_starting_player():
    kwargs = {
        "configs": _configs(),
        "games_per_config": 3,
        "base_seed": 42,
        "db_path": None,
    }

    sequential = run_simulation(**kwargs, workers=1)
    parallel = run_simulation(**kwargs, workers=2)

    assert sequential["games"] == parallel["games"]
    assert sequential["summary"] == parallel["summary"]
    assert [game["starting_player"] for game in sequential["games"]] == [0, 1, 2]
    assert len({game["seed"] for game in sequential["games"]}) == 3
    assert all(game["rules_version"] for game in sequential["games"])
    assert all(game["cards"] == 2 for game in sequential["games"])
    assert all(game["trace_hash"] for game in sequential["games"])


def test_sqlite_roundtrip_and_exports_are_reproducible(tmp_path):
    db_path = str(tmp_path / "simulations.db")
    run = run_simulation(_configs(), games_per_config=2, base_seed=7, db_path=db_path)
    loaded = load_simulation(db_path, run["experiment_id"])

    assert loaded["games"] == run["games"]
    assert loaded["summary"] == run["summary"]

    first_json = tmp_path / "first.json"
    second_json = tmp_path / "second.json"
    first_csv = tmp_path / "first.csv"
    second_csv = tmp_path / "second.csv"
    export_json(run, str(first_json))
    export_json(run, str(second_json))
    export_csv(run, str(first_csv))
    export_csv(run, str(second_csv))

    assert first_json.read_bytes() == second_json.read_bytes()
    assert first_csv.read_bytes() == second_csv.read_bytes()
    payload = json.loads(first_json.read_text(encoding="utf-8"))
    assert payload["experiment_id"] == run["experiment_id"]
    assert len(payload["games"]) == 2
    with first_csv.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 6
    assert {row["strategy"] for row in rows} == {"Random", "Aggressive", "Cautious"}


def test_strategy_params_are_stored_in_game_metadata():
    config = build_configs(
        player_counts=[2],
        strategies=["Threshold", "Random"],
        cards=2,
        params_by_strategy={"Threshold": {"threshold": 4}},
    )[0]

    run = run_simulation([config], games_per_config=1, db_path=None)
    threshold = next(player for player in run["games"][0]["players"] if player["strategy"] == "Threshold")

    assert threshold["params"] == {"threshold": 4}


def test_cli_runs_games_and_writes_exports(tmp_path):
    db_path = tmp_path / "cli.db"
    json_path = tmp_path / "cli.json"
    csv_path = tmp_path / "cli.csv"

    result = main(
        [
            "--games",
            "1",
            "--players",
            "3",
            "--cards",
            "2",
            "--strategies",
            "Random,Aggressive,Cautious",
            "--db-path",
            str(db_path),
            "--json-out",
            str(json_path),
            "--csv-out",
            str(csv_path),
        ]
    )

    assert result == 0
    assert len(json.loads(json_path.read_text(encoding="utf-8"))["games"]) == 1
    assert csv_path.read_text(encoding="utf-8").count("\n") == 4


def test_trace_export_can_be_enabled():
    run = run_simulation(_configs(), games_per_config=1, db_path=None, include_traces=True)

    trace = run["games"][0]["trace"]
    assert trace[0]["event"] == "init"
    assert trace[-1]["event"] == "end"
    assert run["games"][0]["total_moves"] == sum(event["event"] == "before" for event in trace)
    assert run["games"][0]["trace_hash"]

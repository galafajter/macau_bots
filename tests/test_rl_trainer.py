import json

import pytest

from core.rl import TabularMonteCarloPolicy
from simulations.config import PlayerSpec, SimulationConfig
from simulations.rl_trainer import evaluate_policy, main, train_monte_carlo
from simulations.runner import run_simulation


def _small_training(**overrides):
    arguments = {
        "episodes": 3,
        "opponents": ("Random",),
        "cards": 1,
        "base_seed": 11,
        "epsilon_start": 0.5,
        "epsilon_end": 0.1,
        "eval_games": 2,
        "eval_seed": 99,
        "log_every": 1,
    }
    arguments.update(overrides)
    return train_monte_carlo(**arguments)


def test_training_is_reproducible_and_rotates_the_starting_player():
    first = _small_training()
    second = _small_training()

    assert first.report() == second.report()
    assert first.policy.fingerprint() == second.policy.fingerprint()
    assert [episode["starting_player"] for episode in first.history] == [0, 1, 0]
    assert all(episode["player_count"] == 2 for episode in first.history)
    assert first.evaluation["summary"]["games"] == 2
    assert first.config["rules_version"] == "macau-rules-v1"
    assert first.baseline_evaluation["summary"]["games"] == 2
    assert [episode["seed"] for episode in first.baseline_evaluation["episodes"]] == [
        episode["seed"] for episode in first.evaluation["episodes"]
    ]


def test_evaluation_uses_separate_seeds_and_does_not_update_policy():
    policy = TabularMonteCarloPolicy()
    before = policy.fingerprint()

    result = evaluate_policy(policy, games=3, opponents=("Random",), cards=1, base_seed=7)

    assert policy.fingerprint() == before
    assert [episode["starting_player"] for episode in result["episodes"]] == [0, 1, 0]
    assert all(episode["updates"] == 0 for episode in result["episodes"])
    assert all(episode["epsilon"] == 0.0 for episode in result["episodes"])


def test_training_and_evaluation_seed_domains_are_disjoint():
    result = _small_training(episodes=1, eval_games=1)

    training_seed = result.history[0]["seed"]
    evaluation_seed = result.evaluation["episodes"][0]["seed"]
    assert training_seed != evaluation_seed


def test_rl_cli_saves_policy_and_report(tmp_path):
    policy_path = tmp_path / "policy.json"
    report_path = tmp_path / "report.json"

    exit_code = main(
        [
            "--episodes",
            "2",
            "--eval-games",
            "1",
            "--opponents",
            "Random",
            "--cards",
            "1",
            "--seed",
            "3",
            "--policy-out",
            str(policy_path),
            "--report-out",
            str(report_path),
            "--log-every",
            "0",
        ]
    )

    assert exit_code == 0
    report = json.loads(report_path.read_text(encoding="utf-8"))
    loaded = TabularMonteCarloPolicy.load(policy_path)
    assert report["algorithm"] == "tabular-monte-carlo"
    assert len(report["history"]) == 2
    assert report["evaluation"]["summary"]["games"] == 1
    assert report["baseline_evaluation"]["summary"]["games"] == 1
    assert loaded.fingerprint() == report["policy_sha256"]


def test_rl_policy_runner_is_reproducible_across_worker_counts(tmp_path):
    policy = TabularMonteCarloPolicy()
    policy.set_q_value("state", "NINE_HEART", 1.0)
    policy_path = tmp_path / "policy.json"
    policy.save(policy_path)
    spec = PlayerSpec("RL", {"policy_path": str(policy_path)})
    config = SimulationConfig(players=(spec, PlayerSpec("Random")), cards=1)

    first = run_simulation([config], games_per_config=2, base_seed=5, db_path=None, workers=1)
    second = run_simulation([config], games_per_config=2, base_seed=5, db_path=None, workers=2)

    assert first["games"] == second["games"]
    metadata = first["games"][0]["players"][0]
    assert metadata["class"] == "MonteCarloRLPlayer"
    assert metadata["params"]["policy_sha256"] == policy.fingerprint()
    assert spec.params["policy_sha256"] == policy.fingerprint()


def test_policy_hash_mismatch_is_rejected(tmp_path):
    path = tmp_path / "policy.json"
    TabularMonteCarloPolicy().save(path)

    with pytest.raises(ValueError, match="policy_sha256"):
        PlayerSpec("RL", {"policy_path": str(path), "policy_sha256": "wrong"})

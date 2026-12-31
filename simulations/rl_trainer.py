from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from core.engine_utils import make_rng, random_seed
from core.macau_game import MacauGame
from core.player import MonteCarloRLPlayer, Player
from core.rl import POLICY_ALGORITHM, TabularMonteCarloPolicy
from simulations.config import RULES_VERSION, STRATEGY_REGISTRY, canonical_json


class _EpisodeLogger:
    def __init__(self):
        self.winner_pos: int | None = None
        self.total_moves: int = 0

    def init_log(self, state):
        self.winner_pos = None
        self.total_moves = 0

    def in_game_log_before(self, state, move_num):
        pass

    def in_game_log_after(self, state):
        pass

    def endgame_log(self, winner_pos, total_moves):
        self.winner_pos = winner_pos
        self.total_moves = total_moves


def _validate_opponents(opponents: Sequence[str]) -> tuple[str, ...]:
    names = tuple(opponents)
    if not names:
        raise ValueError("At least one opponent is required")
    unknown = [name for name in names if name not in STRATEGY_REGISTRY]
    if unknown:
        raise ValueError(f"Unknown opponents: {', '.join(unknown)}")
    if "RL" in names:
        raise ValueError("Use a fixed non-RL opponent field for this baseline")
    return names


def _run_episode(
    policy: TabularMonteCarloPolicy,
    episode_index: int,
    base_seed: int,
    opponents: tuple[str, ...],
    cards: int,
    training: bool,
    epsilon: float,
    domain: str,
) -> dict:
    seed = random_seed(domain, base_seed, episode_index)
    rl_player = MonteCarloRLPlayer(
        "RL",
        rng=make_rng(seed, "rl-player"),
        policy=policy,
        training=training,
        epsilon=epsilon,
    )
    players: list[Player] = [rl_player]
    for position, name in enumerate(opponents, start=1):
        player_class = STRATEGY_REGISTRY[name]
        players.append(
            player_class(
                name=f"{name}_{position}",
                rng=make_rng(seed, "opponent", position),
            )
        )

    game = MacauGame(
        players=players,
        number_of_cards_per_player=cards,
        rng=make_rng(seed, "deck"),
        starting_player=episode_index % len(players),
    )
    logger = _EpisodeLogger()
    rl_player.start_episode()
    result = game.play(logger)
    finish = rl_player.finish_episode(logger.winner_pos, player_index=0)
    return {
        "episode": episode_index,
        "seed": seed,
        "starting_player": game.starting_player,
        "player_count": len(players),
        "result": result,
        "winner_pos": logger.winner_pos,
        "total_moves": logger.total_moves,
        "reward": finish["reward"],
        "epsilon": epsilon,
        "updates": finish["updates"],
        "q_states": finish["q_states"],
        "q_actions": finish["q_actions"],
    }


def evaluate_policy(
    policy: TabularMonteCarloPolicy,
    games: int = 100,
    opponents: Sequence[str] = ("Random", "Cautious"),
    cards: int = 5,
    base_seed: int = 0,
) -> dict:
    if not isinstance(policy, TabularMonteCarloPolicy):
        raise TypeError("policy must be a TabularMonteCarloPolicy")
    if games < 1:
        raise ValueError("games must be positive")
    if cards < 1:
        raise ValueError("cards must be positive")
    opponent_names = _validate_opponents(opponents)
    episodes = [
        _run_episode(
            policy,
            episode_index=index,
            base_seed=base_seed,
            opponents=opponent_names,
            cards=cards,
            training=False,
            epsilon=0.0,
            domain="rl-eval",
        )
        for index in range(games)
    ]
    wins = sum(episode["winner_pos"] == 0 for episode in episodes)
    stalemates = sum(episode["result"] == "stalemate" for episode in episodes)
    return {
        "config": {
            "games": games,
            "opponents": list(opponent_names),
            "cards": cards,
            "base_seed": base_seed,
            "rules_version": RULES_VERSION,
            "epsilon": 0.0,
        },
        "summary": {
            "games": games,
            "wins": wins,
            "win_rate": wins / games,
            "stalemates": stalemates,
            "stalemate_rate": stalemates / games,
            "average_reward": sum(episode["reward"] for episode in episodes) / games,
            "average_moves": sum(episode["total_moves"] for episode in episodes) / games,
        },
        "episodes": episodes,
    }


@dataclass
class TrainingResult:
    policy: TabularMonteCarloPolicy
    config: dict
    history: list[dict]
    evaluation: dict | None
    baseline_evaluation: dict | None

    def report(self) -> dict:
        return {
            "algorithm": POLICY_ALGORITHM,
            "config": self.config,
            "policy_sha256": self.policy.fingerprint(),
            "q_states": self.policy.state_count,
            "q_actions": self.policy.action_count,
            "history": self.history,
            "baseline_evaluation": self.baseline_evaluation,
            "evaluation": self.evaluation,
        }


def train_monte_carlo(
    episodes: int = 500,
    opponents: Sequence[str] = ("Random", "Cautious"),
    cards: int = 5,
    base_seed: int = 0,
    alpha: float = 0.1,
    gamma: float = 1.0,
    epsilon_start: float = 1.0,
    epsilon_end: float = 0.05,
    policy: TabularMonteCarloPolicy | None = None,
    eval_games: int = 0,
    eval_seed: int | None = None,
    progress: Callable[[dict], None] | None = None,
    log_every: int = 100,
) -> TrainingResult:
    if episodes < 1:
        raise ValueError("episodes must be positive")
    if cards < 1:
        raise ValueError("cards must be positive")
    if eval_games < 0:
        raise ValueError("eval_games must be non-negative")
    if not 0.0 <= epsilon_end <= epsilon_start <= 1.0:
        raise ValueError("epsilon values must satisfy 0 <= epsilon_end <= epsilon_start <= 1")
    if log_every < 0:
        raise ValueError("log_every must be non-negative")
    opponent_names = _validate_opponents(opponents)
    if policy is None:
        policy = TabularMonteCarloPolicy(alpha=alpha, gamma=gamma)
    if not isinstance(policy, TabularMonteCarloPolicy):
        raise TypeError("policy must be a TabularMonteCarloPolicy")
    if eval_seed is None:
        eval_seed = base_seed + 1

    initial_hash = policy.fingerprint()
    baseline_evaluation = None
    if eval_games:
        baseline_policy = TabularMonteCarloPolicy(
            alpha=policy.alpha,
            gamma=policy.gamma,
            initial_q=policy.initial_q,
        )
        baseline_evaluation = evaluate_policy(
            baseline_policy,
            games=eval_games,
            opponents=opponent_names,
            cards=cards,
            base_seed=eval_seed,
        )
    config = {
        "episodes": episodes,
        "opponents": list(opponent_names),
        "cards": cards,
        "base_seed": base_seed,
        "rules_version": RULES_VERSION,
        "alpha": policy.alpha,
        "gamma": policy.gamma,
        "epsilon_start": epsilon_start,
        "epsilon_end": epsilon_end,
        "eval_games": eval_games,
        "eval_seed": eval_seed,
        "initial_policy_sha256": initial_hash,
    }
    history = []
    for episode_index in range(episodes):
        fraction = episode_index / max(episodes - 1, 1)
        epsilon = epsilon_start + (epsilon_end - epsilon_start) * fraction
        episode = _run_episode(
            policy,
            episode_index=episode_index,
            base_seed=base_seed,
            opponents=opponent_names,
            cards=cards,
            training=True,
            epsilon=epsilon,
            domain="rl-train",
        )
        history.append(episode)
        if (
            progress is not None
            and log_every > 0
            and ((episode_index + 1) % log_every == 0 or episode_index + 1 == episodes)
        ):
            progress(episode)

    evaluation = None
    if eval_games:
        evaluation = evaluate_policy(
            policy,
            games=eval_games,
            opponents=opponent_names,
            cards=cards,
            base_seed=eval_seed,
        )
    return TrainingResult(
        policy=policy,
        config=config,
        history=history,
        evaluation=evaluation,
        baseline_evaluation=baseline_evaluation,
    )


def _parse_opponents(value: str) -> list[str]:
    return [name.strip() for name in value.split(",") if name.strip()]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Train and evaluate a tabular Monte Carlo RL player for Macau")
    parser.add_argument("--episodes", type=int, default=500)
    parser.add_argument("--eval-games", type=int, default=100)
    parser.add_argument("--opponents", default="Random,Cautious")
    parser.add_argument("--cards", type=int, default=5)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--eval-seed", type=int)
    parser.add_argument("--alpha", type=float, default=0.1)
    parser.add_argument("--gamma", type=float, default=1.0)
    parser.add_argument("--epsilon-start", type=float, default=1.0)
    parser.add_argument("--epsilon-end", type=float, default=0.05)
    parser.add_argument("--load-policy", help="Resume from a policy JSON file")
    parser.add_argument("--policy-out", default="data/rl_policy.json")
    parser.add_argument("--report-out", default="data/rl_report.json")
    parser.add_argument("--log-every", type=int, default=100)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    opponents = _parse_opponents(args.opponents)
    policy = TabularMonteCarloPolicy.load(args.load_policy) if args.load_policy else None

    def progress(episode: dict) -> None:
        print(
            f"episode={episode['episode'] + 1} epsilon={episode['epsilon']:.3f} "
            f"reward={episode['reward']:+.1f} q_actions={episode['q_actions']}"
        )

    try:
        result = train_monte_carlo(
            episodes=args.episodes,
            opponents=opponents,
            cards=args.cards,
            base_seed=args.seed,
            alpha=args.alpha,
            gamma=args.gamma,
            epsilon_start=args.epsilon_start,
            epsilon_end=args.epsilon_end,
            policy=policy,
            eval_games=args.eval_games,
            eval_seed=args.eval_seed,
            progress=progress if args.log_every > 0 else None,
            log_every=args.log_every,
        )
    except ValueError as error:
        parser.error(str(error))

    policy_hash = result.policy.save(args.policy_out)
    report = result.report()
    report_path = Path(args.report_out)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(canonical_json(report) + "\n", encoding="utf-8")
    print(f"Policy: {args.policy_out}")
    print(f"Report: {args.report_out}")
    print(f"Policy SHA-256: {policy_hash}")
    print(f"Q states: {result.policy.state_count}; Q actions: {result.policy.action_count}")
    if result.baseline_evaluation is not None:
        baseline = result.baseline_evaluation["summary"]
        print(f"Baseline win rate: {baseline['win_rate']:.2%} over {baseline['games']} games")
    if result.evaluation is not None:
        summary = result.evaluation["summary"]
        print(f"Evaluation win rate: {summary['win_rate']:.2%} over {summary['games']} games")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

import argparse
import json
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description="Print a summary of a simulation JSON export")
    parser.add_argument("export", type=Path)
    args = parser.parse_args(argv)
    payload = json.loads(args.export.read_text(encoding="utf-8"))
    summary = payload["summary"]
    print(f"Experiment: {payload['experiment_id']}")
    print(f"Games: {summary['total_games']}")
    print(f"Stalemates: {summary['stalemates']} ({summary['stalemate_rate']:.2%})")
    print(f"Average moves: {summary['average_moves']:.2f}")
    for strategy, stats in summary["strategies"].items():
        print(
            f"{strategy}: games={stats['games']}, wins={stats['wins']}, "
            f"win_rate={stats['win_rate']:.2%}, avg_moves={stats['average_moves']:.2f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

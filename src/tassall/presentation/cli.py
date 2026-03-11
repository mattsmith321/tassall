from __future__ import annotations

import argparse
from pathlib import Path

from tassall.contracts import BacktestResult, MetricsResult
from tassall.orchestrator import Orchestrator


class CliPresenter:
    """Renders backtest results to the console. Zero computation.

    Receives: BacktestResult, MetricsResult
    Never receives: Model
    """

    def render(self, result: BacktestResult, metrics: MetricsResult) -> None:
        raise NotImplementedError


def main() -> None:
    parser = argparse.ArgumentParser(description="TASSALL backtesting engine")
    parser.add_argument("models", nargs="+", help="Model name(s) to run")
    parser.add_argument("--config-dir", type=Path, default=None,
                        help="Directory to search for model INI files")
    parser.add_argument("--force-refresh", action="store_true",
                        help="Bypass market data cache")
    args = parser.parse_args()

    orchestrator = Orchestrator(force_refresh=args.force_refresh)
    orchestrator.run(model_names=args.models, config_dir=args.config_dir)


if __name__ == "__main__":
    main()
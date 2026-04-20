from __future__ import annotations

import argparse
import logging
import os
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
    # Configure logging once, here, before anything else runs.
    # TASSALL_DEBUG=1 enables DEBUG level for verbose output (cache paths,
    # row counts, splice ratios, etc.). Default is INFO.
    level = logging.DEBUG if os.environ.get("TASSALL_DEBUG") else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)-8s %(name)s — %(message)s",
        datefmt="%H:%M:%S",
    )

    parser = argparse.ArgumentParser(description="TASSALL backtesting engine")
    parser.add_argument("models", nargs="+", help="Model name(s) to run")
    parser.add_argument("--config-dir", type=Path, default=None,
                        help="Directory to search for model INI files")
    parser.add_argument("--force-refresh", action="store_true",
                        help="Bypass market data cache")
    parser.add_argument("--debug", action="store_true",
                        help="Enable DEBUG level logging")
    parser.add_argument("--dump-excel", action="store_true",
                        help="Write raw layer DataFrames to Excel for debugging "
                             "(outputs/{model}_debug_{timestamp}.xlsx)")
    parser.add_argument("--generate-excel", action="store_true",
                        help="Write formatted presentation Excel output "
                             "(outputs/{model}_Results_{timestamp}.xlsx)")
    args = parser.parse_args()

    # --debug flag as an alternative to the environment variable
    if args.debug:
        logging.getLogger().setLevel(logging.DEBUG)

    orchestrator = Orchestrator(force_refresh=args.force_refresh)
    orchestrator.run(model_names=args.models, config_dir=args.config_dir,
                     dump_excel=args.dump_excel, generate_excel=args.generate_excel)


if __name__ == "__main__":
    main()
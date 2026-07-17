from tassall.presentation.excel import ExcelPresenter

# CliPresenter is intentionally NOT re-exported here. cli.py imports the
# Orchestrator, which imports this package for ExcelPresenter — eagerly
# importing cli here closes that loop into a circular import whenever
# tassall.orchestrator is imported before tassall.presentation.
# Import it from tassall.presentation.cli directly.

__all__ = ["ExcelPresenter"]

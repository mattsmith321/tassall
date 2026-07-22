"""
tests/fixtures.py — Shared named test model fixtures.

These are realistic, named model configs loaded from configs/test/.
Use these when a test needs a model that represents a real strategy shape.

Do NOT use these for unit tests that need controlled minimal inputs —
those tests should keep their own local make_model() helpers. This file
is for integration-adjacent tests that need a named, stable, realistic
model, not for layer-mechanics tests that need controlled synthetic data.

Adding a new strategy:
    1. Create configs/test/{STRATEGY}-TEST.ini
    2. Add a load_test_model("{STRATEGY}-TEST") call below
    3. Export the constant in __all__
"""

from __future__ import annotations

from pathlib import Path

from tassall.contracts import Model
from tassall.model_store.model_store import ModelStore

_TEST_CONFIG_DIR = Path("configs/test")


def load_test_model(name: str) -> Model:
    """Load a named model from configs/test/."""
    return ModelStore().load(name, config_dir=_TEST_CONFIG_DIR)


# ---------------------------------------------------------------------------
# Pre-loaded constants — import these directly in tests
# ---------------------------------------------------------------------------

ADM_TEST: Model = load_test_model("ADM-Test")
TDM_TEST: Model = load_test_model("TDM-Test")
VFINX_TEST: Model = load_test_model("VFINX-Test")
PORTFOLIO_TEST: Model = load_test_model("portfolio-test")
BAA_TEST: Model = load_test_model("BAA-Test")

__all__ = [
    "load_test_model",
    "ADM_TEST",
    "TDM_TEST",
    "VFINX_TEST",
    "PORTFOLIO_TEST",
    "BAA_TEST",
]

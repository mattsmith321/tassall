"""CLI parsing and override projection for model-of-models portfolios."""

from __future__ import annotations

from pathlib import Path

import pytest

from tassall.contracts import Model, PortfolioConfig, TickerConfig
from tassall.model_store.model_store import ModelError, ModelStore
from tassall.orchestrator import _apply_overrides
from tassall.presentation.cli import _expand_sweeps, _parse_set_arg


class TestPortfolioWeightOverrides:
    def test_set_parser_accepts_space_separated_weights(self) -> None:
        assert _parse_set_arg("portfolio_weights=60 40") == (
            "portfolio_weights",
            [60, 40],
        )

    def test_sweep_parser_preserves_each_weight_vector(self) -> None:
        specs = _expand_sweeps(
            "BLEND",
            ["portfolio_weights={50 50,60 40,70 30}"],
        )

        assert [spec.overrides["portfolio_weights"] for spec in specs] == [
            [50, 50],
            [60, 40],
            [70, 30],
        ]

    def test_application_rebuilds_portfolio_config(self) -> None:
        model = Model(
            name="BLEND",
            description="blend",
            strategy="PORTFOLIO",
            tickers=[
                TickerConfig("A", source="CSV"),
                TickerConfig("B", source="CSV"),
            ],
            portfolio_config=PortfolioConfig(
                weights=[50, 50], rebalance_frequency="ME"
            ),
        )

        result = _apply_overrides(
            model,
            {"portfolio_weights": [60, 40]},
            ModelStore(),
        )

        assert result.portfolio_config == PortfolioConfig(
            weights=[60, 40], rebalance_frequency="ME"
        )
        assert model.portfolio_config.weights == [50, 50]

    def test_application_rejects_non_portfolio_model(self) -> None:
        model = Model(name="ASSET", description="asset", strategy="ASSET")

        with pytest.raises(ValueError, match="not PORTFOLIO"):
            _apply_overrides(
                model,
                {"portfolio_weights": [100]},
                ModelStore(),
            )

    def _two_ticker_portfolio(self) -> Model:
        return Model(
            name="BLEND",
            description="blend",
            strategy="PORTFOLIO",
            source="CSV",
            tickers=[
                TickerConfig("A", source="CSV"),
                TickerConfig("B", source="CSV"),
            ],
            portfolio_config=PortfolioConfig(
                weights=[50, 50], rebalance_frequency="ME"
            ),
        )

    def test_combined_tickers_and_weights_override_validates_final_model(
        self,
    ) -> None:
        # Weights validate against the POST-override tickers, not the stale
        # pre-override list (a combined arity change must succeed).
        result = _apply_overrides(
            self._two_ticker_portfolio(),
            {"tickers": ["CSV|A", "CSV|B", "CSV|C"], "portfolio_weights": [40, 30, 30]},
            ModelStore(),
        )

        assert [tc.ticker for tc in result.tickers] == ["A", "B", "C"]
        assert result.portfolio_config.weights == [40, 30, 30]

    def test_tickers_override_arity_mismatch_raises_model_error(self) -> None:
        # An arity-changing tickers override without matching weights must
        # fail with the clean count message, not a downstream pandas error.
        with pytest.raises(ModelError, match="has 2 values but 'tickers' has 3"):
            _apply_overrides(
                self._two_ticker_portfolio(),
                {"tickers": ["CSV|A", "CSV|B", "CSV|C"]},
                ModelStore(),
            )

    def test_ticker_override_revalidates_model_reference(self, tmp_path: Path) -> None:
        model = Model(
            name="BLEND",
            description="blend",
            strategy="PORTFOLIO",
            source="CSV",
            tickers=[
                TickerConfig("A", source="CSV"),
                TickerConfig("B", source="CSV"),
            ],
            portfolio_config=PortfolioConfig(
                weights=[50, 50], rebalance_frequency="ME"
            ),
        )

        with pytest.raises(ModelError, match="Missing-Sleeve.*not found"):
            _apply_overrides(
                model,
                {"tickers": ["MODEL|Missing-Sleeve", "B"]},
                ModelStore(config_dir=tmp_path),
                config_dir=tmp_path,
            )

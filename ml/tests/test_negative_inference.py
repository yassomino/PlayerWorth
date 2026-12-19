"""Issue #1: negative raw outputs are floored at EUR 0 for public estimates.

Session 1.1 reproduced the defect; session 1.2 applies ``nonnegative_floor_v1``.
Raw outputs stay available through ``raw=True`` for research and evaluation.
"""

import ast
from pathlib import Path

import numpy as np
import pytest

from ml.baseline import DEFAULT_OUTPUT
from ml.inference import OUTPUT_RULE, predict_batch, predict_detailed, predict_player_value

# Real 2025/26 player-season (target EUR 200,000) that V1 values below zero.
NEGATIVE_ROW = {"age": 37, "minutes": 20, "goals": 0, "assists": 0, "position": "FB"}
OBSERVED_NEGATIVE_EUR = -102108.9375
ZERO_ROW = {"age": 30, "minutes": 0, "goals": 0, "assists": 0, "position": "GK"}
POSITIVE_ROW = {"age": 24, "minutes": 3000, "goals": 15, "assists": 8, "position": "ST"}


class Fixed:
    """Estimator returning preset values, so every output class is deterministic."""

    def __init__(self, *values):
        self.values = np.asarray(values, dtype=float)

    def predict(self, frame):
        return self.values[: len(frame)]


def rows(*items):
    return [dict(row) for row in items]


def test_output_rule_identifier():
    assert OUTPUT_RULE == "nonnegative_floor_v1"


def test_raw_mode_keeps_negative_single_and_batch():
    model = Fixed(OBSERVED_NEGATIVE_EUR, 0.0, 4_500_000.0)
    batch = predict_batch(rows(NEGATIVE_ROW, ZERO_ROW, POSITIVE_ROW), model=model, raw=True)
    np.testing.assert_array_equal(batch, [OBSERVED_NEGATIVE_EUR, 0.0, 4_500_000.0])


def test_public_single_and_batch_are_floored():
    model = Fixed(OBSERVED_NEGATIVE_EUR, 0.0, 4_500_000.0)
    batch = predict_batch(rows(NEGATIVE_ROW, ZERO_ROW, POSITIVE_ROW), model=model)
    np.testing.assert_array_equal(batch, [0.0, 0.0, 4_500_000.0])
    assert predict_player_value(**NEGATIVE_ROW, model=Fixed(OBSERVED_NEGATIVE_EUR)) == 0.0


def test_detailed_flags_only_strictly_negative():
    model = Fixed(OBSERVED_NEGATIVE_EUR, 0.0, -0.0, 4_500_000.0)
    values, floored = predict_detailed(
        rows(NEGATIVE_ROW, ZERO_ROW, ZERO_ROW, POSITIVE_ROW), model=model
    )
    np.testing.assert_array_equal(values, [0.0, 0.0, 0.0, 4_500_000.0])
    assert floored.tolist() == [True, False, False, False]
    assert not np.signbit(values).any()


@pytest.mark.parametrize("value", [0.0, 1.0, 4_500_000.0, 250_000_000.0])
def test_zero_and_positive_values_are_returned_unchanged(value):
    assert predict_batch(rows(POSITIVE_ROW), model=Fixed(value)).tolist() == [value]


@pytest.mark.parametrize("value", [np.nan, np.inf, -np.inf])
def test_nonfinite_output_is_rejected(value):
    with pytest.raises(ValueError, match="invalid predictions"):
        predict_batch(rows(POSITIVE_ROW, ZERO_ROW), model=Fixed(1.0, value))


def test_nonfinite_rejected_before_floor():
    with pytest.raises(ValueError, match="invalid predictions"):
        predict_batch(rows(POSITIVE_ROW), model=Fixed(-np.inf))


def test_wrong_shape_output_is_rejected():
    with pytest.raises(ValueError, match="invalid predictions"):
        predict_batch(rows(POSITIVE_ROW, ZERO_ROW), model=Fixed(1.0))


def test_inference_never_returns_negative_value():
    batch = predict_batch(rows(NEGATIVE_ROW, POSITIVE_ROW), model=Fixed(OBSERVED_NEGATIVE_EUR, 1.0))
    assert (batch >= 0).all()


artifact_missing = not (DEFAULT_OUTPUT / "playerworth_v1.joblib").exists()
needs_artifact = pytest.mark.skipif(
    artifact_missing, reason="Local V1 artifact absent (ml/models is not committed)"
)


@needs_artifact
def test_v1_artifact_raw_reproduces_negative_single_and_batch():
    batch = predict_batch(rows(POSITIVE_ROW, NEGATIVE_ROW, ZERO_ROW), raw=True)
    assert batch[1] == pytest.approx(OBSERVED_NEGATIVE_EUR, abs=0.01)
    assert batch[0] > 0


@needs_artifact
def test_v1_artifact_never_returns_negative_value():
    assert predict_player_value(**NEGATIVE_ROW) == 0.0
    values, floored = predict_detailed(rows(NEGATIVE_ROW, POSITIVE_ROW))
    assert values[0] == 0.0 and floored.tolist() == [True, False]


RESEARCH_MODULES = (
    "temporal_backtest.py",
    "evaluate.py",
    "per90_experiment.py",
    "xgboost_position.py",
)


@pytest.mark.parametrize("name", RESEARCH_MODULES)
def test_research_modules_do_not_use_public_inference(name):
    """Saved backtest/evaluation outputs must stay raw, so research code bypasses the floor."""
    tree = ast.parse((Path(__file__).parents[1] / name).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported.add(("." * node.level) + (node.module or ""))
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
    assert not {"ml.inference", ".inference", "inference"} & imported

"""Issue #1 / session 1.1: reproduce negative market-value outputs from inference.

The ``xfail(strict=True)`` tests state the target invariant (no negative public
estimate). They fail today, which reproduces the defect; once session 1.2 lands
the output rule they will pass and strict mode forces removing the marker.
"""

import numpy as np
import pytest

from ml.baseline import DEFAULT_OUTPUT
from ml.inference import predict_batch, predict_player_value

# Real 2025/26 player-season (target EUR 200,000) that V1 values below zero.
NEGATIVE_ROW = {"age": 37, "minutes": 20, "goals": 0, "assists": 0, "position": "FB"}
OBSERVED_NEGATIVE_EUR = -102108.9375
ZERO_ROW = {"age": 30, "minutes": 0, "goals": 0, "assists": 0, "position": "GK"}
POSITIVE_ROW = {"age": 24, "minutes": 3000, "goals": 15, "assists": 8, "position": "ST"}

PENDING_RULE = pytest.mark.xfail(
    strict=True, reason="issue #1: public output rule is decided in session 1.2"
)


class Fixed:
    """Estimator returning preset values, so every output class is deterministic."""

    def __init__(self, *values):
        self.values = np.asarray(values, dtype=float)

    def predict(self, frame):
        return self.values[: len(frame)]


def rows(*items):
    return [dict(row) for row in items]


def test_stub_negative_passes_current_guard_single_and_batch():
    model = Fixed(OBSERVED_NEGATIVE_EUR, 0.0, 4_500_000.0)
    batch = predict_batch(rows(NEGATIVE_ROW, ZERO_ROW, POSITIVE_ROW), model=model)
    np.testing.assert_array_equal(batch, [OBSERVED_NEGATIVE_EUR, 0.0, 4_500_000.0])
    single = predict_player_value(**NEGATIVE_ROW, model=Fixed(OBSERVED_NEGATIVE_EUR))
    assert single == OBSERVED_NEGATIVE_EUR


@pytest.mark.parametrize("value", [0.0, 1.0, 4_500_000.0, 250_000_000.0])
def test_zero_and_positive_values_are_returned_unchanged(value):
    assert predict_batch(rows(POSITIVE_ROW), model=Fixed(value)).tolist() == [value]


@pytest.mark.parametrize("value", [np.nan, np.inf, -np.inf])
def test_nonfinite_output_is_rejected(value):
    with pytest.raises(ValueError, match="invalid predictions"):
        predict_batch(rows(POSITIVE_ROW, ZERO_ROW), model=Fixed(1.0, value))


def test_wrong_shape_output_is_rejected():
    with pytest.raises(ValueError, match="invalid predictions"):
        predict_batch(rows(POSITIVE_ROW, ZERO_ROW), model=Fixed(1.0))


@PENDING_RULE
def test_inference_never_returns_negative_value():
    batch = predict_batch(rows(NEGATIVE_ROW, POSITIVE_ROW), model=Fixed(OBSERVED_NEGATIVE_EUR, 1.0))
    assert (batch >= 0).all()


artifact_missing = not (DEFAULT_OUTPUT / "playerworth_v1.joblib").exists()
needs_artifact = pytest.mark.skipif(
    artifact_missing, reason="Local V1 artifact absent (ml/models is not committed)"
)


@needs_artifact
def test_v1_artifact_reproduces_negative_single_and_batch():
    single = predict_player_value(**NEGATIVE_ROW)
    batch = predict_batch(rows(POSITIVE_ROW, NEGATIVE_ROW, ZERO_ROW))
    assert single == pytest.approx(OBSERVED_NEGATIVE_EUR, abs=0.01)
    assert batch[1] == pytest.approx(single, abs=1e-6)
    assert batch[0] > 0


@needs_artifact
@PENDING_RULE
def test_v1_artifact_never_returns_negative_value():
    assert predict_player_value(**NEGATIVE_ROW) >= 0

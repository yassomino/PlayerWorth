"""Issue #1: a negative raw estimate is floored at EUR 0 on every backend surface.

No database is needed: session-bound lookups are replaced, so this runs in every
environment. Gaps, ranking order and persistence must all use the floored value.
"""

from decimal import Decimal
from types import SimpleNamespace

import numpy as np
import pytest
from pydantic import ValidationError

from backend.app.db.import_data import decimal_value
from backend.app.schemas import Estimate, Inputs, Overrides
from backend.app.services import model_service, prediction_service, ranking_service
from backend.app.services.model_service import RuntimeModel

RULE = "nonnegative_floor_v1"
NEGATIVE_EUR = -102108.9375
NEGATIVE_ROW = {"age": 37, "minutes": 20, "goals": 0, "assists": 0, "position": "FB"}
OTHER_NEGATIVE_ROW = {"age": 38, "minutes": 20, "goals": 0, "assists": 0, "position": "GK"}
POSITIVE_ROW = {"age": 24, "minutes": 3000, "goals": 15, "assists": 8, "position": "ST"}
METADATA = {"model_name": "fixture", "model_version": "1"}


class ByMinutes:
    """20 minutes -> the reproduced negative value; anything else -> EUR 5m."""

    def predict(self, frame):
        return np.where(frame.minutes == 20, NEGATIVE_EUR, 5_000_000.0)


def season(player_id, name, inputs):
    return SimpleNamespace(
        player_id=player_id,
        player=SimpleNamespace(name=name),
        club=None,
        season="2025/26",
        **inputs,
    )


@pytest.fixture
def runtime():
    return RuntimeModel(ByMinutes(), METADATA)


@pytest.fixture
def stored(monkeypatch):
    by_id = {
        3: season(3, "Veteran Keeper", OTHER_NEGATIVE_ROW),
        1: season(1, "Veteran Fullback", NEGATIVE_ROW),
        2: season(2, "Young Striker", POSITIVE_ROW),
    }
    observed = {1: Decimal("200000"), 2: Decimal("4000000"), 3: Decimal("200000")}
    saved = []
    monkeypatch.setattr(prediction_service, "selected_season", lambda _s, pid, _season: by_id[pid])
    monkeypatch.setattr(prediction_service, "observed_value", lambda _s, r: observed[r.player_id])
    monkeypatch.setattr(
        prediction_service,
        "persist_prediction",
        lambda _s, _r, inputs, value, *a: saved.append(decimal_value(value)) or len(saved),
    )
    monkeypatch.setattr(
        ranking_service,
        "season_batch",
        lambda _s, _season: ("2025/26", [(r, observed[r.player_id]) for r in by_id.values()]),
    )
    return SimpleNamespace(saved=saved)


def test_fixture_row_is_valid_api_input():
    assert Inputs.model_validate(NEGATIVE_ROW).model_dump() == NEGATIVE_ROW


def test_runtime_floors_and_flags(runtime):
    assert runtime.predict([NEGATIVE_ROW, POSITIVE_ROW]) == [0.0, 5_000_000.0]
    assert runtime.predict_detailed([NEGATIVE_ROW, POSITIVE_ROW]) == [
        (0.0, True),
        (5_000_000.0, False),
    ]
    assert runtime.identity["output_rule"] == RULE


def test_simulator_prediction_returns_and_persists_floor(runtime, stored):
    result = prediction_service.predict(None, runtime, Inputs(**NEGATIVE_ROW), persist=True)
    assert result["predicted_value_eur"] == 0.0
    assert result["estimate_floored"] is True
    assert result["output_rule"] == RULE
    assert stored.saved == [Decimal("0.0")]
    Estimate.model_validate(result)


def test_player_prediction_gap_uses_floored_value(runtime, stored):
    result = prediction_service.player_prediction(None, runtime, 1, None)
    assert result["predicted_value_eur"] == 0.0
    assert result["estimate_floored"] is True
    assert result["difference_eur"] == -200000


def test_simulation_from_positive_to_floored(runtime, stored):
    overrides = Overrides.model_validate({"minutes": 20, "age": 37})
    result = prediction_service.simulate(None, runtime, 2, None, overrides, persist=True)
    assert result["baseline"] == {
        "inputs": POSITIVE_ROW,
        "predicted_value_eur": 5_000_000.0,
        "estimate_floored": False,
    }
    assert result["simulation"]["predicted_value_eur"] == 0.0
    assert result["simulation"]["estimate_floored"] is True
    assert result["difference_eur"] == -5_000_000.0
    assert stored.saved == [Decimal("0.0")]


def test_simulation_with_both_scenarios_floored(runtime, stored):
    overrides = Overrides.model_validate({"age": 38})
    result = prediction_service.simulate(None, runtime, 1, None, overrides, persist=False)
    assert result["baseline"]["estimate_floored"] and result["simulation"]["estimate_floored"]
    assert result["difference_eur"] == 0.0


def test_overvalued_ranking_uses_floored_gap_and_stable_ties(runtime, stored):
    result = ranking_service.rankings(None, runtime, None, limit=10, positive=False)
    assert result["output_rule"] == RULE
    assert [item["player_id"] for item in result["items"]] == [1, 3]
    for item in result["items"]:
        assert item["predicted_value_eur"] == 0.0
        assert item["estimate_floored"] is True
        assert item["difference_eur"] == -200000


def test_estimate_schema_rejects_negative_value():
    with pytest.raises(ValidationError):
        Estimate.model_validate(
            {
                **METADATA,
                "output_rule": RULE,
                "input": NEGATIVE_ROW,
                "predicted_value_eur": -1,
                "estimate_floored": False,
            }
        )


def test_no_backend_surface_returns_negative_value(runtime, stored):
    single = prediction_service.predict(None, runtime, Inputs(**NEGATIVE_ROW), persist=True)
    ranked = ranking_service.rankings(None, runtime, None, limit=10, positive=False)
    values = [single["predicted_value_eur"], *stored.saved]
    values += [item["predicted_value_eur"] for item in ranked["items"]]
    assert all(value >= 0 for value in values)


def test_current_model_limitation_reflects_floor(monkeypatch):
    metadata = {
        **METADATA,
        "training_seasons": ["2024/25"],
        "deployment_training_rows": 1,
        "evaluation": {"pooled": {"rows": 1}},
        "known_limitations": [
            "EPL only",
            "Raw predictions can be negative; no clipping or confidence scores",
        ],
    }
    record = SimpleNamespace(
        model_name="fixture",
        model_version="1",
        model_type="test",
        feature_list=list(POSITIVE_ROW),
        evaluation_method="test",
        mae=None,
        rmse=None,
        r2=None,
        median_absolute_error=None,
        is_production=True,
    )
    monkeypatch.setattr(model_service, "registered_model", lambda _s, _r: record)
    current = model_service.current_model(None, RuntimeModel(ByMinutes(), metadata))
    assert current.output_rule == RULE
    assert current.limitations == [
        "EPL only",
        "Raw predictions can be negative; public estimates are floored at EUR 0 "
        "(nonnegative_floor_v1) and flagged; no confidence scores",
    ]

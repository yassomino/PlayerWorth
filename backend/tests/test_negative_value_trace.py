"""Issue #1 / session 1.1: trace a negative estimate through every backend surface.

No database is needed: session-bound lookups are replaced, so this runs in every
environment. Passing tests record where a negative value travels today; the
``xfail(strict=True)`` tests state the target invariant for session 1.2.
"""

from decimal import Decimal
from types import SimpleNamespace

import numpy as np
import pytest

from backend.app.db.import_data import decimal_value
from backend.app.schemas import Inputs
from backend.app.services import prediction_service, ranking_service
from backend.app.services.model_service import RuntimeModel

NEGATIVE_EUR = -102108.9375
NEGATIVE_ROW = {"age": 37, "minutes": 20, "goals": 0, "assists": 0, "position": "FB"}
POSITIVE_ROW = {"age": 24, "minutes": 3000, "goals": 15, "assists": 8, "position": "ST"}
METADATA = {"model_name": "fixture", "model_version": "1"}

PENDING_RULE = pytest.mark.xfail(
    strict=True, reason="issue #1: public output rule is decided in session 1.2"
)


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
    veteran = season(1, "Veteran Fullback", NEGATIVE_ROW)
    striker = season(2, "Young Striker", POSITIVE_ROW)
    by_id = {1: veteran, 2: striker}
    observed = {1: Decimal("200000"), 2: Decimal("4000000")}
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


def test_runtime_passes_negative_through(runtime):
    assert runtime.predict([NEGATIVE_ROW, POSITIVE_ROW]) == [NEGATIVE_EUR, 5_000_000.0]


def test_simulator_prediction_returns_and_persists_negative(runtime, stored):
    result = prediction_service.predict(None, runtime, Inputs(**NEGATIVE_ROW), persist=True)
    assert result["predicted_value_eur"] == NEGATIVE_EUR
    assert stored.saved == [Decimal(str(NEGATIVE_EUR))]


def test_player_prediction_gap_uses_negative_value(runtime, stored):
    result = prediction_service.player_prediction(None, runtime, 1, None)
    assert result["predicted_value_eur"] == NEGATIVE_EUR
    assert result["difference_eur"] == NEGATIVE_EUR - 200000


def test_simulation_from_positive_to_negative(runtime, stored):
    overrides = prediction_service.Overrides.model_validate({"minutes": 20, "age": 37})
    result = prediction_service.simulate(None, runtime, 2, None, overrides, persist=True)
    assert result["baseline"]["predicted_value_eur"] == 5_000_000.0
    assert result["simulation"]["predicted_value_eur"] == NEGATIVE_EUR
    assert result["difference_eur"] == NEGATIVE_EUR - 5_000_000.0
    assert stored.saved == [Decimal(str(NEGATIVE_EUR))]


def test_overvalued_ranking_lists_negative_estimate_first(runtime, stored):
    result = ranking_service.rankings(None, runtime, None, limit=10, positive=False)
    assert [item["player_id"] for item in result["items"]] == [1]
    assert result["items"][0]["predicted_value_eur"] == NEGATIVE_EUR
    assert result["items"][0]["difference_eur"] == NEGATIVE_EUR - 200000


@PENDING_RULE
def test_no_backend_surface_returns_negative_value(runtime, stored):
    single = prediction_service.predict(None, runtime, Inputs(**NEGATIVE_ROW), persist=True)
    ranked = ranking_service.rankings(None, runtime, None, limit=10, positive=False)
    values = [single["predicted_value_eur"], *stored.saved]
    values += [item["predicted_value_eur"] for item in ranked["items"]]
    assert all(value >= 0 for value in values)

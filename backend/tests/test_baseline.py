"""Baseline selection and handoff contract for 巡演座位分区对比."""
import hashlib
import json
import sys
from pathlib import Path
from time import perf_counter

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.domain.algorithm import ZONES, evaluate
from src.domain.contract import (
    CONTRACT_BASELINE_SECONDS,
    BaselineMethod,
    Parameters,
    select_baseline,
)
from src.domain.decision import handoff
from src.domain.fixture import sample_rows


LEGACY_FIXTURE_RECORDS_SHA256 = "39880dc42c30cb21ec48c8ad9f2b82813b1a09ccc1305e2c82d87d621e978f4f"


def venue_rows(seed=7, size=160):
    """A venue whose front rows stop at 1.0s and rear rows start at 1.8s."""
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(size):
        index = i % len(ZONES)
        zone = ZONES[index]
        decay = rng.uniform(0.7, 1.0) if zone == "front" else rng.uniform(1.8, 2.2)
        clarity = 13.1 - index * 2.7 - (1.8 + 0.35 * index) * decay + rng.normal(0.0, 0.58)
        rows.append({
            "id": f"venue2-{i + 1:03d}", "seat_zone": zone,
            "decay_s": float(decay), "clarity_db": float(clarity),
        })
    return rows


def digest(records):
    return hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()


def test_default_keeps_legacy_records_bit_for_bit():
    result = evaluate(sample_rows(), Parameters())
    assert digest(result["records"]) == LEGACY_FIXTURE_RECORDS_SHA256
    assert result["diagnostics"]["baseline_method"] == BaselineMethod.BATCH_MEDIAN.value


def test_default_parameters_are_the_legacy_tuning_only_shape():
    parameters = Parameters.model_validate({"minimum_zone_size": 8})
    assert parameters.baseline is BaselineMethod.BATCH_MEDIAN
    assert parameters.contract_baseline_seconds == CONTRACT_BASELINE_SECONDS


def test_contract_baseline_switches_when_reference_is_sampled():
    result = evaluate(sample_rows(), Parameters(baseline=BaselineMethod.CONTRACT_FIXED))
    handoff_baseline = handoff(result)["baseline"]
    assert handoff_baseline["method"] == BaselineMethod.CONTRACT_FIXED.value
    assert handoff_baseline["decay_seconds"] == CONTRACT_BASELINE_SECONDS
    assert handoff_baseline["fallback"] is False
    assert result["diagnostics"]["baseline_decay_seconds"] == CONTRACT_BASELINE_SECONDS


def test_contract_baseline_falls_back_in_unmeasured_gap():
    rows = venue_rows()
    switched = evaluate(rows, Parameters(baseline=BaselineMethod.CONTRACT_FIXED))
    legacy = evaluate(rows, Parameters())
    summary = handoff(switched)["baseline"]
    assert summary["fallback"] is True
    assert summary["method"] == BaselineMethod.BATCH_MEDIAN.value
    assert summary["requested_seconds"] == CONTRACT_BASELINE_SECONDS
    assert summary["reason"]
    # The fallback keeps the legacy batch-median result, not a re-centred one.
    assert switched["records"] == legacy["records"]
    assert switched["metrics"] == legacy["metrics"]


def test_select_baseline_reports_the_reference_bracket():
    summary = select_baseline(venue_rows(), Parameters(baseline=BaselineMethod.CONTRACT_FIXED))
    below, above = summary["reference_bracket_seconds"]
    assert below <= CONTRACT_BASELINE_SECONDS <= above
    assert above - below > 0.15  # the front/rear gap is visible to the consumer


def test_handoff_names_one_effective_baseline_with_its_reason():
    baseline = handoff(evaluate(venue_rows(), Parameters(baseline=BaselineMethod.CONTRACT_FIXED)))["baseline"]
    assert set(baseline) == {
        "method", "decay_seconds", "requested_method", "requested_seconds",
        "fallback", "reason", "measured_range_seconds",
    }
    assert baseline["fallback"] is True and baseline["reason"]


def test_evaluation_of_160_rows_is_fast_and_reruns_repeat():
    rows = venue_rows()
    started = perf_counter()
    first = evaluate(rows, Parameters())
    second = evaluate(rows, Parameters())
    assert perf_counter() - started < 2.0
    assert first == second
    assert len(first["records"]) == 160

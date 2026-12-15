"""Unit tests for online statistical detectors (Welford, EWMA, Rolling MAD)."""

from __future__ import annotations

import math
import random
import statistics

import pytest

from stream_zscore.detectors import (
    EWMADetector,
    RollingMADDetector,
    WelfordDetector,
    create_detector,
)


def test_welford_matches_batch_mean_and_std() -> None:
    rng = random.Random(101)
    baseline = [50.0 + rng.gauss(0.0, 2.5) for _ in range(40)]
    det = WelfordDetector(threshold=3.0, warmup=40)

    for val in baseline:
        obs = det.observe(val)
        assert obs.in_warmup is True
        assert obs.breached is False

    # Score a new point against the exact prior baseline mean and sample std.
    probe = 75.0
    obs = det.observe(probe)
    expected_mean = statistics.mean(baseline)
    expected_std = statistics.stdev(baseline)
    expected_z = (probe - expected_mean) / expected_std

    assert obs.in_warmup is False
    assert math.isclose(obs.center, expected_mean, rel_tol=1e-9)
    assert math.isclose(obs.scale, expected_std, rel_tol=1e-9)
    assert math.isclose(obs.score, expected_z, rel_tol=1e-9)
    assert obs.breached is True
    assert obs.direction == "high"


def test_welford_flatline_no_nan_and_catches_step() -> None:
    det = WelfordDetector(threshold=3.0, warmup=5)
    for _ in range(10):
        obs = det.observe(10.0)
        assert math.isfinite(obs.score)
        assert obs.score == 0.0
        assert obs.breached is False

    step = det.observe(12.0)
    assert math.isfinite(step.score)
    assert step.breached is True
    assert step.direction == "high"


def test_welford_side_filters() -> None:
    rng = random.Random(7)
    base = [100.0 + rng.gauss(0.0, 1.0) for _ in range(25)]

    upper_det = WelfordDetector(threshold=3.0, warmup=25, side="upper")
    lower_det = WelfordDetector(threshold=3.0, warmup=25, side="lower")
    for v in base:
        upper_det.observe(v)
        lower_det.observe(v)

    assert upper_det.observe(80.0).breached is False
    assert upper_det.observe(120.0).breached is True

    assert lower_det.observe(120.0).breached is False
    assert lower_det.observe(80.0).breached is True


def test_freeze_on_anomaly_prevents_baseline_contamination() -> None:
    base = [10.0, 10.5, 9.5, 10.2, 9.8] * 4
    unfrozen = WelfordDetector(threshold=3.0, warmup=20, freeze_on_anomaly=False)
    frozen = WelfordDetector(threshold=3.0, warmup=20, freeze_on_anomaly=True)

    for v in base:
        unfrozen.observe(v)
        frozen.observe(v)

    # Inject a massive outlier followed by a moderate spike.
    assert unfrozen.observe(500.0).breached is True
    assert frozen.observe(500.0).breached is True

    # Without freezing, variance explodes and masks a subsequent 25.0 spike.
    assert unfrozen.observe(25.0).breached is False
    assert frozen.observe(25.0).breached is True


def test_ewma_adapts_to_gradual_drift_and_detects_sharp_spike() -> None:
    det = EWMADetector(alpha=0.25, threshold=3.5, warmup=15)
    # Linearly drifting baseline from 10 to 60 with small oscillation.
    breaches_during_drift = 0
    for i in range(60):
        val = 10.0 + 0.5 * i + (0.4 if i % 2 == 0 else -0.4)
        obs = det.observe(val)
        if obs.breached:
            breaches_during_drift += 1

    assert breaches_during_drift == 0
    # Sudden spike above the drifted baseline (~40) should trigger immediately.
    spike = det.observe(70.0)
    assert spike.breached is True
    assert spike.direction == "high"
    assert spike.score > 3.5


def test_rolling_mad_robust_to_heavy_tailed_contaminants() -> None:
    det = RollingMADDetector(window=30, threshold=3.5, warmup=20)
    # Baseline centered at 20 with small spread, plus two extreme contaminants in warmup.
    for i in range(20):
        val = 20.0 + ((-1) ** i) * (0.5 + (i % 3) * 0.25)
        if i in (5, 12):
            val = 5000.0
        det.observe(val)

    # Normal point stays normal; moderate outlier at 32.0 is still caught despite huge contaminants.
    normal = det.observe(20.5)
    assert normal.breached is False

    outlier = det.observe(32.0)
    assert outlier.breached is True
    assert outlier.direction == "high"


def test_rolling_mad_mean_ad_fallback_on_quantized_stream() -> None:
    # Over 50% identical values make raw MAD == 0, exercising the MeanAD fallback.
    det = RollingMADDetector(window=10, threshold=3.5, warmup=10)
    for v in [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 2.0, 0.0, 2.0, 0.0]:
        det.observe(v)

    normal = det.observe(1.0)
    assert normal.breached is False
    assert normal.scale > 0.0

    spike = det.observe(10.0)
    assert spike.breached is True
    assert math.isfinite(spike.score)


def test_detector_reset_and_validation() -> None:
    det = create_detector("welford", warmup=5, threshold=2.5)
    for v in [1.0, 2.0, 1.5, 1.8, 1.2, 1.6]:
        det.observe(v)
    assert det.count == 6

    det.reset()
    assert det.count == 0
    assert det.observe(1.0).in_warmup is True

    with pytest.raises(ValueError, match="unknown algorithm"):
        create_detector("unknown")
    with pytest.raises(ValueError, match="alpha"):
        EWMADetector(alpha=0.0)
    with pytest.raises(ValueError, match="window"):
        RollingMADDetector(window=2)
    with pytest.raises(ValueError, match="finite"):
        det.observe(float("nan"))

"""Unit tests for the multi-series streaming anomaly engine."""

from __future__ import annotations

import pytest

from stream_zscore.engine import EngineConfig, StreamAnomalyEngine
from stream_zscore.models import DataPoint


def test_cooldown_suppresses_consecutive_alerts_and_rearms() -> None:
    config = EngineConfig(
        algorithm="welford",
        threshold=3.0,
        warmup=10,
        cooldown=3,
        freeze_on_anomaly=True,
    )
    engine = StreamAnomalyEngine(config)

    # 10 warmup points centered at 10.0 with small variance.
    for i in range(10):
        res = engine.process_point(DataPoint(value=10.0 + (0.2 if i % 2 else -0.2), index=i))
        assert res.in_warmup is True

    # Spike #1 triggers an active alert and starts a 3-point cooldown.
    r1 = engine.process_point(DataPoint(value=50.0, index=10))
    assert r1.is_anomaly is True
    assert r1.suppressed is False

    # Next 3 points are inside cooldown: spikes are marked suppressed, not active anomalies.
    r2 = engine.process_point(DataPoint(value=50.0, index=11))
    r3 = engine.process_point(DataPoint(value=10.0, index=12))
    r4 = engine.process_point(DataPoint(value=50.0, index=13))

    assert r2.is_anomaly is False and r2.suppressed is True
    assert r3.is_anomaly is False and r3.suppressed is False
    assert r4.is_anomaly is False and r4.suppressed is True

    # Cooldown has elapsed; next spike fires a new active alert.
    r5 = engine.process_point(DataPoint(value=50.0, index=14))
    assert r5.is_anomaly is True
    assert r5.suppressed is False

    assert engine.total_anomalies == 2
    assert engine.total_suppressed == 2


def test_multi_series_tracking_keeps_detectors_isolated() -> None:
    config = EngineConfig(algorithm="welford", threshold=3.0, warmup=8, freeze_on_anomaly=True)
    engine = StreamAnomalyEngine(config)

    # Series A operates around ~10; Series B operates around ~1000.
    for i in range(10):
        engine.process_point(
            DataPoint(value=10.0 + (0.5 if i % 2 else -0.5), index=2 * i, series="a")
        )
        engine.process_point(
            DataPoint(value=1000.0 + (5.0 if i % 2 else -5.0), index=2 * i + 1, series="b")
        )

    # 25 is a clear anomaly for series A, while 1002 is normal for series B.
    res_a = engine.process_point(DataPoint(value=25.0, index=20, series="a"))
    res_b = engine.process_point(DataPoint(value=1002.0, index=21, series="b"))

    assert res_a.is_anomaly is True
    assert res_b.is_anomaly is False

    summaries = {s.series: s for s in engine.summaries()}
    assert set(summaries) == {"a", "b"}
    assert summaries["a"].anomalies == 1
    assert summaries["b"].anomalies == 0
    assert summaries["a"].count == 11
    assert summaries["b"].count == 11


def test_engine_sparkline_ring_buffer_is_bounded() -> None:
    config = EngineConfig(algorithm="ewma", warmup=5, sparkline_width=12)
    engine = StreamAnomalyEngine(config)
    for i in range(100):
        engine.process_point(DataPoint(value=float(i), index=i))

    summary = engine.summaries()[0]
    assert summary.count == 100
    assert len(summary.recent_values) == 12
    assert summary.recent_values[0] == 88.0
    assert summary.recent_values[-1] == 99.0


def test_engine_config_validation() -> None:
    with pytest.raises(ValueError, match="cooldown"):
        EngineConfig(cooldown=-1)
    with pytest.raises(ValueError, match="sparkline_width"):
        EngineConfig(sparkline_width=2)

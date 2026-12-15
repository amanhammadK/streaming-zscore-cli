"""Multi-series streaming anomaly engine with warmup and cooldown suppression."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from stream_zscore.detectors import OnlineDetector, create_detector
from stream_zscore.models import (
    AlgorithmName,
    DataPoint,
    DetectionResult,
    SeriesSummary,
    Side,
)


@dataclass(slots=True)
class EngineConfig:
    """Configuration for the streaming anomaly detection engine."""

    algorithm: AlgorithmName = "welford"
    threshold: float | None = None
    warmup: int = 20
    window: int = 50
    alpha: float = 0.2
    cooldown: int = 0
    side: Side = "both"
    freeze_on_anomaly: bool = False
    min_scale: float = 1e-9
    sparkline_width: int = 60

    def __post_init__(self) -> None:
        if self.cooldown < 0:
            raise ValueError("cooldown must be >= 0")
        if self.sparkline_width < 4:
            raise ValueError("sparkline_width must be >= 4")
        # Validate detector parameters eagerly.
        create_detector(
            self.algorithm,
            threshold=self.threshold,
            warmup=self.warmup,
            window=self.window,
            alpha=self.alpha,
            min_scale=self.min_scale,
            side=self.side,
            freeze_on_anomaly=self.freeze_on_anomaly,
        )


class _SeriesState:
    """Independent per-series detector, cooldown counter, and bounded summary stats."""

    __slots__ = (
        "series",
        "detector",
        "cooldown_remaining",
        "count",
        "anomalies",
        "suppressed",
        "warmup_points",
        "min_value",
        "max_value",
        "sum_value",
        "last_value",
        "last_score",
        "recent_values",
        "recent_anomaly_flags",
    )

    def __init__(self, series: str, detector: OnlineDetector, sparkline_width: int) -> None:
        self.series = series
        self.detector = detector
        self.cooldown_remaining: int = 0
        self.count: int = 0
        self.anomalies: int = 0
        self.suppressed: int = 0
        self.warmup_points: int = 0
        self.min_value: float = float("inf")
        self.max_value: float = float("-inf")
        self.sum_value: float = 0.0
        self.last_value: float = 0.0
        self.last_score: float = 0.0
        self.recent_values: deque[float] = deque(maxlen=sparkline_width)
        self.recent_anomaly_flags: deque[bool] = deque(maxlen=sparkline_width)

    def to_summary(self) -> SeriesSummary:
        mean_value = self.sum_value / self.count if self.count else 0.0
        return SeriesSummary(
            series=self.series,
            algorithm=self.detector.name,
            count=self.count,
            anomalies=self.anomalies,
            suppressed=self.suppressed,
            warmup_points=self.warmup_points,
            min_value=self.min_value if self.count else 0.0,
            max_value=self.max_value if self.count else 0.0,
            mean_value=mean_value,
            last_value=self.last_value,
            last_score=self.last_score,
            recent_values=list(self.recent_values),
            recent_anomaly_flags=list(self.recent_anomaly_flags),
        )


class StreamAnomalyEngine:
    """Stateful multi-series streaming anomaly engine.

    Each distinct series key maintains its own detector instance, warmup period,
    alert cooldown state, and bounded sparkline ring buffer.
    """

    def __init__(self, config: EngineConfig | None = None) -> None:
        self.config = config or EngineConfig()
        self._series: dict[str, _SeriesState] = {}
        self.total_points: int = 0
        self.total_anomalies: int = 0
        self.total_suppressed: int = 0

    def _get_or_create_series(self, series: str) -> _SeriesState:
        state = self._series.get(series)
        if state is None:
            detector = create_detector(
                self.config.algorithm,
                threshold=self.config.threshold,
                warmup=self.config.warmup,
                window=self.config.window,
                alpha=self.config.alpha,
                min_scale=self.config.min_scale,
                side=self.config.side,
                freeze_on_anomaly=self.config.freeze_on_anomaly,
            )
            state = _SeriesState(series, detector, self.config.sparkline_width)
            self._series[series] = state
        return state

    def process_point(self, point: DataPoint) -> DetectionResult:
        """Process a single DataPoint and return its DetectionResult."""
        state = self._get_or_create_series(point.series)
        obs = state.detector.observe(point.value)

        is_anomaly = False
        suppressed = False

        if obs.in_warmup:
            state.warmup_points += 1
        elif state.cooldown_remaining > 0:
            state.cooldown_remaining -= 1
            if obs.breached:
                suppressed = True
                state.suppressed += 1
                self.total_suppressed += 1
        elif obs.breached:
            is_anomaly = True
            state.anomalies += 1
            self.total_anomalies += 1
            if self.config.cooldown > 0:
                state.cooldown_remaining = self.config.cooldown

        state.count += 1
        self.total_points += 1
        if point.value < state.min_value:
            state.min_value = point.value
        if point.value > state.max_value:
            state.max_value = point.value
        state.sum_value += point.value
        state.last_value = point.value
        state.last_score = obs.score
        state.recent_values.append(point.value)
        state.recent_anomaly_flags.append(is_anomaly)

        return DetectionResult(
            index=point.index,
            series=point.series,
            value=point.value,
            score=obs.score,
            threshold=state.detector.threshold,
            center=obs.center,
            scale=obs.scale,
            is_anomaly=is_anomaly,
            suppressed=suppressed,
            in_warmup=obs.in_warmup,
            direction=obs.direction,
            algorithm=state.detector.name,
            timestamp=point.timestamp,
            raw=point.raw,
        )

    def process_stream(self, points: Iterable[DataPoint]) -> Iterator[DetectionResult]:
        """Lazily process a stream of DataPoint instances."""
        for point in points:
            yield self.process_point(point)

    def summaries(self) -> list[SeriesSummary]:
        """Return summary objects for all observed series in insertion order."""
        return [state.to_summary() for state in self._series.values()]

    def reset(self) -> None:
        """Clear all per-series state and counters."""
        self._series.clear()
        self.total_points = 0
        self.total_anomalies = 0
        self.total_suppressed = 0

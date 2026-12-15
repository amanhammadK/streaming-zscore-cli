"""Data models for streaming anomaly detection."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Direction = Literal["normal", "high", "low"]
Side = Literal["both", "upper", "lower"]
AlgorithmName = Literal["welford", "ewma", "mad"]


@dataclass(slots=True)
class DataPoint:
    """Single parsed observation from an input stream."""

    value: float
    index: int
    series: str = "default"
    timestamp: str | None = None
    raw: dict[str, Any] | None = None


@dataclass(slots=True)
class DetectorObservation:
    """Raw output produced by a statistical detector before cooldown handling."""

    score: float
    center: float
    scale: float
    in_warmup: bool
    breached: bool
    direction: Direction


@dataclass(slots=True)
class DetectionResult:
    """Evaluated observation emitted by the streaming anomaly engine."""

    index: int
    series: str
    value: float
    score: float
    threshold: float
    center: float
    scale: float
    is_anomaly: bool
    suppressed: bool
    in_warmup: bool
    direction: Direction
    algorithm: str
    timestamp: str | None = None
    raw: dict[str, Any] | None = None

    @property
    def status(self) -> str:
        """Compact human-readable status label."""
        if self.in_warmup:
            return "WARMUP"
        if self.is_anomaly:
            return f"ANOMALY({self.direction.upper()})"
        if self.suppressed:
            return "SUPPRESSED"
        return "OK"

    def to_dict(self, include_raw: bool = False) -> dict[str, Any]:
        """Serialize the detection result to a JSON-compatible dictionary."""
        payload: dict[str, Any] = {
            "index": self.index,
            "series": self.series,
            "value": round(self.value, 6),
            "score": round(self.score, 6),
            "threshold": self.threshold,
            "center": round(self.center, 6),
            "scale": round(self.scale, 6),
            "is_anomaly": self.is_anomaly,
            "suppressed": self.suppressed,
            "in_warmup": self.in_warmup,
            "direction": self.direction,
            "algorithm": self.algorithm,
        }
        if self.timestamp is not None:
            payload["timestamp"] = self.timestamp
        if include_raw and self.raw is not None:
            payload["raw"] = self.raw
        return payload


@dataclass(slots=True)
class SeriesSummary:
    """Per-series aggregate statistics and bounded sample window for sparklines."""

    series: str
    algorithm: str
    count: int
    anomalies: int
    suppressed: int
    warmup_points: int
    min_value: float
    max_value: float
    mean_value: float
    last_value: float
    last_score: float
    recent_values: list[float] = field(default_factory=list)
    recent_anomaly_flags: list[bool] = field(default_factory=list)

    @property
    def anomaly_rate(self) -> float:
        """Fraction of post-warmup observations that triggered active alerts."""
        evaluated = self.count - self.warmup_points
        if evaluated <= 0:
            return 0.0
        return self.anomalies / evaluated

    def to_dict(self) -> dict[str, Any]:
        """Serialize summary statistics to a JSON-compatible dictionary."""
        return {
            "series": self.series,
            "algorithm": self.algorithm,
            "count": self.count,
            "anomalies": self.anomalies,
            "suppressed": self.suppressed,
            "warmup_points": self.warmup_points,
            "anomaly_rate": round(self.anomaly_rate, 6),
            "min": round(self.min_value, 6),
            "mean": round(self.mean_value, 6),
            "max": round(self.max_value, 6),
            "last_value": round(self.last_value, 6),
            "last_score": round(self.last_score, 6),
        }

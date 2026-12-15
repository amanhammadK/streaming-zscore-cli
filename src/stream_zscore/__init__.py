"""Online streaming anomaly detector implementing Welford z-score, EWMA, and rolling MAD."""

from __future__ import annotations

__version__ = "0.1.0"

from stream_zscore.detectors import (
    ALGORITHM_REGISTRY,
    EWMADetector,
    OnlineDetector,
    RollingMADDetector,
    WelfordDetector,
    create_detector,
)
from stream_zscore.engine import EngineConfig, StreamAnomalyEngine
from stream_zscore.formatters import (
    StreamWriter,
    format_summary_table,
    render_ascii_sparkline,
)
from stream_zscore.models import (
    DataPoint,
    DetectionResult,
    DetectorObservation,
    SeriesSummary,
)
from stream_zscore.parsers import ParseError, ParseStats, iter_stream_points

__all__ = [
    "__version__",
    "ALGORITHM_REGISTRY",
    "DataPoint",
    "DetectionResult",
    "DetectorObservation",
    "EWMADetector",
    "EngineConfig",
    "OnlineDetector",
    "ParseError",
    "ParseStats",
    "RollingMADDetector",
    "SeriesSummary",
    "StreamAnomalyEngine",
    "StreamWriter",
    "WelfordDetector",
    "create_detector",
    "format_summary_table",
    "iter_stream_points",
    "render_ascii_sparkline",
]

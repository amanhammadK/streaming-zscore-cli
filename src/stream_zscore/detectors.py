"""Online statistical anomaly detectors with O(1) and O(W) memory guarantees."""

from __future__ import annotations

import bisect
import math
from abc import ABC, abstractmethod
from collections import deque

from stream_zscore.models import DetectorObservation, Direction, Side

# Consistency factor mapping MAD to standard deviation under a normal distribution:
# 1 / Phi^-1(0.75) ~= 1.482602218505602
MAD_CONSISTENCY_CONSTANT = 1.482602218505602

# Consistency factor mapping Mean Absolute Deviation to std under a normal distribution:
# sqrt(pi / 2) ~= 1.2533141373155001
MEAN_AD_CONSISTENCY_CONSTANT = 1.2533141373155001


def _evaluate_breach(score: float, threshold: float, side: Side) -> tuple[bool, Direction]:
    """Determine whether a signed score breaches the configured threshold."""
    if side == "upper":
        if score > threshold:
            return True, "high"
        return False, "normal"
    if side == "lower":
        if score < -threshold:
            return True, "low"
        return False, "normal"
    if score > threshold:
        return True, "high"
    if score < -threshold:
        return True, "low"
    return False, "normal"


def _compute_safe_score(value: float, center: float, scale: float, min_scale: float) -> float:
    """Compute a finite z-score while preventing division by zero on flatline segments."""
    diff = value - center
    if abs(diff) <= min_scale and scale <= min_scale:
        return 0.0
    effective_scale = scale if scale > min_scale else min_scale
    return diff / effective_scale


class OnlineDetector(ABC):
    """Base interface for single-series streaming statistical detectors."""

    name: str
    memory_complexity: str

    def __init__(
        self,
        *,
        threshold: float,
        warmup: int,
        min_scale: float = 1e-9,
        side: Side = "both",
        freeze_on_anomaly: bool = False,
    ) -> None:
        if not math.isfinite(threshold) or threshold <= 0:
            raise ValueError("threshold must be a finite positive number")
        if warmup < 1:
            raise ValueError("warmup must be at least 1")
        if not math.isfinite(min_scale) or min_scale <= 0:
            raise ValueError("min_scale must be a finite positive number")
        if side not in ("both", "upper", "lower"):
            raise ValueError(f"unsupported side: {side!r}")

        self.threshold = float(threshold)
        self.warmup = int(warmup)
        self.min_scale = float(min_scale)
        self.side: Side = side
        self.freeze_on_anomaly = bool(freeze_on_anomaly)
        self._seen: int = 0

    @property
    def count(self) -> int:
        """Total observations processed by this detector (including frozen anomalies)."""
        return self._seen

    @abstractmethod
    def observe(self, value: float) -> DetectorObservation:
        """Score an incoming observation and update internal state."""

    @abstractmethod
    def reset(self) -> None:
        """Reset all streaming state."""


class WelfordDetector(OnlineDetector):
    """O(1)-memory running z-score detector using Welford's online variance algorithm.

    Incoming points are scored against the running mean and sample standard deviation
    accumulated from prior observations so extreme spikes cannot mask themselves by
    inflating their own variance before scoring.
    """

    name = "welford"
    memory_complexity = "O(1)"

    def __init__(
        self,
        *,
        threshold: float = 3.0,
        warmup: int = 20,
        min_scale: float = 1e-9,
        side: Side = "both",
        freeze_on_anomaly: bool = False,
    ) -> None:
        super().__init__(
            threshold=threshold,
            warmup=max(2, warmup),
            min_scale=min_scale,
            side=side,
            freeze_on_anomaly=freeze_on_anomaly,
        )
        self._n: int = 0
        self._mean: float = 0.0
        self._m2: float = 0.0

    def _prior_std(self) -> float:
        if self._n < 2:
            return 0.0
        variance = max(0.0, self._m2 / (self._n - 1))
        return math.sqrt(variance)

    def _update_stats(self, value: float) -> None:
        self._n += 1
        delta = value - self._mean
        self._mean += delta / self._n
        delta2 = value - self._mean
        self._m2 += delta * delta2

    def observe(self, value: float) -> DetectorObservation:
        if not math.isfinite(value):
            raise ValueError(f"observation must be finite, got {value!r}")

        self._seen += 1
        if self._n < self.warmup:
            self._update_stats(value)
            return DetectorObservation(
                score=0.0,
                center=self._mean,
                scale=self._prior_std(),
                in_warmup=True,
                breached=False,
                direction="normal",
            )

        center = self._mean
        scale = self._prior_std()
        score = _compute_safe_score(value, center, scale, self.min_scale)
        breached, direction = _evaluate_breach(score, self.threshold, self.side)

        if not (breached and self.freeze_on_anomaly):
            self._update_stats(value)

        return DetectorObservation(
            score=score,
            center=center,
            scale=scale,
            in_warmup=False,
            breached=breached,
            direction=direction,
        )

    def reset(self) -> None:
        self._seen = 0
        self._n = 0
        self._mean = 0.0
        self._m2 = 0.0


class EWMADetector(OnlineDetector):
    """O(1)-memory Exponentially Weighted Moving Average (EWMA) control chart detector.

    Tracks exponentially weighted mean and variance using incremental updates:
        diff = x - ewma
        incr = alpha * diff
        ewma = ewma + incr
        ewmvar = (1 - alpha) * (ewmvar + diff * incr)

    Adapts smoothly to non-stationary baselines and concept drift while retaining
    constant memory usage.
    """

    name = "ewma"
    memory_complexity = "O(1)"

    def __init__(
        self,
        *,
        alpha: float = 0.2,
        threshold: float = 3.0,
        warmup: int = 20,
        min_scale: float = 1e-9,
        side: Side = "both",
        freeze_on_anomaly: bool = False,
    ) -> None:
        if not math.isfinite(alpha) or not (0.0 < alpha <= 1.0):
            raise ValueError("alpha must be in the interval (0, 1]")
        super().__init__(
            threshold=threshold,
            warmup=max(2, warmup),
            min_scale=min_scale,
            side=side,
            freeze_on_anomaly=freeze_on_anomaly,
        )
        self.alpha = float(alpha)
        self._n: int = 0
        self._ewma: float = 0.0
        self._ewmvar: float = 0.0

    def _prior_std(self) -> float:
        if self._n < 2:
            return 0.0
        return math.sqrt(max(0.0, self._ewmvar))

    def _update_stats(self, value: float) -> None:
        self._n += 1
        if self._n == 1:
            self._ewma = value
            self._ewmvar = 0.0
            return
        diff = value - self._ewma
        incr = self.alpha * diff
        self._ewma += incr
        self._ewmvar = (1.0 - self.alpha) * (self._ewmvar + diff * incr)

    def observe(self, value: float) -> DetectorObservation:
        if not math.isfinite(value):
            raise ValueError(f"observation must be finite, got {value!r}")

        self._seen += 1
        if self._n < self.warmup:
            self._update_stats(value)
            return DetectorObservation(
                score=0.0,
                center=self._ewma,
                scale=self._prior_std(),
                in_warmup=True,
                breached=False,
                direction="normal",
            )

        center = self._ewma
        scale = self._prior_std()
        score = _compute_safe_score(value, center, scale, self.min_scale)
        breached, direction = _evaluate_breach(score, self.threshold, self.side)

        if not (breached and self.freeze_on_anomaly):
            self._update_stats(value)

        return DetectorObservation(
            score=score,
            center=center,
            scale=scale,
            in_warmup=False,
            breached=breached,
            direction=direction,
        )

    def reset(self) -> None:
        self._seen = 0
        self._n = 0
        self._ewma = 0.0
        self._ewmvar = 0.0


def _sorted_median(sorted_values: list[float]) -> float:
    """Compute exact median of a non-empty sorted list in O(1)."""
    n = len(sorted_values)
    mid = n // 2
    if n % 2 == 1:
        return sorted_values[mid]
    return 0.5 * (sorted_values[mid - 1] + sorted_values[mid])


class RollingMADDetector(OnlineDetector):
    """O(W)-memory rolling Median Absolute Deviation (MAD) modified z-score detector.

    Robust to heavy-tailed metrics and bursty outliers that distort sample mean
    and variance. Uses Iglewicz-Hoaglin consistent MAD scaling (1.4826 * MAD),
    with a fallback to scaled Mean Absolute Deviation (1.2533 * MeanAD) when
    more than half of the rolling window holds identical values.
    """

    name = "mad"
    memory_complexity = "O(W)"

    def __init__(
        self,
        *,
        window: int = 50,
        threshold: float = 3.5,
        warmup: int = 20,
        min_scale: float = 1e-9,
        side: Side = "both",
        freeze_on_anomaly: bool = False,
    ) -> None:
        if window < 3:
            raise ValueError("window must be at least 3")
        effective_warmup = min(max(3, warmup), window)
        super().__init__(
            threshold=threshold,
            warmup=effective_warmup,
            min_scale=min_scale,
            side=side,
            freeze_on_anomaly=freeze_on_anomaly,
        )
        self.window = int(window)
        self._buffer: deque[float] = deque()
        self._sorted: list[float] = []

    def _push(self, value: float) -> None:
        if len(self._buffer) == self.window:
            oldest = self._buffer.popleft()
            idx = bisect.bisect_left(self._sorted, oldest)
            del self._sorted[idx]
        self._buffer.append(value)
        bisect.insort(self._sorted, value)

    def _window_location_scale(self) -> tuple[float, float]:
        median = _sorted_median(self._sorted)
        abs_devs = sorted(abs(v - median) for v in self._sorted)
        mad = _sorted_median(abs_devs)
        if mad > self.min_scale:
            return median, MAD_CONSISTENCY_CONSTANT * mad

        mean_ad = sum(abs_devs) / len(abs_devs)
        if mean_ad > self.min_scale:
            return median, MEAN_AD_CONSISTENCY_CONSTANT * mean_ad

        return median, 0.0

    def observe(self, value: float) -> DetectorObservation:
        if not math.isfinite(value):
            raise ValueError(f"observation must be finite, got {value!r}")

        self._seen += 1
        if len(self._buffer) < self.warmup:
            self._push(value)
            center, scale = self._window_location_scale()
            return DetectorObservation(
                score=0.0,
                center=center,
                scale=scale,
                in_warmup=True,
                breached=False,
                direction="normal",
            )

        center, scale = self._window_location_scale()
        score = _compute_safe_score(value, center, scale, self.min_scale)
        breached, direction = _evaluate_breach(score, self.threshold, self.side)

        if not (breached and self.freeze_on_anomaly):
            self._push(value)

        return DetectorObservation(
            score=score,
            center=center,
            scale=scale,
            in_warmup=False,
            breached=breached,
            direction=direction,
        )

    def reset(self) -> None:
        self._seen = 0
        self._buffer.clear()
        self._sorted.clear()


ALGORITHM_REGISTRY: dict[str, dict[str, str]] = {
    "welford": {
        "memory": "O(1)",
        "default_threshold": "3.0",
        "best_for": "Stationary metrics with approximately Gaussian noise",
    },
    "ewma": {
        "memory": "O(1)",
        "default_threshold": "3.0",
        "best_for": "Drifting or non-stationary latency, CPU, and throughput baselines",
    },
    "mad": {
        "memory": "O(W)",
        "default_threshold": "3.5",
        "best_for": "Heavy-tailed, skewed, or bursty metrics where outliers skew variance",
    },
}


def create_detector(
    algorithm: str,
    *,
    threshold: float | None = None,
    warmup: int = 20,
    window: int = 50,
    alpha: float = 0.2,
    min_scale: float = 1e-9,
    side: Side = "both",
    freeze_on_anomaly: bool = False,
) -> OnlineDetector:
    """Instantiate an online detector by name."""
    key = algorithm.strip().lower()
    if key == "welford":
        return WelfordDetector(
            threshold=3.0 if threshold is None else threshold,
            warmup=warmup,
            min_scale=min_scale,
            side=side,
            freeze_on_anomaly=freeze_on_anomaly,
        )
    if key == "ewma":
        return EWMADetector(
            alpha=alpha,
            threshold=3.0 if threshold is None else threshold,
            warmup=warmup,
            min_scale=min_scale,
            side=side,
            freeze_on_anomaly=freeze_on_anomaly,
        )
    if key == "mad":
        return RollingMADDetector(
            window=window,
            threshold=3.5 if threshold is None else threshold,
            warmup=warmup,
            min_scale=min_scale,
            side=side,
            freeze_on_anomaly=freeze_on_anomaly,
        )
    supported = ", ".join(sorted(ALGORITHM_REGISTRY))
    raise ValueError(f"unknown algorithm {algorithm!r}; expected one of: {supported}")

"""Deterministic synthetic telemetry stream generator for testing and demos."""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import random
from collections.abc import Iterator
from typing import Literal

GeneratorFormat = Literal["jsonl", "csv", "raw"]


def generate_stream(
    *,
    count: int = 120,
    series: list[str] | None = None,
    baseline: float = 50.0,
    noise: float = 2.0,
    drift: float = 0.0,
    spikes: int = 3,
    spike_magnitude: float = 10.0,
    seed: int = 42,
    output_format: GeneratorFormat = "jsonl",
) -> Iterator[str]:
    """Yield synthetic metric lines with optional drift and injected anomaly spikes."""
    if count < 1:
        raise ValueError("count must be >= 1")
    if noise < 0:
        raise ValueError("noise must be >= 0")
    if spikes < 0:
        raise ValueError("spikes must be >= 0")

    rng = random.Random(seed)
    series_names = series or ["api-us"]
    start_time = dt.datetime(2026, 1, 15, 12, 0, 0, tzinfo=dt.timezone.utc)

    # Choose evenly spaced spike positions after the initial 25% warmup band.
    spike_positions: dict[str, set[int]] = {}
    for s_idx, name in enumerate(series_names):
        positions: set[int] = set()
        if spikes > 0 and count > 25:
            first_slot = max(25, count // 4)
            usable = max(1, count - first_slot - 2)
            step = max(1, usable // max(1, spikes))
            for k in range(spikes):
                pos = first_slot + k * step + (s_idx * 3)
                if pos < count:
                    positions.add(pos)
        spike_positions[name] = positions

    if output_format == "csv":
        yield "timestamp,series,value"

    for i in range(count):
        ts = (start_time + dt.timedelta(seconds=i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for s_idx, name in enumerate(series_names):
            series_base = baseline + s_idx * 15.0 + drift * i
            val = series_base + rng.gauss(0.0, noise)
            if i in spike_positions[name]:
                sign = 1.0 if (i + s_idx) % 2 == 0 else -1.0
                val += sign * spike_magnitude * max(noise, 1.0)
            val = round(val, 4)

            if output_format == "jsonl":
                yield json.dumps(
                    {"timestamp": ts, "series": name, "value": val},
                    separators=(",", ":"),
                )
            elif output_format == "csv":
                buf = io.StringIO()
                csv.writer(buf, lineterminator="").writerow([ts, name, f"{val:.4f}"])
                yield buf.getvalue()
            else:
                yield f"{val:.4f}"

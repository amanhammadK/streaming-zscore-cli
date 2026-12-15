"""Output formatters for JSONL, CSV, aligned tables, and ASCII sparklines."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Sequence
from typing import Literal, TextIO

from stream_zscore.models import DetectionResult, SeriesSummary

OutputFormat = Literal["jsonl", "table", "csv", "sparkline"]

# 7-bit ASCII intensity ramp from lowest to highest amplitude.
ASCII_SPARK_CHARS = "_.,:-=+*#"


def render_ascii_sparkline(
    values: Sequence[float],
    *,
    width: int = 40,
    anomaly_flags: Sequence[bool] | None = None,
) -> tuple[str, str]:
    """Render a 7-bit ASCII sparkline and aligned anomaly marker strip.

    If `values` exceeds `width`, values are bucketed by preserving the point
    with the largest deviation from the mean within each bucket (so spikes are
    not averaged away during downsampling).
    """
    if not values:
        return ("", "")

    flags = list(anomaly_flags) if anomaly_flags is not None else [False] * len(values)
    if len(flags) < len(values):
        flags.extend([False] * (len(values) - len(flags)))

    sampled_values: list[float]
    sampled_flags: list[bool]

    if len(values) <= width:
        sampled_values = list(values)
        sampled_flags = flags[: len(values)]
    else:
        overall_mean = sum(values) / len(values)
        sampled_values = []
        sampled_flags = []
        n = len(values)
        for bucket in range(width):
            start = (bucket * n) // width
            end = ((bucket + 1) * n) // width
            if end <= start:
                end = min(start + 1, n)
            bucket_vals = values[start:end]
            bucket_flags = flags[start:end]
            # Preserve anomalies or extreme points inside each bucket.
            if any(bucket_flags):
                extreme = max(
                    (v for v, f in zip(bucket_vals, bucket_flags, strict=True) if f),
                    key=lambda v: abs(v - overall_mean),
                )
                sampled_values.append(extreme)
                sampled_flags.append(True)
            else:
                extreme = max(bucket_vals, key=lambda v: abs(v - overall_mean))
                sampled_values.append(extreme)
                sampled_flags.append(False)

    vmin = min(sampled_values)
    vmax = max(sampled_values)
    span = vmax - vmin
    levels = len(ASCII_SPARK_CHARS) - 1

    spark_chars: list[str] = []
    marker_chars: list[str] = []
    for val, is_anom in zip(sampled_values, sampled_flags, strict=True):
        if span <= 1e-12:
            idx = levels // 2
        else:
            norm = (val - vmin) / span
            idx = max(0, min(levels, int(round(norm * levels))))
        spark_chars.append(ASCII_SPARK_CHARS[idx])
        marker_chars.append("^" if is_anom else " ")

    return ("".join(spark_chars), "".join(marker_chars).rstrip())


class StreamWriter:
    """Line-oriented writer for streaming detection results."""

    def __init__(
        self,
        stream: TextIO,
        *,
        output_format: OutputFormat = "jsonl",
        include_raw: bool = False,
        flush: bool = True,
    ) -> None:
        self._stream = stream
        self._format = output_format
        self._include_raw = include_raw
        self._flush = flush
        self._header_written = False

    def write_result(self, result: DetectionResult) -> None:
        """Emit a single DetectionResult in the configured streaming format."""
        if self._format == "sparkline":
            return

        if self._format == "jsonl":
            line = json.dumps(result.to_dict(include_raw=self._include_raw), separators=(",", ":"))
            self._stream.write(line + "\n")
        elif self._format == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf, lineterminator="\n")
            if not self._header_written:
                writer.writerow(
                    [
                        "index",
                        "series",
                        "timestamp",
                        "value",
                        "score",
                        "threshold",
                        "center",
                        "scale",
                        "is_anomaly",
                        "suppressed",
                        "in_warmup",
                        "direction",
                        "algorithm",
                    ]
                )
                self._header_written = True
            writer.writerow(
                [
                    result.index,
                    result.series,
                    "" if result.timestamp is None else result.timestamp,
                    f"{result.value:.6f}",
                    f"{result.score:.6f}",
                    f"{result.threshold:.4f}",
                    f"{result.center:.6f}",
                    f"{result.scale:.6f}",
                    str(result.is_anomaly).lower(),
                    str(result.suppressed).lower(),
                    str(result.in_warmup).lower(),
                    result.direction,
                    result.algorithm,
                ]
            )
            self._stream.write(buf.getvalue())
        elif self._format == "table":
            if not self._header_written:
                header = (
                    f"{'IDX':>6}  {'SERIES':<14}  {'TIMESTAMP':<20}  "
                    f"{'VALUE':>10}  {'SCORE':>8}  {'CENTER':>10}  "
                    f"{'SCALE':>9}  {'STATUS'}"
                )
                self._stream.write(header + "\n")
                self._stream.write("-" * len(header) + "\n")
                self._header_written = True

            ts_display = "-" if result.timestamp is None else result.timestamp[:20]
            series_display = result.series[:14]
            row = (
                f"{result.index:>6}  {series_display:<14}  {ts_display:<20}  "
                f"{result.value:>10.3f}  {result.score:>+8.2f}  {result.center:>10.3f}  "
                f"{result.scale:>9.3f}  {result.status}"
            )
            self._stream.write(row + "\n")

        if self._flush:
            self._stream.flush()


def format_summary_table(
    summaries: Sequence[SeriesSummary],
    *,
    sparkline_width: int = 36,
    show_markers: bool = True,
) -> str:
    """Format per-series summary statistics with aligned ASCII sparklines."""
    if not summaries:
        return "No observations processed.\n"

    series_col_w = max(8, min(20, max(len(s.series) for s in summaries)))
    header = (
        f"{'SERIES':<{series_col_w}}  {'N':>6}  {'ANOM':>5}  {'SUPP':>5}  "
        f"{'MIN':>9}  {'MEAN':>9}  {'MAX':>9}  {'SPARKLINE'}"
    )
    lines = [header, "-" * (len(header) + max(0, sparkline_width - 9))]

    prefix_width = series_col_w + 2 + 6 + 2 + 5 + 2 + 5 + 2 + 9 + 2 + 9 + 2 + 9 + 2
    for summary in summaries:
        spark, markers = render_ascii_sparkline(
            summary.recent_values,
            width=sparkline_width,
            anomaly_flags=summary.recent_anomaly_flags,
        )
        name = summary.series[:series_col_w]
        lines.append(
            f"{name:<{series_col_w}}  {summary.count:>6}  {summary.anomalies:>5}  "
            f"{summary.suppressed:>5}  {summary.min_value:>9.2f}  "
            f"{summary.mean_value:>9.2f}  {summary.max_value:>9.2f}  |{spark}|"
        )
        if show_markers and markers:
            lines.append(f"{' ' * prefix_width} {markers}")

    return "\n".join(lines) + "\n"

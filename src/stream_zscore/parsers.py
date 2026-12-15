"""Streaming input parsers for raw text, CSV/TSV, and JSONL metrics."""

from __future__ import annotations

import csv
import json
import math
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Literal, TextIO

from stream_zscore.models import DataPoint

InputFormat = Literal["auto", "raw", "csv", "tsv", "jsonl"]
ErrorPolicy = Literal["warn", "skip", "fail"]


class ParseError(ValueError):
    """Raised when malformed stream input is encountered under error_policy='fail'."""

    def __init__(self, line_number: int, message: str) -> None:
        super().__init__(f"line {line_number}: {message}")
        self.line_number = line_number
        self.message = message


@dataclass(slots=True)
class ParseStats:
    """Counters recorded while parsing an input stream."""

    detected_format: str = "raw"
    parsed_points: int = 0
    skipped_lines: int = 0


def _extract_nested(obj: dict[str, Any], path: str) -> Any:
    """Resolve dot-separated keys inside a JSON object (e.g., 'metrics.latency_ms')."""
    if path in obj:
        return obj[path]
    current: Any = obj
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            raise KeyError(path)
    return current


def _parse_finite_float(raw_value: Any) -> float:
    """Convert raw input into a finite float, rejecting booleans, NaN, and Inf."""
    if isinstance(raw_value, bool) or raw_value is None:
        raise ValueError(f"not a numeric value: {raw_value!r}")
    value = float(raw_value)
    if not math.isfinite(value):
        raise ValueError(f"non-finite numeric value: {raw_value!r}")
    return value


def _detect_format(first_line: str) -> Literal["raw", "csv", "tsv", "jsonl"]:
    stripped = first_line.strip()
    if stripped.startswith("{"):
        return "jsonl"
    if "\t" in stripped and "," not in stripped:
        return "tsv"
    if "," in stripped:
        return "csv"
    return "raw"


def _handle_parse_error(
    line_number: int,
    message: str,
    policy: ErrorPolicy,
    stats: ParseStats,
    err_stream: TextIO | None,
) -> None:
    stats.skipped_lines += 1
    if policy == "fail":
        raise ParseError(line_number, message)
    if policy == "warn":
        sink = err_stream if err_stream is not None else sys.stderr
        print(f"stream-zscore: warning: line {line_number}: {message}", file=sink)


def _resolve_column_index(spec: str | None, header: list[str] | None, default_idx: int) -> int:
    if spec is None:
        return default_idx
    if header is not None:
        try:
            return header.index(spec)
        except ValueError:
            pass
    try:
        idx = int(spec)
    except ValueError as exc:
        raise ValueError(f"column {spec!r} not found in header {header!r}") from exc
    if idx < 0:
        raise ValueError(f"column index must be non-negative, got {idx}")
    return idx


def iter_stream_points(
    stream: TextIO,
    *,
    input_format: InputFormat = "auto",
    value_field: str | None = None,
    ts_field: str | None = None,
    group_by: str | None = None,
    delimiter: str | None = None,
    has_header: bool = True,
    on_error: ErrorPolicy = "warn",
    stats: ParseStats | None = None,
    err_stream: TextIO | None = None,
) -> Iterator[DataPoint]:
    """Lazily parse observations from a text stream in raw, CSV/TSV, or JSONL format."""
    parse_stats = stats if stats is not None else ParseStats()

    # Peek at the first meaningful line for auto-detection without loading the stream.
    buffered: list[tuple[int, str]] = []
    line_no = 0
    first_meaningful: str | None = None

    for raw_line in stream:
        line_no += 1
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        first_meaningful = raw_line
        buffered.append((line_no, raw_line))
        break

    if first_meaningful is None:
        parse_stats.detected_format = "raw" if input_format == "auto" else input_format
        return

    resolved_format: Literal["raw", "csv", "tsv", "jsonl"] = (
        _detect_format(first_meaningful) if input_format == "auto" else input_format
    )
    parse_stats.detected_format = resolved_format

    def _numbered_lines() -> Iterator[tuple[int, str]]:
        yield from buffered
        nonlocal line_no
        for raw_line in stream:
            line_no += 1
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            yield line_no, raw_line

    if resolved_format == "jsonl":
        yield from _parse_jsonl(
            _numbered_lines(),
            value_field=value_field or "value",
            ts_field=ts_field,
            group_by=group_by,
            on_error=on_error,
            stats=parse_stats,
            err_stream=err_stream,
        )
        return

    if resolved_format in ("csv", "tsv"):
        sep = delimiter if delimiter is not None else ("\t" if resolved_format == "tsv" else ",")
        yield from _parse_delimited(
            _numbered_lines(),
            delimiter=sep,
            value_field=value_field,
            ts_field=ts_field,
            group_by=group_by,
            has_header=has_header,
            on_error=on_error,
            stats=parse_stats,
            err_stream=err_stream,
        )
        return

    yield from _parse_raw(
        _numbered_lines(),
        value_field=value_field,
        ts_field=ts_field,
        group_by=group_by,
        on_error=on_error,
        stats=parse_stats,
        err_stream=err_stream,
    )


def _parse_jsonl(
    lines: Iterator[tuple[int, str]],
    *,
    value_field: str,
    ts_field: str | None,
    group_by: str | None,
    on_error: ErrorPolicy,
    stats: ParseStats,
    err_stream: TextIO | None,
) -> Iterator[DataPoint]:
    index = 0
    for line_no, line in lines:
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            _handle_parse_error(line_no, f"invalid JSON: {exc.msg}", on_error, stats, err_stream)
            continue

        if not isinstance(obj, dict):
            _handle_parse_error(
                line_no, "expected JSON object per line", on_error, stats, err_stream
            )
            continue

        try:
            raw_val = _extract_nested(obj, value_field)
            value = _parse_finite_float(raw_val)
        except (KeyError, ValueError, TypeError) as exc:
            _handle_parse_error(
                line_no,
                f"invalid value for field {value_field!r}: {exc}",
                on_error,
                stats,
                err_stream,
            )
            continue

        timestamp: str | None = None
        if ts_field is not None:
            try:
                ts_val = _extract_nested(obj, ts_field)
                timestamp = None if ts_val is None else str(ts_val)
            except KeyError:
                timestamp = None
        else:
            for candidate in ("timestamp", "ts", "time"):
                if candidate in obj and obj[candidate] is not None:
                    timestamp = str(obj[candidate])
                    break

        series = "default"
        if group_by is not None:
            try:
                grp_val = _extract_nested(obj, group_by)
                if grp_val is not None and str(grp_val) != "":
                    series = str(grp_val)
            except KeyError:
                series = "unknown"

        stats.parsed_points += 1
        yield DataPoint(
            value=value,
            index=index,
            series=series,
            timestamp=timestamp,
            raw=obj,
        )
        index += 1


def _looks_like_header(row: list[str]) -> bool:
    """Heuristic check: a row is a header if none of its cells parse as finite floats."""
    if not row:
        return False
    for cell in row:
        stripped = cell.strip()
        if not stripped:
            continue
        try:
            val = float(stripped)
            if math.isfinite(val):
                return False
        except ValueError:
            continue
    return True


def _parse_delimited(
    lines: Iterator[tuple[int, str]],
    *,
    delimiter: str,
    value_field: str | None,
    ts_field: str | None,
    group_by: str | None,
    has_header: bool,
    on_error: ErrorPolicy,
    stats: ParseStats,
    err_stream: TextIO | None,
) -> Iterator[DataPoint]:
    header: list[str] | None = None
    val_idx: int | None = None
    ts_idx: int | None = None
    grp_idx: int | None = None
    index = 0
    first = True

    for line_no, line in lines:
        try:
            row = next(csv.reader([line], delimiter=delimiter))
        except csv.Error as exc:
            _handle_parse_error(line_no, f"malformed CSV row: {exc}", on_error, stats, err_stream)
            continue

        if first:
            first = False
            if has_header and _looks_like_header(row):
                header = [c.strip() for c in row]
                try:
                    default_val_idx = _default_csv_value_column(header)
                    val_idx = _resolve_column_index(value_field, header, default_val_idx)
                    if ts_field is not None:
                        ts_idx = _resolve_column_index(ts_field, header, -1)
                    else:
                        ts_idx = _find_optional_column(header, ("timestamp", "ts", "time"))
                    if group_by is not None:
                        grp_idx = _resolve_column_index(group_by, header, -1)
                except ValueError as exc:
                    raise ParseError(line_no, str(exc)) from exc
                continue
            try:
                val_idx = _resolve_column_index(value_field, None, 0)
                if ts_field is not None:
                    ts_idx = _resolve_column_index(ts_field, None, -1)
                if group_by is not None:
                    grp_idx = _resolve_column_index(group_by, None, -1)
            except ValueError as exc:
                raise ParseError(line_no, str(exc)) from exc

        assert val_idx is not None
        if val_idx >= len(row):
            _handle_parse_error(
                line_no,
                f"row has {len(row)} columns; value column index {val_idx} out of range",
                on_error,
                stats,
                err_stream,
            )
            continue

        try:
            value = _parse_finite_float(row[val_idx].strip())
        except ValueError as exc:
            _handle_parse_error(line_no, str(exc), on_error, stats, err_stream)
            continue

        timestamp: str | None = None
        if ts_idx is not None and 0 <= ts_idx < len(row):
            ts_cell = row[ts_idx].strip()
            timestamp = ts_cell or None

        series = "default"
        if grp_idx is not None:
            if 0 <= grp_idx < len(row) and row[grp_idx].strip():
                series = row[grp_idx].strip()
            else:
                series = "unknown"

        raw_dict: dict[str, Any] | None = None
        if header is not None:
            raw_dict = {header[i]: row[i].strip() for i in range(min(len(header), len(row)))}

        stats.parsed_points += 1
        yield DataPoint(
            value=value,
            index=index,
            series=series,
            timestamp=timestamp,
            raw=raw_dict,
        )
        index += 1


def _default_csv_value_column(header: list[str]) -> int:
    lowered = [h.lower() for h in header]
    for name in ("value", "metric", "val", "y"):
        if name in lowered:
            return lowered.index(name)
    # Fall back to the last column when the first column looks like a timestamp.
    if len(header) >= 2 and lowered[0] in ("timestamp", "ts", "time", "date"):
        return len(header) - 1
    return 0


def _find_optional_column(header: list[str], candidates: tuple[str, ...]) -> int | None:
    lowered = [h.lower() for h in header]
    for candidate in candidates:
        if candidate in lowered:
            return lowered.index(candidate)
    return None


def _parse_raw(
    lines: Iterator[tuple[int, str]],
    *,
    value_field: str | None,
    ts_field: str | None,
    group_by: str | None,
    on_error: ErrorPolicy,
    stats: ParseStats,
    err_stream: TextIO | None,
) -> Iterator[DataPoint]:
    try:
        val_idx = _resolve_column_index(value_field, None, 0)
        ts_idx = _resolve_column_index(ts_field, None, -1) if ts_field is not None else None
        grp_idx = _resolve_column_index(group_by, None, -1) if group_by is not None else None
    except ValueError as exc:
        raise ParseError(1, str(exc)) from exc

    index = 0
    for line_no, line in lines:
        tokens = line.strip().split()
        if val_idx >= len(tokens):
            _handle_parse_error(
                line_no,
                f"expected at least {val_idx + 1} whitespace-separated fields, got {len(tokens)}",
                on_error,
                stats,
                err_stream,
            )
            continue

        try:
            value = _parse_finite_float(tokens[val_idx])
        except ValueError as exc:
            _handle_parse_error(line_no, str(exc), on_error, stats, err_stream)
            continue

        timestamp = tokens[ts_idx] if ts_idx is not None and 0 <= ts_idx < len(tokens) else None
        series = "default"
        if grp_idx is not None:
            series = tokens[grp_idx] if 0 <= grp_idx < len(tokens) else "unknown"

        stats.parsed_points += 1
        yield DataPoint(
            value=value,
            index=index,
            series=series,
            timestamp=timestamp,
        )
        index += 1

"""Unit tests for streaming parsers (raw, CSV/TSV, JSONL, auto-detection)."""

from __future__ import annotations

import io

import pytest

from stream_zscore.parsers import ParseError, ParseStats, iter_stream_points


def test_parse_jsonl_nested_fields_and_auto_detection() -> None:
    payload = (
        "# leading comment\n"
        '{"ts": "2026-01-01T00:00:00Z", "host": "web-1", "metrics": {"latency_ms": 12.5}}\n'
        '{"ts": "2026-01-01T00:00:01Z", "host": "web-2", "metrics": {"latency_ms": 19.25}}\n'
    )
    stats = ParseStats()
    points = list(
        iter_stream_points(
            io.StringIO(payload),
            input_format="auto",
            value_field="metrics.latency_ms",
            ts_field="ts",
            group_by="host",
            stats=stats,
        )
    )

    assert stats.detected_format == "jsonl"
    assert stats.parsed_points == 2
    assert stats.skipped_lines == 0
    assert [p.value for p in points] == [12.5, 19.25]
    assert [p.series for p in points] == ["web-1", "web-2"]
    assert points[0].timestamp == "2026-01-01T00:00:00Z"


def test_parse_csv_with_header_and_grouping() -> None:
    payload = (
        "timestamp,service,latency\n"
        "2026-01-01T00:00:00Z,auth,42.1\n"
        "2026-01-01T00:00:01Z,billing,18.4\n"
    )
    stats = ParseStats()
    points = list(
        iter_stream_points(
            io.StringIO(payload),
            input_format="auto",
            value_field="latency",
            group_by="service",
            stats=stats,
        )
    )

    assert stats.detected_format == "csv"
    assert len(points) == 2
    assert points[0].series == "auth"
    assert points[0].value == 42.1
    assert points[0].timestamp == "2026-01-01T00:00:00Z"
    assert points[1].series == "billing"
    assert points[1].raw == {
        "timestamp": "2026-01-01T00:00:01Z",
        "service": "billing",
        "latency": "18.4",
    }


def test_parse_headerless_tsv() -> None:
    payload = "2026-01-01T00:00:00Z\tgpu-0\t71.5\n2026-01-01T00:00:01Z\tgpu-1\t68.0\n"
    stats = ParseStats()
    points = list(
        iter_stream_points(
            io.StringIO(payload),
            input_format="auto",
            value_field="2",
            ts_field="0",
            group_by="1",
            has_header=False,
            stats=stats,
        )
    )

    assert stats.detected_format == "tsv"
    assert [p.value for p in points] == [71.5, 68.0]
    assert [p.series for p in points] == ["gpu-0", "gpu-1"]
    assert points[0].timestamp == "2026-01-01T00:00:00Z"


def test_parse_raw_numbers_and_malformed_policies() -> None:
    payload = "10.0\nbad_val\nNaN\nInf\n12.5\n"
    err_buf = io.StringIO()
    stats = ParseStats()

    points = list(
        iter_stream_points(
            io.StringIO(payload),
            input_format="raw",
            on_error="warn",
            stats=stats,
            err_stream=err_buf,
        )
    )
    assert [p.value for p in points] == [10.0, 12.5]
    assert stats.skipped_lines == 3
    assert "warning: line 2" in err_buf.getvalue()

    with pytest.raises(ParseError, match="line 2"):
        list(iter_stream_points(io.StringIO(payload), input_format="raw", on_error="fail"))


def test_parse_jsonl_rejects_booleans_and_non_objects() -> None:
    payload = '{"value": true}\n[1, 2, 3]\n{"value": 42.0}\n'
    stats = ParseStats()
    points = list(
        iter_stream_points(
            io.StringIO(payload),
            input_format="jsonl",
            on_error="skip",
            stats=stats,
        )
    )
    assert [p.value for p in points] == [42.0]
    assert stats.skipped_lines == 2

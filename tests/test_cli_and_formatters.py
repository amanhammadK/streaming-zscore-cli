"""Unit and integration tests for formatters and CLI subcommands."""

from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

from stream_zscore.cli import main
from stream_zscore.formatters import render_ascii_sparkline


def test_render_ascii_sparkline_preserves_spikes_when_downsampling() -> None:
    values = [10.0] * 100
    flags = [False] * 100
    values[50] = 95.0
    flags[50] = True

    spark, markers = render_ascii_sparkline(values, width=25, anomaly_flags=flags)
    assert len(spark) == 25
    assert spark.isascii()
    assert "#" in spark
    assert "^" in markers


def test_render_ascii_sparkline_flatline_and_empty() -> None:
    assert render_ascii_sparkline([]) == ("", "")
    spark, markers = render_ascii_sparkline([5.0, 5.0, 5.0, 5.0], width=10)
    assert len(spark) == 4
    assert markers == ""


def test_cli_generate_piped_to_detect_jsonl_and_exit_code() -> None:
    gen_out = io.StringIO()
    assert main(["generate", "--count", "80", "--spikes", "2", "--seed", "7"], stdout=gen_out) == 0

    detect_out = io.StringIO()
    detect_err = io.StringIO()
    rc = main(
        [
            "detect",
            "--algo",
            "mad",
            "--window",
            "30",
            "--warmup",
            "15",
            "--group-by",
            "series",
            "--anomalies-only",
            "--exit-code",
        ],
        stdin=io.StringIO(gen_out.getvalue()),
        stdout=detect_out,
        stderr=detect_err,
    )
    assert rc == 1
    rows = [json.loads(line) for line in detect_out.getvalue().strip().splitlines()]
    assert len(rows) >= 2
    assert all(row["is_anomaly"] is True for row in rows)
    assert all(row["algorithm"] == "mad" for row in rows)


def test_cli_detect_table_and_csv_outputs_and_summary_footer() -> None:
    lines = "\n".join([f"{50.0 + (i % 3) * 0.2}" for i in range(25)] + ["120.0"]) + "\n"

    table_out = io.StringIO()
    table_err = io.StringIO()
    rc = main(
        ["detect", "--warmup", "10", "--format", "table", "--anomalies-only", "--summary"],
        stdin=io.StringIO(lines),
        stdout=table_out,
        stderr=table_err,
    )
    assert rc == 0
    assert "ANOMALY(HIGH)" in table_out.getvalue()
    assert "SPARKLINE" in table_err.getvalue()

    csv_out = io.StringIO()
    rc_csv = main(
        ["detect", "--warmup", "10", "--format", "csv", "--anomalies-only"],
        stdin=io.StringIO(lines),
        stdout=csv_out,
        stderr=io.StringIO(),
    )
    assert rc_csv == 0
    csv_lines = csv_out.getvalue().strip().splitlines()
    assert csv_lines[0].startswith("index,series,timestamp,value,score")
    assert len(csv_lines) == 2


def test_cli_summary_json_and_sparkline_from_file(tmp_path: Path) -> None:
    csv_file = tmp_path / "metrics.csv"
    rows = ["timestamp,host,cpu"]
    for i in range(30):
        val = 20.0 + (i % 2) * 0.5
        if i == 25:
            val = 95.0
        rows.append(f"2026-01-01T00:00:{i:02d}Z,node-a,{val}")
    csv_file.write_text("\n".join(rows) + "\n", encoding="utf-8")

    json_out = io.StringIO()
    rc = main(
        [
            "summary",
            str(csv_file),
            "--algo",
            "ewma",
            "--field",
            "cpu",
            "--group-by",
            "host",
            "--warmup",
            "10",
            "--format",
            "json",
        ],
        stdout=json_out,
        stderr=io.StringIO(),
    )
    assert rc == 0
    payload = json.loads(json_out.getvalue())
    assert payload["detected_format"] == "csv"
    assert payload["total_points"] == 30
    assert payload["total_anomalies"] >= 1
    assert payload["series"][0]["series"] == "node-a"

    spark_out = io.StringIO()
    rc2 = main(
        [
            "summary",
            str(csv_file),
            "--field",
            "cpu",
            "--group-by",
            "host",
            "--warmup",
            "10",
            "--format",
            "sparkline",
        ],
        stdout=spark_out,
        stderr=io.StringIO(),
    )
    assert rc2 == 0
    assert "node-a" in spark_out.getvalue()
    assert "^" in spark_out.getvalue()


def test_cli_error_exit_codes_and_algorithms_subcommand() -> None:
    alg_out = io.StringIO()
    assert main(["algorithms"], stdout=alg_out) == 0
    text = alg_out.getvalue()
    assert "welford" in text and "ewma" in text and "mad" in text

    # Missing file -> exit code 2
    err = io.StringIO()
    assert main(["detect", "nonexistent_metrics_file.csv"], stderr=err) == 2
    assert "not found" in err.getvalue()

    # Malformed stream with --on-error fail -> exit code 2
    err2 = io.StringIO()
    assert (
        main(
            ["detect", "--input-format", "raw", "--on-error", "fail"],
            stdin=io.StringIO("1.0\nbad\n"),
            stdout=io.StringIO(),
            stderr=err2,
        )
        == 2
    )
    assert "line 2" in err2.getvalue()

    # Zero anomalies with --exit-code -> exit code 0
    quiet_stream = "\n".join(["10.0", "10.1", "9.9", "10.0", "10.1", "9.9", "10.0"]) + "\n"
    assert (
        main(
            ["detect", "--warmup", "5", "--exit-code"],
            stdin=io.StringIO(quiet_stream),
            stdout=io.StringIO(),
            stderr=io.StringIO(),
        )
        == 0
    )


def test_cli_include_suppressed_and_include_raw() -> None:
    records = [
        {"ts": f"t{i}", "host": "edge", "v": 10.0 + (0.2 if i % 2 else -0.2)} for i in range(12)
    ]
    records.append({"ts": "t12", "host": "edge", "v": 80.0})
    records.append({"ts": "t13", "host": "edge", "v": 82.0})
    stream_text = "\n".join(json.dumps(r) for r in records) + "\n"

    out = io.StringIO()
    rc = main(
        [
            "detect",
            "--field",
            "v",
            "--ts-field",
            "ts",
            "--group-by",
            "host",
            "--warmup",
            "10",
            "--cooldown",
            "2",
            "--freeze-on-anomaly",
            "--anomalies-only",
            "--include-suppressed",
            "--include-raw",
        ],
        stdin=io.StringIO(stream_text),
        stdout=out,
        stderr=io.StringIO(),
    )
    assert rc == 0
    emitted = [json.loads(line) for line in out.getvalue().strip().splitlines()]
    assert len(emitted) == 2
    assert emitted[0]["is_anomaly"] is True
    assert emitted[0]["suppressed"] is False
    assert emitted[0]["raw"]["ts"] == "t12"
    assert emitted[1]["is_anomaly"] is False
    assert emitted[1]["suppressed"] is True


def test_python_module_help_exits_zero() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "stream_zscore", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "stream-zscore" in proc.stdout
    assert "detect" in proc.stdout

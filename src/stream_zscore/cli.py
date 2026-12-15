"""Command-line interface for streaming-zscore-cli (stream-zscore)."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from stream_zscore import __version__
from stream_zscore.detectors import ALGORITHM_REGISTRY
from stream_zscore.engine import EngineConfig, StreamAnomalyEngine
from stream_zscore.formatters import StreamWriter, format_summary_table
from stream_zscore.generator import generate_stream
from stream_zscore.parsers import ParseError, ParseStats, iter_stream_points


def _add_common_stream_args(parser: argparse.ArgumentParser) -> None:
    """Attach shared input and statistical detector options to a subparser."""
    parser.add_argument(
        "input",
        nargs="?",
        default="-",
        help="Input file path or '-' to read from stdin (default: -).",
    )

    det = parser.add_argument_group("detector options")
    det.add_argument(
        "-m",
        "--algo",
        choices=("welford", "ewma", "mad"),
        default="welford",
        help="Online detection algorithm (default: welford).",
    )
    det.add_argument(
        "-t",
        "--threshold",
        type=float,
        default=None,
        help="Anomaly score threshold (default: 3.0 for welford/ewma, 3.5 for mad).",
    )
    det.add_argument(
        "-w",
        "--warmup",
        type=int,
        default=20,
        help="Minimum observations per series before scoring alerts (default: 20).",
    )
    det.add_argument(
        "--window",
        type=int,
        default=50,
        help="Rolling window size W for the 'mad' detector (default: 50).",
    )
    det.add_argument(
        "--alpha",
        type=float,
        default=0.2,
        help="Smoothing factor in (0, 1] for the 'ewma' detector (default: 0.2).",
    )
    det.add_argument(
        "--cooldown",
        type=int,
        default=0,
        help=(
            "Suppress subsequent alerts per series for N observations after an alert (default: 0)."
        ),
    )
    det.add_argument(
        "--side",
        choices=("both", "upper", "lower"),
        default="both",
        help="Detect two-sided, upper-tail only, or lower-tail only breaches (default: both).",
    )
    det.add_argument(
        "--freeze-on-anomaly",
        action="store_true",
        help="Exclude breached points from updating baseline statistics.",
    )
    det.add_argument(
        "--min-scale",
        type=float,
        default=1e-9,
        help="Floor for scale denominator to prevent division by zero (default: 1e-9).",
    )

    inp = parser.add_argument_group("input parsing options")
    inp.add_argument(
        "-i",
        "--input-format",
        choices=("auto", "raw", "csv", "tsv", "jsonl"),
        default="auto",
        help="Input stream format (default: auto).",
    )
    inp.add_argument(
        "-f",
        "--field",
        default=None,
        help="Value field name (JSONL/CSV header) or 0-based column index.",
    )
    inp.add_argument(
        "--ts-field",
        default=None,
        help="Timestamp field name or 0-based column index.",
    )
    inp.add_argument(
        "-g",
        "--group-by",
        default=None,
        help="Field name or column index for independent multi-series tracking.",
    )
    inp.add_argument(
        "--delimiter",
        default=None,
        help="Custom column delimiter for CSV/TSV input.",
    )
    inp.add_argument(
        "--no-header",
        action="store_true",
        help="Treat the first CSV/TSV line as data rather than column names.",
    )
    inp.add_argument(
        "--on-error",
        choices=("warn", "skip", "fail"),
        default="warn",
        help="Policy for malformed lines or non-finite values (default: warn).",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="stream-zscore",
        description=(
            "Online streaming anomaly detector implementing Welford z-score, "
            "EWMA control charts, and rolling MAD over stdin, CSV, and JSONL."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  cat metrics.jsonl | stream-zscore detect --algo ewma --field latency_ms "
            "--group-by host --anomalies-only\n"
            "  stream-zscore generate --count 150 --spikes 3 | "
            "stream-zscore detect --format table --anomalies-only\n"
            "  stream-zscore summary metrics.csv --algo mad --group-by service\n"
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # detect subcommand
    detect_p = subparsers.add_parser(
        "detect",
        help="Stream observations and emit anomaly detections in real time.",
    )
    _add_common_stream_args(detect_p)
    out = detect_p.add_argument_group("output options")
    out.add_argument(
        "-o",
        "--format",
        choices=("jsonl", "table", "csv", "sparkline"),
        default="jsonl",
        help="Output format (default: jsonl).",
    )
    out.add_argument(
        "-a",
        "--anomalies-only",
        action="store_true",
        help="Emit only active anomaly rows.",
    )
    out.add_argument(
        "--include-suppressed",
        action="store_true",
        help="When --anomalies-only is set, also emit cooldown-suppressed rows.",
    )
    out.add_argument(
        "--include-raw",
        action="store_true",
        help="Include original parsed payload under 'raw' in JSONL output.",
    )
    out.add_argument(
        "--summary",
        action="store_true",
        help="Print per-series ASCII sparkline summary to stderr after EOF.",
    )
    out.add_argument(
        "--sparkline-width",
        type=int,
        default=40,
        help="Character width for ASCII sparklines (default: 40).",
    )
    out.add_argument(
        "--exit-code",
        action="store_true",
        help="Return exit code 1 if one or more anomalies are detected.",
    )

    # summary subcommand
    summary_p = subparsers.add_parser(
        "summary",
        help="Consume a stream and print per-series stats with ASCII sparklines.",
    )
    _add_common_stream_args(summary_p)
    sum_out = summary_p.add_argument_group("summary output options")
    sum_out.add_argument(
        "-o",
        "--format",
        choices=("sparkline", "json"),
        default="sparkline",
        help="Summary output format (default: sparkline).",
    )
    sum_out.add_argument(
        "--sparkline-width",
        type=int,
        default=40,
        help="Character width for ASCII sparklines (default: 40).",
    )
    sum_out.add_argument(
        "--exit-code",
        action="store_true",
        help="Return exit code 1 if one or more anomalies are detected.",
    )

    # generate subcommand
    gen_p = subparsers.add_parser(
        "generate",
        help="Generate synthetic telemetry streams with optional drift and spikes.",
    )
    gen_p.add_argument("--count", type=int, default=120, help="Points per series (default: 120).")
    gen_p.add_argument(
        "--series",
        default="api-us",
        help="Comma-separated series names (default: api-us).",
    )
    gen_p.add_argument(
        "--baseline", type=float, default=50.0, help="Baseline mean (default: 50.0)."
    )
    gen_p.add_argument(
        "--noise", type=float, default=2.0, help="Gaussian noise std (default: 2.0)."
    )
    gen_p.add_argument(
        "--drift",
        type=float,
        default=0.0,
        help="Linear drift added per step (default: 0.0).",
    )
    gen_p.add_argument("--spikes", type=int, default=3, help="Spikes per series (default: 3).")
    gen_p.add_argument(
        "--spike-magnitude",
        type=float,
        default=10.0,
        help="Spike height in units of noise std (default: 10.0).",
    )
    gen_p.add_argument("--seed", type=int, default=42, help="PRNG seed (default: 42).")
    gen_p.add_argument(
        "-o",
        "--format",
        choices=("jsonl", "csv", "raw"),
        default="jsonl",
        help="Generated output format (default: jsonl).",
    )

    # algorithms subcommand
    subparsers.add_parser(
        "algorithms",
        help="List supported streaming algorithms, memory bounds, and defaults.",
    )

    return parser


def _open_input(path_arg: str, stdin: TextIO) -> tuple[TextIO, bool]:
    if path_arg == "-":
        return stdin, False
    path = Path(path_arg)
    if not path.is_file():
        raise FileNotFoundError(f"input file not found: {path_arg}")
    return path.open("r", encoding="utf-8", errors="replace"), True


def _run_detect(
    args: argparse.Namespace,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
) -> int:
    config = EngineConfig(
        algorithm=args.algo,
        threshold=args.threshold,
        warmup=args.warmup,
        window=args.window,
        alpha=args.alpha,
        cooldown=args.cooldown,
        side=args.side,
        freeze_on_anomaly=args.freeze_on_anomaly,
        min_scale=args.min_scale,
        sparkline_width=max(args.sparkline_width, 256),
    )
    engine = StreamAnomalyEngine(config)
    parse_stats = ParseStats()
    writer = StreamWriter(
        stdout,
        output_format=args.format,
        include_raw=args.include_raw,
    )

    stream, should_close = _open_input(args.input, stdin)
    try:
        points = iter_stream_points(
            stream,
            input_format=args.input_format,
            value_field=args.field,
            ts_field=args.ts_field,
            group_by=args.group_by,
            delimiter=args.delimiter,
            has_header=not args.no_header,
            on_error=args.on_error,
            stats=parse_stats,
            err_stream=stderr,
        )
        for result in engine.process_stream(points):
            if args.format == "sparkline":
                continue
            if args.anomalies_only:
                if result.is_anomaly or (args.include_suppressed and result.suppressed):
                    writer.write_result(result)
            else:
                writer.write_result(result)
    finally:
        if should_close:
            stream.close()

    if args.format == "sparkline":
        stdout.write(
            format_summary_table(
                engine.summaries(),
                sparkline_width=args.sparkline_width,
            )
        )
    elif args.summary:
        stderr.write("\n")
        stderr.write(
            format_summary_table(
                engine.summaries(),
                sparkline_width=args.sparkline_width,
            )
        )

    if args.exit_code and engine.total_anomalies > 0:
        return 1
    return 0


def _run_summary(
    args: argparse.Namespace,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
) -> int:
    config = EngineConfig(
        algorithm=args.algo,
        threshold=args.threshold,
        warmup=args.warmup,
        window=args.window,
        alpha=args.alpha,
        cooldown=args.cooldown,
        side=args.side,
        freeze_on_anomaly=args.freeze_on_anomaly,
        min_scale=args.min_scale,
        sparkline_width=max(args.sparkline_width, 256),
    )
    engine = StreamAnomalyEngine(config)
    parse_stats = ParseStats()

    stream, should_close = _open_input(args.input, stdin)
    try:
        points = iter_stream_points(
            stream,
            input_format=args.input_format,
            value_field=args.field,
            ts_field=args.ts_field,
            group_by=args.group_by,
            delimiter=args.delimiter,
            has_header=not args.no_header,
            on_error=args.on_error,
            stats=parse_stats,
            err_stream=stderr,
        )
        for _ in engine.process_stream(points):
            pass
    finally:
        if should_close:
            stream.close()

    summaries = engine.summaries()
    if args.format == "json":
        payload = {
            "algorithm": args.algo,
            "detected_format": parse_stats.detected_format,
            "total_points": engine.total_points,
            "total_anomalies": engine.total_anomalies,
            "total_suppressed": engine.total_suppressed,
            "skipped_lines": parse_stats.skipped_lines,
            "series": [s.to_dict() for s in summaries],
        }
        stdout.write(json.dumps(payload, indent=2) + "\n")
    else:
        stdout.write(
            format_summary_table(
                summaries,
                sparkline_width=args.sparkline_width,
            )
        )

    if args.exit_code and engine.total_anomalies > 0:
        return 1
    return 0


def _run_generate(args: argparse.Namespace, stdout: TextIO) -> int:
    series = [s.strip() for s in args.series.split(",") if s.strip()]
    if not series:
        raise ValueError("--series must contain at least one non-empty name")
    for line in generate_stream(
        count=args.count,
        series=series,
        baseline=args.baseline,
        noise=args.noise,
        drift=args.drift,
        spikes=args.spikes,
        spike_magnitude=args.spike_magnitude,
        seed=args.seed,
        output_format=args.format,
    ):
        stdout.write(line + "\n")
    return 0


def _run_algorithms(stdout: TextIO) -> int:
    header = f"{'ALGORITHM':<10}  {'MEMORY':<8}  {'DEFAULT_T':<10}  {'BEST FOR'}"
    stdout.write(header + "\n")
    stdout.write("-" * 82 + "\n")
    for name, info in ALGORITHM_REGISTRY.items():
        line = (
            f"{name:<10}  {info['memory']:<8}  {info['default_threshold']:<10}  {info['best_for']}"
        )
        stdout.write(line + "\n")
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """CLI entrypoint returning a POSIX exit code."""
    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout
    err_stream = stderr if stderr is not None else sys.stderr

    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else 2

    try:
        if args.command == "detect":
            return _run_detect(args, in_stream, out_stream, err_stream)
        if args.command == "summary":
            return _run_summary(args, in_stream, out_stream, err_stream)
        if args.command == "generate":
            return _run_generate(args, out_stream)
        if args.command == "algorithms":
            return _run_algorithms(out_stream)
    except BrokenPipeError:
        return 0
    except (ValueError, FileNotFoundError, ParseError) as exc:
        print(f"stream-zscore: error: {exc}", file=err_stream)
        return 2

    return 2

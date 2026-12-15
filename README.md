# streaming-zscore-cli

`streaming-zscore-cli` (`stream-zscore`) is a zero-dependency, Unix-pipe-friendly online anomaly detector for numeric telemetry streams. It reads raw numbers, CSV/TSV, or JSONL from `stdin` or files and evaluates observations in a single pass with bounded `O(1)` or `O(W)` memory per series.

Three complementary statistical detectors are included:

- **Welford z-score (`welford`)**: `O(1)` memory running mean and sample variance for stationary, roughly Gaussian streams.
- **EWMA control chart (`ewma`)**: `O(1)` memory exponentially weighted mean and variance that tracks gradual baseline drift.
- **Rolling MAD (`mad`)**: `O(W)` memory modified z-score using rolling median absolute deviation (with MeanAD fallback for quantized streams) for heavy-tailed or bursty metrics.

## Architecture

```text
  stdin / file
  (raw | csv | tsv | jsonl)
         |
         v
  +-------------------+     auto-detect format, extract value/ts/series,
  |   Stream Parser   |---> skip or fail on malformed lines & NaN/Inf
  +-------------------+
         |  DataPoint(index, series, timestamp, value)
         v
  +-------------------+     per-series state keyed by --group-by
  |  Anomaly Engine   |---> [ warmup ] -> [ Welford | EWMA | Rolling MAD ]
  +-------------------+                          |
         |  DetectionResult                      v
         |                              [ cooldown suppression ]
         v
  +-------------------+
  |  Stream Writer /  |---> jsonl | table | csv | ASCII sparkline summary
  |  Summary Renderer |
  +-------------------+
```

Incoming points are always scored against the prior baseline state before updating the estimator so a single spike cannot inflate variance and mask itself. Optional `--freeze-on-anomaly` prevents confirmed outliers from contaminating subsequent baseline statistics.

## Installation

Requires Python 3.10+ with no third-party runtime dependencies.

```bash
pip install git+https://github.com/amanhammadK/streaming-zscore-cli.git
```

Verify installation:

```bash
stream-zscore --version
stream-zscore algorithms
```

## Quick Start

### 1. Stream JSONL metrics over stdin and emit anomalies as a table

```bash
stream-zscore generate --count 100 --series "api-us,api-eu" --spikes 2 --seed 42 \
  | stream-zscore detect --algo ewma --group-by series --anomalies-only --format table
```

Sample output:

```text
   IDX  SERIES          TIMESTAMP                  VALUE     SCORE      CENTER      SCALE  STATUS
-------------------------------------------------------------------------------------------------
    50  api-us          2026-01-15T12:00:25Z      29.060    -13.94      50.163      1.514  ANOMALY(LOW)
    53  api-eu          2026-01-15T12:00:26Z      69.671     +3.35      64.971      1.403  ANOMALY(HIGH)
    57  api-eu          2026-01-15T12:00:28Z      47.844     -7.35      65.289      2.374  ANOMALY(LOW)
   108  api-us          2026-01-15T12:00:54Z      45.248     -3.37      51.133      1.744  ANOMALY(LOW)
   122  api-us          2026-01-15T12:01:01Z      30.440    -10.17      50.099      1.933  ANOMALY(LOW)
   129  api-eu          2026-01-15T12:01:04Z      42.394    -14.10      64.602      1.576  ANOMALY(LOW)
```

### 2. Summarize multi-series streams with 7-bit ASCII sparklines

```bash
stream-zscore generate --count 100 --series "api-us,api-eu" --spikes 2 --seed 42 \
  | stream-zscore summary --algo mad --group-by series --sparkline-width 32
```

Sample output (`^` marks anomaly buckets beneath the sparkline):

```text
SERIES         N   ANOM   SUPP        MIN       MEAN        MAX  SPARKLINE
-------------------------------------------------------------------------------------------------
api-us       100      2      0      29.06      49.89      54.57  |+****=**_*+**=*##=#_###+***=+++#|
                                                                          ^          ^
api-eu       100      2      0      42.39      64.78      69.67  |+**++++*#,+#*+*+***+_+*#**#**+*#|
                                                                           ^          ^
```

### 3. Pipe nested JSONL logs with cooldown and CI exit codes

```bash
cat metrics.jsonl | stream-zscore detect \
  --algo welford \
  --field metrics.latency_ms \
  --ts-field ts \
  --group-by host \
  --warmup 30 \
  --cooldown 5 \
  --freeze-on-anomaly \
  --anomalies-only \
  --exit-code
```

Sample JSONL output:

```json
{"index":25,"series":"api-us","value":29.5187,"score":-14.669564,"threshold":3.0,"center":50.051616,"scale":1.399695,"is_anomaly":true,"suppressed":false,"in_warmup":false,"direction":"low","algorithm":"welford","timestamp":"2026-01-15T12:00:25Z"}
```

## Subcommands

| Subcommand | Description |
| --- | --- |
| `detect [INPUT]` | Stream observations from `stdin` or a file and emit detections in `jsonl`, `table`, `csv`, or `sparkline` format. |
| `summary [INPUT]` | Consume a stream and output per-series statistics with ASCII sparklines or structured JSON (`--format json`). |
| `generate` | Emit deterministic synthetic streams (`jsonl`, `csv`, or `raw`) with configurable drift and injected spikes. |
| `algorithms` | Print supported detection algorithms, memory complexity, default thresholds, and recommended workloads. |

## Key Flags (`detect` and `summary`)

| Flag | Default | Description |
| --- | --- | --- |
| `-m, --algo` | `welford` | Statistical detector: `welford`, `ewma`, or `mad`. |
| `-t, --threshold` | `3.0` (`3.5` for `mad`) | Anomaly score threshold. |
| `-w, --warmup` | `20` | Minimum observations per series before emitting alerts. |
| `--window` | `50` | Rolling window size `W` for `mad`. |
| `--alpha` | `0.2` | Smoothing factor in `(0, 1]` for `ewma`. |
| `--cooldown` | `0` | Suppress subsequent alerts per series for `N` observations after an emitted alert. |
| `--side` | `both` | Tail direction: `both`, `upper`, or `lower`. |
| `--freeze-on-anomaly` | `false` | Do not update baseline statistics with breached points. |
| `-i, --input-format` | `auto` | Stream parser mode: `auto`, `raw`, `csv`, `tsv`, or `jsonl`. |
| `-f, --field` | auto | Value field name (supports dot-notation in JSONL) or 0-based column index. |
| `--ts-field` | auto | Timestamp field name or 0-based column index. |
| `-g, --group-by` | none | Field name or column index for independent multi-series state. |
| `--on-error` | `warn` | Malformed input handling: `warn`, `skip`, or `fail`. |
| `-o, --format` | `jsonl` | Output format (`detect`: `jsonl`, `table`, `csv`, `sparkline`; `summary`: `sparkline`, `json`). |
| `-a, --anomalies-only` | `false` | Emit only active anomaly records (`detect`). |
| `--include-suppressed` | `false` | Also emit cooldown-suppressed records when `--anomalies-only` is set (`detect`). |
| `--summary` | `false` | Print per-series ASCII sparkline summary to `stderr` after EOF (`detect`). |
| `--exit-code` | `false` | Exit with code `1` when one or more active anomalies are detected. |

## Exit Codes

- `0`: Completed with no errors (and no anomalies when `--exit-code` is set).
- `1`: One or more active anomalies detected with `--exit-code`.
- `2`: Invalid CLI arguments, missing input file, or parse failure under `--on-error fail`.

## Python Library Usage

```python
from stream_zscore import DataPoint, EngineConfig, StreamAnomalyEngine

engine = StreamAnomalyEngine(
    EngineConfig(algorithm="ewma", alpha=0.2, warmup=15, cooldown=3, freeze_on_anomaly=True)
)

for idx, value in enumerate([10.1, 9.9, 10.2] * 6 + [45.0]):
    result = engine.process_point(DataPoint(value=value, index=idx, series="checkout"))
    if result.is_anomaly:
        print(result.index, result.value, round(result.score, 2))
```

## Development and Testing

```bash
pip install -e ".[dev]"
ruff format --check src tests
ruff check src tests
pytest -q
```

## License

MIT License. Copyright (c) 2026 Aman Hammad.

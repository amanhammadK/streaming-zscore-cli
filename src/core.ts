import { readFileSync } from "fs";
import { fileURLToPath } from "url";
import { dirname, join } from "path";

const __dirname = dirname(fileURLToPath(import.meta.url));
const DATA_PATH = join(__dirname, "..", "data", "dataset.json");

export interface DataRecord { [key: string]: any; }

function load(): DataRecord[] {
  try {
    return JSON.parse(readFileSync(DATA_PATH, "utf-8"));
  } catch {
    return [];
  }
}

function mean(vals: number[]): number { return vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : 0; }
function stddev(vals: number[]): number {
  if (vals.length < 2) return 0;
  const m = mean(vals);
  return Math.sqrt(vals.reduce((s, v) => s + (v - m) ** 2, 0) / (vals.length - 1));
}
function median(vals: number[]): number {
  if (!vals.length) return 0;
  const s = [...vals].sort((a, b) => a - b);
  const mid = Math.floor(s.length / 2);
  return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
}
function percentile(vals: number[], p: number): number {
  if (!vals.length) return 0;
  const s = [...vals].sort((a, b) => a - b);
  const idx = (p / 100) * (s.length - 1);
  const lo = Math.floor(idx), hi = Math.ceil(idx);
  return lo === hi ? s[lo] : s[lo] + (s[hi] - s[lo]) * (idx - lo);
}
function round(n: number | null | undefined, dp = 4): number | null {
  if (n == null || isNaN(n)) return null;
  return Math.round(n * 10 ** dp) / 10 ** dp;
}
function isAnomalous(r: DataRecord): boolean {
  return r.is_anomaly === true || r.is_anomaly === "true";
}

type Predictions = boolean[];

interface Detector {
  name: string;
  predict: (rows: DataRecord[]) => Predictions;
}

function zscoreDetector(threshold: number): Detector {
  return {
    name: `zscore_${threshold}`,
    predict: (rows) => {
      const groups: Record<string, number[]> = {};
      for (const r of rows) {
        if (r.value === null || r.value === undefined || isNaN(Number(r.value))) continue;
        (groups[String(r.sensor)] = groups[String(r.sensor)] || []).push(Number(r.value));
      }
      const statsMap: Record<string, { m: number; s: number }> = {};
      for (const [k, vals] of Object.entries(groups)) statsMap[k] = { m: mean(vals), s: stddev(vals) };
      return rows.map((r) => {
        if (r.value === null || r.value === undefined || isNaN(Number(r.value))) return false;
        const st = statsMap[String(r.sensor)];
        if (!st || st.s === 0) return false;
        return Math.abs((Number(r.value) - st.m) / st.s) > threshold;
      });
    },
  };
}

function iqrDetector(multiplier: number): Detector {
  return {
    name: `iqr_${multiplier}`,
    predict: (rows) => {
      const groups: Record<string, number[]> = {};
      for (const r of rows) {
        if (r.value === null || r.value === undefined || isNaN(Number(r.value))) continue;
        (groups[String(r.sensor)] = groups[String(r.sensor)] || []).push(Number(r.value));
      }
      const bounds: Record<string, { lo: number; hi: number }> = {};
      for (const [k, vals] of Object.entries(groups)) {
        const q1 = percentile(vals, 25), q3 = percentile(vals, 75);
        const iqr = q3 - q1;
        bounds[k] = { lo: q1 - multiplier * iqr, hi: q3 + multiplier * iqr };
      }
      return rows.map((r) => {
        if (r.value === null || r.value === undefined || isNaN(Number(r.value))) return false;
        const b = bounds[String(r.sensor)];
        if (!b) return false;
        const v = Number(r.value);
        return v < b.lo || v > b.hi;
      });
    },
  };
}

function rollingDetector(window: number, k: number): Detector {
  return {
    name: `rolling_mad_${window}_${k}`,
    predict: (rows) => {
      const groups: Record<string, number[]> = {};
      for (const r of rows) {
        if (r.value === null || r.value === undefined || isNaN(Number(r.value))) continue;
        (groups[String(r.sensor)] = groups[String(r.sensor)] || []).push(Number(r.value));
      }
      const rollingMap: Record<string, { med: number; mad: number }[]> = {};
      for (const [sensor, vals] of Object.entries(groups)) {
        const arr: { med: number; mad: number }[] = [];
        for (let i = 0; i < vals.length; i++) {
          const win = vals.slice(Math.max(0, i - window + 1), i + 1);
          const med = median(win);
          const devs = win.map((v) => Math.abs(v - med));
          arr.push({ med, mad: median(devs) || 1e-9 });
        }
        rollingMap[sensor] = arr;
      }
      const counter: Record<string, number> = {};
      return rows.map((r) => {
        const sensor = String(r.sensor);
        if (r.value === null || r.value === undefined || isNaN(Number(r.value))) return false;
        const idx = counter[sensor] || 0;
        counter[sensor] = idx + 1;
        const cell = rollingMap[sensor]?.[idx];
        if (!cell) return false;
        return Math.abs(Number(r.value) - cell.med) > k * cell.mad;
      });
    },
  };
}

function evaluate(pred: Predictions, rows: DataRecord[]): DataRecord {
  let tp = 0, fp = 0, tn = 0, fn = 0;
  for (let i = 0; i < rows.length; i++) {
    const actual = isAnomalous(rows[i]);
    if (pred[i]) {
      if (actual) tp++; else fp++;
    } else {
      if (actual) fn++; else tn++;
    }
  }
  const precision = tp + fp > 0 ? tp / (tp + fp) : 0;
  const recall = tp + fn > 0 ? tp / (tp + fn) : 0;
  const specificity = tn + fp > 0 ? tn / (tn + fp) : 0;
  const f1 = precision + recall > 0 ? (2 * precision * recall) / (precision + recall) : 0;
  return {
    tp, fp, tn, fn,
    precision: round(precision),
    recall: round(recall),
    f1: round(f1),
    specificity: round(specificity),
    accuracy: round((tp + tn) / rows.length),
    balancedAccuracy: round((recall + specificity) / 2),
  };
}

export interface QueryResult {
  total: number;
  returned: number;
  offset: number;
  records: DataRecord[];
}

export async function query(
  filters: DataRecord = {},
  limit = 25,
  offset = 0,
  sortBy?: string,
  sortDir: "asc" | "desc" = "asc"
): Promise<QueryResult> {
  let rows = load();
  for (const [key, value] of Object.entries(filters)) {
    rows = rows.filter((r) => String(r[key]) === String(value));
  }
  if (sortBy) {
    rows.sort((a, b) => {
      const va = a[sortBy], vb = b[sortBy];
      if (va === vb) return 0;
      const cmp = va < vb ? -1 : 1;
      return sortDir === "asc" ? cmp : -cmp;
    });
  }
  const total = rows.length;
  const records = rows.slice(offset, offset + limit);
  return { total, returned: records.length, offset, records };
}

export async function getRecord(idValue: string, idField = "id"): Promise<DataRecord | null> {
  const rows = load();
  return rows.find((r) => String(r[idField]) === String(idValue)) ?? null;
}

export async function stats(fields?: string[]): Promise<DataRecord> {
  const rows = load();
  const numeric: Record<string, number[]> = {};
  const categorical: Record<string, Record<string, number>> = {};
  for (const r of rows) {
    for (const [k, v] of Object.entries(r)) {
      if (fields && !fields.includes(k)) continue;
      if (typeof v === "number" && !isNaN(v)) {
        (numeric[k] = numeric[k] || []).push(v);
      } else if (typeof v === "string" || typeof v === "boolean") {
        const key = String(v);
        if (!categorical[k]) categorical[k] = {};
        categorical[k][key] = (categorical[k][key] || 0) + 1;
      }
    }
  }
  const numericFields: Record<string, any> = {};
  for (const [k, vals] of Object.entries(numeric)) {
    numericFields[k] = {
      min: round(Math.min(...vals)), max: round(Math.max(...vals)),
      mean: round(mean(vals)), median: round(median(vals)),
      stddev: round(stddev(vals)), p25: round(percentile(vals, 25)),
      p75: round(percentile(vals, 75)), p95: round(percentile(vals, 95)),
    };
  }
  return { count: rows.length, numericFields, categoricalFields: categorical };
}

/* ------------------------- Benchmark Suite ------------------------- */

export async function evaluateDetector(params: any = {}): Promise<DataRecord> {
  const rows = load();
  const method = params.method || "zscore";
  let detector: Detector;
  switch (method) {
    case "zscore": detector = zscoreDetector(Number(params.threshold) || 2.5); break;
    case "iqr": detector = iqrDetector(Number(params.multiplier) || 1.5); break;
    case "rolling_mad": detector = rollingDetector(Number(params.window) || 24, Number(params.k) || 4); break;
    default: detector = zscoreDetector(Number(params.threshold) || 2.5);
  }
  const pred = detector.predict(rows);
  const metrics = evaluate(pred, rows);
  return {
    datasetRows: rows.length,
    groundTruthAnomalies: rows.filter(isAnomalous).length,
    detector: detector.name,
    predictions: pred.filter(Boolean).length,
    confusionMatrix: { truePositive: metrics.tp, falsePositive: metrics.fp, trueNegative: metrics.tn, falseNegative: metrics.fn },
    metrics: { precision: metrics.precision, recall: metrics.recall, f1: metrics.f1, specificity: metrics.specificity, accuracy: metrics.accuracy, balancedAccuracy: metrics.balancedAccuracy },
  };
}

export async function falsePositiveAnalysis(params: any = {}): Promise<DataRecord> {
  const rows = load();
  const detector = zscoreDetector(Number(params.threshold) || 2.5);
  const pred = detector.predict(rows);
  const fps: DataRecord[] = [];
  for (let i = 0; i < rows.length; i++) {
    if (pred[i] && !isAnomalous(rows[i])) fps.push(rows[i]);
  }
  const bySensor: Record<string, number> = {};
  const byMachine: Record<string, number> = {};
  const byHour: Record<string, number> = {};
  const bySeverity: Record<string, number> = {};
  for (const r of fps) {
    bySensor[String(r.sensor)] = (bySensor[String(r.sensor)] || 0) + 1;
    byMachine[String(r.machine_id)] = (byMachine[String(r.machine_id)] || 0) + 1;
    const h = new Date(r.timestamp).getHours();
    byHour[`${h}`] = (byHour[`${h}`] || 0) + 1;
    bySeverity[String(r.anomaly_type || "none")] = (bySeverity[String(r.anomaly_type || "none")] || 0) + 1;
  }
  const fpRate = rows.length ? fps.length / rows.length : 0;
  return {
    detector: detector.name,
    totalRecords: rows.length,
    falsePositives: fps.length,
    falsePositiveRatePct: round(fpRate * 100),
    bySensor: Object.entries(bySensor).sort((a, b) => b[1] - a[1]),
    byMachine: Object.entries(byMachine).sort((a, b) => b[1] - a[1]),
    byHourOfDay: Object.entries(byHour).sort((a, b) => Number(a[0]) - Number(b[0])),
    byReportedType: Object.entries(bySeverity).sort((a, b) => b[1] - a[1]),
    sampleFalsePositives: fps.slice(0, 5).map((r) => ({ id: r.id, sensor: r.sensor, value: r.value, machine_id: r.machine_id })),
  };
}

export async function baselineComparison(): Promise<DataRecord> {
  const rows = load();
  const detectors = [zscoreDetector(2.5), zscoreDetector(3), iqrDetector(1.5), iqrDetector(3), rollingDetector(24, 4), rollingDetector(48, 5)];
  const results: DataRecord[] = [];
  for (const d of detectors) {
    const pred = d.predict(rows);
    const m = evaluate(pred, rows);
    results.push({
      detector: d.name,
      flagged: pred.filter(Boolean).length,
      precision: m.precision, recall: m.recall, f1: m.f1,
      specificity: m.specificity, balancedAccuracy: m.balancedAccuracy,
      fp: m.fp, fn: m.fn,
    });
  }
  results.sort((a, b) => Number(b.f1 ?? 0) - Number(a.f1 ?? 0));
  return {
    groundTruthAnomalies: rows.filter(isAnomalous).length,
    totalRecords: rows.length,
    rankings: results,
    bestByF1: results[0] || null,
  };
}

export async function thresholdSweep(): Promise<DataRecord> {
  const rows = load();
  const thresholds = [1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5];
  const curve: DataRecord[] = [];
  for (const t of thresholds) {
    const pred = zscoreDetector(t).predict(rows);
    const m = evaluate(pred, rows);
    curve.push({ threshold: t, precision: m.precision, recall: m.recall, f1: m.f1, fp: m.fp, fn: m.fn });
  }
  const best = [...curve].sort((a, b) => Number(b.f1 ?? 0) - Number(a.f1 ?? 0))[0];
  return {
    totalRecords: rows.length,
    groundTruthAnomalies: rows.filter(isAnomalous).length,
    precisionRecallCurve: curve,
    optimalThreshold: best || null,
    areaUnderPrecisionRecall: round(mean(curve.map((c) => Number(c.f1 ?? 0))), 3),
  };
}

export async function injectAnomalies(params: any = {}): Promise<DataRecord> {
  const rows = load();
  const count = Math.min(Math.max(Number(params.count) || 20, 1), rows.length);
  const severity = Number(params.severity) || 5;
  const type = params.type || "spike";
  const rowsCopy = rows.map((r) => ({ ...r }));
  const injected = new Set<number>();
  while (injected.size < count) {
    injected.add(Math.floor(Math.random() * rowsCopy.length));
  }
  for (const idx of injected) {
    const r = rowsCopy[idx];
    const base = typeof r.value === "number" ? r.value : 1;
    const delta = type === "drop" ? -base * 0.2 * severity : type === "contextual" ? (Math.random() - 0.5) * base * 0.15 * severity : base * 0.2 * severity;
    r.value = round(Number((base + delta).toFixed(4)), 4) as number;
    r.is_anomaly = true;
    r.anomaly_type = type;
    r.severity = round(Math.min(1, severity / 10), 2);
    r.expected_value = base;
    r.deviation = round(Math.abs(delta), 4);
  }
  const pred = zscoreDetector(2.5).predict(rowsCopy);
  const m = evaluate(pred, rowsCopy);
  return {
    injectedCount: count,
    injectionType: type,
    severityScale: severity,
    totalRecords: rowsCopy.length,
    anomaliesAfterInjection: rowsCopy.filter(isAnomalous).length,
    detectorRecallOnInjected: round(injected.size ? [...injected].filter((i) => pred[i]).length / injected.size : 0),
    evaluation: { precision: m.precision, recall: m.recall, f1: m.f1 },
    injectedSample: [...injected].slice(0, 5).map((i) => ({ id: rowsCopy[i].id, sensor: rowsCopy[i].sensor, value: rowsCopy[i].value, type: rowsCopy[i].anomaly_type })),
  };
}

export async function detectorSummary(): Promise<DataRecord> {
  const rows = load();
  const anomalies = rows.filter(isAnomalous);
  const bySensor: Record<string, number> = {};
  const byType: Record<string, number> = {};
  const byMachine: Record<string, number> = {};
  const nullCount = rows.filter((r) => r.value === null || r.value === undefined).length;
  for (const r of rows) {
    bySensor[String(r.sensor)] = (bySensor[String(r.sensor)] || 0) + 1;
    byMachine[String(r.machine_id)] = (byMachine[String(r.machine_id)] || 0) + 1;
  }
  for (const r of anomalies) {
    byType[String(r.anomaly_type || "unknown")] = (byType[String(r.anomaly_type || "unknown")] || 0) + 1;
  }
  const severity = anomalies.map((r) => Number(r.severity) || 0);
  const bySensorAnomaly: Record<string, number> = {};
  for (const r of anomalies) bySensorAnomaly[String(r.sensor)] = (bySensorAnomaly[String(r.sensor)] || 0) + 1;
  return {
    totalRecords: rows.length,
    anomalyCount: anomalies.length,
    anomalyRatePct: round((anomalies.length / rows.length) * 100),
    nullValueCount: nullCount,
    sensors: Object.keys(bySensor).map((s) => ({
      sensor: s, records: bySensor[s], anomalies: bySensorAnomaly[s] || 0,
      anomalyRatePct: round(((bySensorAnomaly[s] || 0) / bySensor[s]) * 100),
    })),
    anomalyTypes: Object.entries(byType).sort((a, b) => b[1] - a[1]),
    severityDistribution: {
      mean: round(mean(severity)), max: round(Math.max(...severity, 0)),
      p90: round(percentile(severity, 90)),
    },
    machines: Object.keys(byMachine).length,
  };
}

/* ------------------------- processItem dispatcher ------------------------- */

export async function processItem(input: string, params: any = {}): Promise<any> {
  const action = (params.action || "query") as string;
  const timestamp = new Date().toISOString();
  try {
    switch (action) {
      case "query":
        return { status: "completed", input, result: await query(params.filters || {}, params.limit || 25, params.offset || 0), timestamp };
      case "stats":
        return { status: "completed", input, result: await stats(params.fields), timestamp };
      case "evaluate":
        return { status: "completed", input, result: await evaluateDetector(params), timestamp };
      case "false_positives":
        return { status: "completed", input, result: await falsePositiveAnalysis(params), timestamp };
      case "baseline_comparison":
        return { status: "completed", input, result: await baselineComparison(), timestamp };
      case "threshold_sweep":
        return { status: "completed", input, result: await thresholdSweep(), timestamp };
      case "inject":
        return { status: "completed", input, result: await injectAnomalies(params), timestamp };
      case "summary":
        return { status: "completed", input, result: await detectorSummary(), timestamp };
      default:
        return { status: "error", input, error: `Unknown action: ${action}`, timestamp };
    }
  } catch (e) {
    return { status: "error", input, error: String(e), timestamp };
  }
}
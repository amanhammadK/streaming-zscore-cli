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

// ============================================================================
// ANOMALY DETECTION BENCHMARK SUITE
// Real analytics: benchmark harness with precision/recall/F1, false-positive
// analysis, baseline comparison, and configurable anomaly injection.
// ============================================================================

function round2(v: number): number {
  return Math.round(v * 100) / 100;
}

function groupBy(rows: Record[], key: string): Record<string, Record[]> {
  const out: Record<string, Record[]> = {};
  for (const r of rows) {
    const k = String(r[key] ?? "null");
    (out[k] = out[k] || []).push(r);
  }
  return out;
}

type Detector = (values: number[], threshold: number) => number[];

const zscoreDetector: Detector = (values, threshold) => {
  const m = mean(values);
  const s = stddev(values) || 1;
  return values.map((v) => (Math.abs(v - m) / s > threshold ? 1 : 0));
};

const iqrDetector: Detector = (values) => {
  const sorted = [...values].sort((a, b) => a - b);
  const q1 = percentile(sorted, 25);
  const q3 = percentile(sorted, 75);
  const iqr = q3 - q1;
  return values.map((v) => (v < q1 - 1.5 * iqr || v > q3 + 1.5 * iqr ? 1 : 0));
};

const madDetector: Detector = (values, threshold = 3) => {
  const med = median(values);
  const deviations = values.map((v) => Math.abs(v - med));
  const mad = median(deviations) || 1;
  return values.map((v) => (0.6745 * Math.abs(v - med) / mad > threshold ? 1 : 0));
};

const detectorRegistry: Record<string, Detector> = {
  zscore: zscoreDetector,
  iqr: iqrDetector,
  mad: madDetector,
};

function confusion(actual: number[], predicted: number[]): { tp: number; fp: number; tn: number; fn: number } {
  let tp = 0, fp = 0, tn = 0, fn = 0;
  for (let i = 0; i < actual.length; i++) {
    if (predicted[i] === 1 && actual[i] === 1) tp++;
    else if (predicted[i] === 1 && actual[i] === 0) fp++;
    else if (predicted[i] === 0 && actual[i] === 0) tn++;
    else if (predicted[i] === 0 && actual[i] === 1) fn++;
  }
  return { tp, fp, tn, fn };
}

function metrics(c: { tp: number; fp: number; tn: number; fn: number }): Record {
  const precision = c.tp + c.fp > 0 ? c.tp / (c.tp + c.fp) : 0;
  const recall = c.tp + c.fn > 0 ? c.tp / (c.tp + c.fn) : 0;
  const specificity = c.tn + c.fp > 0 ? c.tn / (c.tn + c.fp) : 0;
  const f1 = precision + recall > 0 ? (2 * precision * recall) / (precision + recall) : 0;
  const accuracy = (c.tp + c.tn) / Math.max(c.tp + c.tn + c.fp + c.fn, 1);
  return {
    precision: round2(precision),
    recall: round2(recall),
    f1: round2(f1),
    specificity: round2(specificity),
    accuracy: round2(accuracy),
  };
}

export async function benchmark(method = "zscore", threshold = 3, sensor?: string): Promise<Record> {
  let rows = load();
  if (sensor) rows = rows.filter((r) => String(r.sensor) === sensor);
  if (rows.length < 20) return { method, error: "insufficient data" };
  rows.sort((a, b) => String(a.timestamp).localeCompare(String(b.timestamp)));
  const values = rows.map((r) => Number(r.value));
  const actual = rows.map((r) => (r.is_anomaly === true ? 1 : 0));
  const detector = detectorRegistry[method];
  if (!detector) return { method, error: `unknown detector ${method}; use zscore|iqr|mad` };
  const predicted = detector(values, threshold);
  const c = confusion(actual, predicted);
  const anomalies = predicted
    .map((p, i) => ({ predicted: p, row: rows[i] }))
    .filter((x) => x.predicted === 1)
    .map((x) => ({
      id: x.row.id,
      timestamp: x.row.timestamp,
      sensor: x.row.sensor,
      value: x.row.value,
      groundTruth: x.row.is_anomaly,
    }));
  return {
    detector: method,
    threshold,
    sensor: sensor || "all",
    samples: values.length,
    anomaliesDetected: anomalies.length,
    trueAnomaliesInData: actual.reduce((s, v) => s + v, 0),
    confusionMatrix: c,
    metrics: metrics(c),
    detectedPoints: anomalies.slice(0, 20),
  };
}

export async function falsePositiveAnalysis(method = "zscore", threshold = 3): Promise<Record> {
  const rows = load().sort((a, b) => String(a.timestamp).localeCompare(String(b.timestamp)));
  const values = rows.map((r) => Number(r.value));
  const detector = detectorRegistry[method];
  const predicted = detector(values, threshold);
  const bySensor = groupBy(rows, "sensor");
  const byType = groupBy(rows, "anomaly_type");
  const perSensor: Record[] = [];
  const fpSensors: Record<string, number> = {};
  let totalFp = 0;
  let totalFn = 0;
  for (const [s, g] of Object.entries(bySensor)) {
    const idx = rows.map((r, i) => (String(r.sensor) === s ? i : -1)).filter((i) => i >= 0);
    let fp = 0, fn = 0;
    for (const i of idx) {
      if (predicted[i] === 1 && rows[i].is_anomaly !== true) fp++;
      if (predicted[i] === 0 && rows[i].is_anomaly === true) fn++;
    }
    fpSensors[s] = fp;
    totalFp += fp;
    totalFn += fn;
    perSensor.push({
      sensor: s,
      samples: g.length,
      falsePositives: fp,
      falseNegatives: fn,
      fpRatePct: round2((fp / Math.max(g.length, 1)) * 100),
    });
  }
  perSensor.sort((a, b) => b.falsePositives - a.falsePositives);
  const byTypeCount: Record<string, { total: number; missed: number }> = {};
  for (const [t, g] of Object.entries(byType)) {
    const idx = rows.map((r, i) => String(r.anomaly_type) === t && r.is_anomaly === true ? i : -1).filter((i) => i >= 0);
    let missed = 0;
    for (const i of idx) if (predicted[i] === 0) missed++;
    byTypeCount[t] = { total: g.length, missed };
  }
  return {
    detector: method,
    threshold,
    totalFalsePositives: totalFp,
    totalFalseNegatives: totalFn,
    falsePositiveRatePct: round2((totalFp / Math.max(rows.length, 1)) * 100),
    perSensor: perSensor.slice(0, 10),
    missedByAnomalyType: byTypeCount,
  };
}

export async function baselineComparison(): Promise<Record> {
  const rows = load().sort((a, b) => String(a.timestamp).localeCompare(String(b.timestamp)));
  const values = rows.map((r) => Number(r.value));
  const actual = rows.map((r) => (r.is_anomaly === true ? 1 : 0));
  const results: Record[] = [];
  for (const method of ["zscore", "iqr", "mad"]) {
    const predicted = detectorRegistry[method](values, 3);
    const c = confusion(actual, predicted);
    results.push({ detector: method, ...metrics(c), detected: predicted.reduce((s, v) => s + v, 0) });
  }
  results.sort((a, b) => b.f1 - a.f1);
  return {
    baselineMethods: ["zscore", "iqr", "mad"],
    rankedResults: results,
    recommended: results[0]?.detector ?? null,
  };
}

export async function injectAnomalies(
  count = 20,
  magnitude = 5,
  kind: "spike" | "drop" | "level_shift" = "spike",
  sensor?: string
): Promise<Record> {
  let base = load();
  if (sensor) base = base.filter((r) => String(r.sensor) === sensor);
  if (!base.length) return { error: "no data to inject into" };
  const clean = base.filter((r) => r.is_anomaly !== true);
  if (!clean.length) return { error: "no clean baseline available" };
  const values = clean.map((r) => Number(r.value));
  const m = mean(values);
  const s = stddev(values) || 1;
  const injected = clean.slice(0, Math.max(count, clean.length));
  const labels: boolean[] = [];
  const rng = () => Math.abs(Math.sin(Date.now() + Math.random() * 1000)) % 1;
  injected.forEach((r, i) => {
    if (i < count) {
      const isUp = rng() > 0.5;
      let shift: number;
      if (kind === "spike") shift = m + (isUp ? 1 : -1) * (magnitude * s);
      else if (kind === "drop") shift = m - magnitude * s;
      else shift = m + magnitude * s * (isUp ? 1 : -1) * 0.5;
      r.value = Math.round(shift * 100) / 100;
      r.is_anomaly = true;
      r.anomaly_type = kind;
      r.severity = magnitude;
      labels.push(true);
    } else {
      labels.push(false);
    }
  });
  const trueCount = injected.filter((r) => r.is_anomaly === true).length;
  return {
    method: "configurable_injection",
    kind,
    magnitudeInStddevs: magnitude,
    injectedAnomalies: trueCount,
    totalSamples: injected.length,
    contaminationPct: round2((trueCount / injected.length) * 100),
    groundTruth: injected.map((r, i) => ({ id: r.id, timestamp: r.timestamp, is_anomaly: labels[i], anomaly_type: r.anomaly_type })),
  };
}

export interface ProcessResult {
  result: string;
  status: string;
  timestamp: string;
}

export async function processItem(input: string): Promise<ProcessResult> {
  return {
    result: `processed: ${input}`,
    status: "completed",
    timestamp: new Date().toISOString(),
  };
}


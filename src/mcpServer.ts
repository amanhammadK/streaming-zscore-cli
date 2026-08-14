import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import {
  ListToolsRequestSchema, CallToolRequestSchema,
  type ListToolsResult, type CallToolResult,
} from "@modelcontextprotocol/sdk/types.js";
import {
  query, getRecord, stats,
  evaluateDetector, falsePositiveAnalysis, baselineComparison,
  thresholdSweep, injectAnomalies, detectorSummary, processItem,
} from "./core.js";

export const server = new Server(
  { name: "anomaly-detection-dataset", version: "2.0.0" },
  { capabilities: { tools: {} } }
);

const text = (r: any): CallToolResult => ({ content: [{ type: "text", text: JSON.stringify(r, null, 2) }] });
const call = async (fn: () => Promise<any>): Promise<CallToolResult> => text(await fn());

server.setRequestHandler(ListToolsRequestSchema, async (): Promise<ListToolsResult> => ({
  tools: [
    {
      name: "query_dataset",
      description: "Filter anomaly time-series records by field equality and paginate",
      inputSchema: {
        type: "object",
        properties: {
          filters: { type: "object", description: "e.g. { sensor: \"temperature\" }" },
          limit: { type: "number", default: 25 },
          offset: { type: "number", default: 0 },
        },
      },
    },
    {
      name: "get_record",
      description: "Fetch a single record by id field",
      inputSchema: {
        type: "object",
        properties: { idValue: { type: "string" }, idField: { type: "string", default: "id" } },
        required: ["idValue"],
      },
    },
    {
      name: "get_stats",
      description: "Summary statistics for numeric and categorical fields",
      inputSchema: { type: "object", properties: { fields: { type: "array", items: { type: "string" } } } },
    },
    {
      name: "evaluate_detector",
      description: "Precision/recall/F1 evaluation harness for zscore, IQR, or rolling-MAD detectors against ground truth",
      inputSchema: {
        type: "object",
        properties: {
          method: { type: "string", enum: ["zscore", "iqr", "rolling_mad"], default: "zscore" },
          threshold: { type: "number", default: 2.5 },
          multiplier: { type: "number", default: 1.5 },
          window: { type: "number", default: 24 },
          k: { type: "number", default: 4 },
        },
      },
    },
    {
      name: "false_positive_analysis",
      description: "Analyze false positives of the zscore detector by sensor, machine, hour, and type",
      inputSchema: { type: "object", properties: { threshold: { type: "number", default: 2.5 } } },
    },
    {
      name: "baseline_comparison",
      description: "Compare zscore, IQR, and rolling-MAD detectors: precision/recall/F1 ranking",
      inputSchema: { type: "object", properties: {} },
    },
    {
      name: "threshold_sweep",
      description: "Sweep zscore thresholds to build a precision/recall/F1 curve and find the optimum",
      inputSchema: { type: "object", properties: {} },
    },
    {
      name: "inject_anomalies",
      description: "Configurable anomaly injection (count, type, severity) into a copy of the series",
      inputSchema: {
        type: "object",
        properties: {
          count: { type: "number", default: 20 },
          type: { type: "string", enum: ["spike", "drop", "contextual"], default: "spike" },
          severity: { type: "number", default: 5 },
        },
      },
    },
    {
      name: "detector_summary",
      description: "Dataset-level summary: anomaly rates per sensor, types, severity distribution",
      inputSchema: { type: "object", properties: {} },
    },
    {
      name: "process_item",
      description: "Generic dispatcher: params.action = evaluate|false_positives|baseline_comparison|threshold_sweep|inject|summary|query|stats",
      inputSchema: {
        type: "object",
        properties: { input: { type: "string" }, params: { type: "object" } },
      },
    },
  ],
}));

server.setRequestHandler(CallToolRequestSchema, async (request): Promise<CallToolResult> => {
  const { name, arguments: args } = request.params;
  switch (name) {
    case "query_dataset":
      return call(() => query((args?.filters as any) || {}, (args?.limit as number) || 25, (args?.offset as number) || 0));
    case "get_record":
      return call(() => getRecord(args?.idValue as string, (args?.idField as string) || "id"));
    case "get_stats":
      return call(() => stats(args?.fields as string[]));
    case "evaluate_detector":
      return call(() => evaluateDetector(args || {}));
    case "false_positive_analysis":
      return call(() => falsePositiveAnalysis(args || {}));
    case "baseline_comparison":
      return call(() => baselineComparison());
    case "threshold_sweep":
      return call(() => thresholdSweep());
    case "inject_anomalies":
      return call(() => injectAnomalies(args || {}));
    case "detector_summary":
      return call(() => detectorSummary());
    case "process_item":
      return call(() => processItem((args?.input as string) || "", (args?.params as any) || {}));
    default:
      throw new Error("Unknown tool");
  }
});
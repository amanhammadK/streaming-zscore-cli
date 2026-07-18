import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { query, getStats, generate } from "./dataset.js";
const server = new Server({ name: "anomaly-detection-dataset", version: "1.0.0" }, { capabilities: { tools: { } } });
server.setRequestHandler("tools/list", async () => ({
  tools: [
    { name: "query", description: "Query dataset: Dataset for anomaly detection training", inputSchema: { type: "object", properties: { filters: { type: "object" }, limit: { type: "number" } } } },
    { name: "stats", description: "Get dataset statistics", inputSchema: { type: "object", properties: {} } },
    { name: "generate", description: "Generate sample data", inputSchema: { type: "object", properties: { count: { type: "number" } } } }
  ]
}));
server.setRequestHandler("tools/call", async (req) => {
  const { name, arguments: args } = req.params;
  if (name === "query") return { content: [{ type: "text", text: JSON.stringify(await query(args.filters, args.limit)) }] };
  if (name === "stats") return { content: [{ type: "text", text: JSON.stringify(await getStats()) }] };
  if (name === "generate") return { content: [{ type: "text", text: JSON.stringify(await generate(args.count)) }] };
  throw new Error("Unknown tool: " + name);
});
export { server };

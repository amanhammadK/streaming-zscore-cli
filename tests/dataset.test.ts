import { describe, it, expect } from "vitest";
import { query, getStats, generate } from "../src/dataset.js";
describe("anomaly-detection-dataset", () => {
  it("should generate data", async () => {
    const data = await generate(10);
    expect(data.length).toBe(10);
  });
  it("should return stats", async () => {
    await generate(5);
    const stats = await getStats();
    expect(stats).toHaveProperty("totalRecords");
  });
});

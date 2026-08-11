import { z } from "zod";
import { readFileSync } from "fs";
import { fileURLToPath } from "url";
import { dirname, join } from "path";

const __dirname = dirname(fileURLToPath(import.meta.url));
const DATA_PATH = join(__dirname, "..", "data", "dataset.json");

export const AnomalyRecordSchema = z.object({
  id: z.string(),
  timestamp: z.string(),
  sensor: z.string(),
  value: z.number(),
  unit: z.string(),
  is_anomaly: z.boolean(),
  anomaly_type: z.enum(["spike", "drop", "drift", "noise"]).nullable().optional(),
  severity: z.number().min(0).max(1),
  machine_id: z.string(),
});

export const DatasetSchema = z.array(AnomalyRecordSchema);
export type AnomalyRecord = z.infer<typeof AnomalyRecordSchema>;

export function loadAndValidate(): { valid: AnomalyRecord[]; errors: z.ZodError[] } {
  const raw = JSON.parse(readFileSync(DATA_PATH, "utf-8"));
  const valid: AnomalyRecord[] = [];
  const errors: z.ZodError[] = [];
  for (const item of raw) {
    const result = AnomalyRecordSchema.safeParse(item);
    if (result.success) {
      valid.push(result.data);
    } else {
      errors.push(result.error);
    }
  }
  return { valid, errors };
}

export function validateRecord(record: unknown): record is AnomalyRecord {
  return AnomalyRecordSchema.safeParse(record).success;
}

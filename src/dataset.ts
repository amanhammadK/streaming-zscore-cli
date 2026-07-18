const records: any[] = [];

export async function query(filters: any = {}, limit = 10): Promise<any[]> {
  // Dataset for anomaly detection training - query dataset
  let results = records;
  if (filters.category) results = results.filter(r => r.category === filters.category);
  if (filters.min) results = results.filter(r => r.value >= filters.min);
  if (filters.max) results = results.filter(r => r.value <= filters.max);
  return results.slice(0, limit);
}

export async function getStats(): Promise<any> {
  return {
    totalRecords: records.length,
    categories: [...new Set(records.map(r => r.category))],
    dateRange: records.length > 0 ? { min: records[0].date, max: records[records.length - 1].date } : null
  };
}

export async function generate(count = 100): Promise<any[]> {
  const cats = ["A", "B", "C", "D"];
  for (let i = 0; i < count; i++) {
    records.push({
      id: i + 1,
      name: "Record " + (i + 1),
      category: cats[i % cats.length],
      value: Math.random() * 1000,
      date: new Date(Date.now() - i * 86400000).toISOString().split("T")[0]
    });
  }
  return records.slice(-count);
}

import json, random, os, math
from pathlib import Path

HERE = Path(__file__).parent
DATA_DIR = HERE.parent / "data"

        random.seed(43); out=[]
        for i in range(n):
            t = f"2024-04-01T{i:02d}:00:00Z"
            base = 50 + 10 * math.sin(i / 5.0)
            val = base + random.uniform(-2, 2)
            is_anom = False
            if i % 12 == 0:
                val = base + random.uniform(30, 45)
                is_anom = True
            out.append({"timestamp": t, "metric": "cpu_usage", "value": round(val, 2), "is_anomaly": is_anom})
        return out

import json, random, os, math
from pathlib import Path

HERE = Path(__file__).parent
DATA_DIR = HERE.parent / "data"

GENERATORS = {"anomaly-detection-dataset": gen_anomaly}

def main():
    name = "anomaly-detection-dataset"
    func = GENERATORS[name]
    data = func()
    DATA_DIR.mkdir(exist_ok=True)
    out = DATA_DIR / "dataset.json"
    out.write_text(json.dumps(data, indent=2) + "\n")
    print(f"Wrote {len(data)} records to {out}")

if __name__ == "__main__":
    main()

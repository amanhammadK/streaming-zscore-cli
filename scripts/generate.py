import json, random, os, math
from pathlib import Path
from datetime import datetime, timedelta

HERE = Path(__file__).parent
DATA_DIR = HERE.parent / "data"

def gen_anomaly(n=2000):
    random.seed(42)
    sensors = ["temperature", "pressure", "vibration", "voltage", "current"]
    out = []
    base_time = datetime(2024, 1, 1, 0, 0, 0)
    for i in range(n):
        t = base_time + timedelta(minutes=i * 5)
        is_anomaly = random.random() < 0.08
        sensor = random.choice(sensors)
        if sensor == "temperature":
            normal = 20 + 5 * math.sin(2 * math.pi * i / 288) + random.gauss(0, 0.5)
            if is_anomaly:
                value = normal + random.choice([-1, 1]) * random.uniform(15, 30)
            else:
                value = normal
            unit = "C"
        elif sensor == "pressure":
            normal = 101.3 + 2 * math.sin(2 * math.pi * i / 144) + random.gauss(0, 0.3)
            if is_anomaly:
                value = normal + random.choice([-1, 1]) * random.uniform(10, 25)
            else:
                value = normal
            unit = "kPa"
        elif sensor == "vibration":
            normal = 0.5 + 0.2 * math.sin(2 * math.pi * i / 72) + random.gauss(0, 0.05)
            if is_anomaly:
                value = normal + random.uniform(2, 8)
            else:
                value = normal
            unit = "mm/s"
        elif sensor == "voltage":
            normal = 220 + 5 * math.sin(2 * math.pi * i / 288) + random.gauss(0, 1)
            if is_anomaly:
                value = normal + random.choice([-1, 1]) * random.uniform(30, 60)
            else:
                value = normal
            unit = "V"
        else:
            normal = 10 + 2 * math.sin(2 * math.pi * i / 144) + random.gauss(0, 0.3)
            if is_anomaly:
                value = normal + random.choice([-1, 1]) * random.uniform(5, 15)
            else:
                value = normal
            unit = "A"
        out.append({
            "id": f"ts_{i:06d}",
            "timestamp": t.isoformat(),
            "sensor": sensor,
            "value": round(value, 4),
            "unit": unit,
            "is_anomaly": is_anomaly,
            "anomaly_type": random.choice(["spike", "drop", "drift", "noise"]) if is_anomaly else None,
            "severity": round(random.uniform(0.5, 1.0), 2) if is_anomaly else 0.0,
            "machine_id": f"machine_{random.randint(1, 10):02d}",
        })
    return out

def main():
    data = gen_anomaly()
    DATA_DIR.mkdir(exist_ok=True)
    out = DATA_DIR / "dataset.json"
    out.write_text(json.dumps(data, indent=2) + "\n")
    print(f"Generated {len(data)} anomaly detection records")
    print(f"Saved to {out}")

if __name__ == "__main__":
    main()

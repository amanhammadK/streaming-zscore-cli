import json, random, os, math
from pathlib import Path
from datetime import datetime, timedelta

HERE = Path(__file__).parent
DATA_DIR = HERE.parent / "data"

def gen_anomaly(n=2000):
    random.seed(42)
    sensors = {
        "temperature": {"unit": "C", "base": 20, "amp": 5, "period": 288, "noise": 0.5, "range": (15, 30)},
        "pressure": {"unit": "kPa", "base": 101.3, "amp": 2, "period": 144, "noise": 0.3, "range": (95, 110)},
        "vibration": {"unit": "mm/s", "base": 0.5, "amp": 0.2, "period": 72, "noise": 0.05, "range": (0.1, 1.5)},
        "voltage": {"unit": "V", "base": 220, "amp": 5, "period": 288, "noise": 1, "range": (200, 240)},
        "current": {"unit": "A", "base": 10, "amp": 2, "period": 144, "noise": 0.3, "range": (5, 20)},
    }
    anomaly_types = {
        "point_spike": {"prob": 0.03, "severity_range": (0.7, 1.0)},
        "point_drop": {"prob": 0.03, "severity_range": (0.7, 1.0)},
        "contextual": {"prob": 0.02, "severity_range": (0.5, 0.8)},
        "collective": {"prob": 0.01, "severity_range": (0.4, 0.7)},
        "drift": {"prob": 0.01, "severity_range": (0.3, 0.6)},
    }
    machines = [f"machine_{i:02d}" for i in range(1, 11)]
    machine_health = {m: random.uniform(0.7, 1.0) for m in machines}
    out = []
    base_time = datetime(2024, 1, 1, 0, 0, 0)
    active_anomaly = None
    anomaly_end = 0
    drift_start = None
    for i in range(n):
        t = base_time + timedelta(minutes=i * 5)
        machine = random.choice(machines)
        sensor_name = random.choice(list(sensors.keys()))
        sensor = sensors[sensor_name]
        day_phase = (i % sensor["period"]) / sensor["period"]
        seasonal = sensor["amp"] * math.sin(2 * math.pi * day_phase)
        health_factor = machine_health[machine]
        drift = 0
        if active_anomaly and i < anomaly_end:
            drift = active_anomaly["offset"]
        elif active_anomaly and i >= anomaly_end:
            active_anomaly = None
            drift_start = None
        normal = sensor["base"] + seasonal + random.gauss(0, sensor["noise"]) * (1 / health_factor)
        value = normal + drift
        is_anomaly = False
        anomaly_type = None
        severity = 0.0
        if random.random() < 0.08:
            chosen_type = random.choices(list(anomaly_types.keys()),
                weights=[a["prob"] for a in anomaly_types.values()], k=1)[0]
            type_info = anomaly_types[chosen_type]
            severity = round(random.uniform(*type_info["severity_range"]), 2)
            if chosen_type == "point_spike":
                value = normal + random.uniform(5, 20) * severity
                is_anomaly = True
                anomaly_type = "spike"
            elif chosen_type == "point_drop":
                value = normal - random.uniform(5, 20) * severity
                is_anomaly = True
                anomaly_type = "drop"
            elif chosen_type == "contextual":
                if 0.2 < day_phase < 0.3:
                    value = normal + random.uniform(3, 10) * severity
                else:
                    value = normal + random.choice([-1, 1]) * random.uniform(2, 8) * severity
                is_anomaly = True
                anomaly_type = "drift"
            elif chosen_type == "collective":
                offset = random.uniform(3, 12) * severity
                duration = random.randint(6, 30)
                active_anomaly = {"offset": offset}
                anomaly_end = i + duration
                value = normal + offset
                is_anomaly = True
                anomaly_type = "noise"
            elif chosen_type == "drift":
                value = normal + (i % 100) * 0.05 * severity
                is_anomaly = True
                anomaly_type = "drift"
        if value < sensor["range"][0] * 0.5 or value > sensor["range"][1] * 1.5:
            is_anomaly = True
            anomaly_type = "spike" if value > normal else "drop"
            severity = min(1.0, severity + 0.2)
        if random.random() < 0.01:
            value = None
        out.append({
            "id": f"ts_{i:06d}",
            "timestamp": t.isoformat(),
            "sensor": sensor_name,
            "value": round(value, 4) if value is not None else None,
            "unit": sensor["unit"],
            "is_anomaly": is_anomaly,
            "anomaly_type": anomaly_type,
            "severity": severity if is_anomaly else 0.0,
            "machine_id": machine,
            "machine_health": round(health_factor, 3),
            "expected_value": round(normal, 4),
            "deviation": round(abs(value - normal), 4) if value is not None else None,
            "hour_of_day": t.hour,
            "day_of_week": t.strftime("%A"),
            "is_peak_hours": 8 <= t.hour <= 18,
            "is_null": value is None,
        })
        if is_anomaly and random.random() < 0.02:
            machine_health[machine] = max(0.3, machine_health[machine] - 0.05)
        if random.random() < 0.005:
            machine_health[machine] = min(1.0, machine_health[machine] + 0.1)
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

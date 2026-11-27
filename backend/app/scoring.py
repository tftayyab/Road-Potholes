"""Transparent demo scoring helpers. These are operational heuristics, not engineering standards."""
from math import sqrt


def condition_band(score: float, observations: int = 0) -> str:
    if observations < 2:
        return "Insufficient data"
    if score >= 80: return "Good"
    if score >= 60: return "Fair"
    if score >= 35: return "Poor"
    return "Critical"


def observation_confidence(gps_accuracy_m: float, signal_quality: float, calibration_ok: bool, independent_devices: int) -> float:
    gps_factor = max(0.0, min(1.0, 1.0 - max(0.0, gps_accuracy_m - 3.0) / 40.0))
    signal_factor = max(0.0, min(1.0, signal_quality))
    calibration_factor = 1.0 if calibration_ok else 0.55
    repeat_factor = min(1.0, 0.45 + max(0, independent_devices - 1) * 0.12)
    return round(max(0.0, min(0.98, gps_factor * signal_factor * calibration_factor * repeat_factor)), 3)


def classify_vibration(ax: float, ay: float, az: float, speed_kmh: float) -> tuple[float, str]:
    """Flag a generic impact/anomaly; do not claim a specific defect from one accelerometer sample."""
    magnitude = sqrt(ax * ax + ay * ay + az * az)
    baseline = 1.0
    excess = max(0.0, magnitude - baseline)
    strength = round(excess, 3)
    if speed_kmh < 5:
        label = "Low-speed / stationary movement"
    elif strength >= 2.0:
        label = "Strong vibration anomaly — inspect"
    elif strength >= 0.9:
        label = "Moderate vibration anomaly"
    else:
        label = "Normal-range vibration"
    return strength, label


def update_condition(old_score: float, event_strength: float, confidence: float, observation_count: int) -> float:
    # A normal-range reading does not lower condition. Only stronger anomaly signals add a
    # small capped penalty; field verification and repeated samples remain necessary.
    excess = max(0.0, event_strength - 0.5)
    penalty = min(4.0, excess * 0.9 * max(0.0, min(1.0, confidence)))
    return round(max(0.0, min(100.0, old_score - penalty)), 1)

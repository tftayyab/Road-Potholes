"""Window-based accelerometer features and optional trained classifier.

A trained classifier is only used when vibration_model.joblib exists. Otherwise,
features are returned with a conservative, explicitly heuristic interpretation.
"""
from pathlib import Path
import math
import statistics

MODEL_PATH = Path(__file__).resolve().parent.parent / "vibration_model.joblib"
FEATURE_NAMES = ["ax_rms", "ay_rms", "az_rms", "magnitude_rms", "magnitude_std", "magnitude_peak",
                "magnitude_p95", "magnitude_mean", "z_peak_abs", "z_std", "crest_factor", "kurtosis"]


def _rms(xs):
    return math.sqrt(sum(x*x for x in xs) / max(1, len(xs)))


def extract_features(samples):
    if not isinstance(samples, (list, tuple)) or len(samples) < 20:
        raise ValueError("Provide at least 20 accelerometer samples in one window.")

    # Validate every point before calculating statistics. Invalid sensor packets
    # should return a clear 422 response, not crash the API with a KeyError.
    axes = [[], [], []]
    for index, sample in enumerate(samples):
        if not isinstance(sample, dict):
            raise ValueError(f"Sample {index + 1} must be an object with ax, ay and az values.")
        for axis_index, key in enumerate(("ax", "ay", "az")):
            if key not in sample:
                raise ValueError(f"Sample {index + 1} is missing '{key}'.")
            try:
                value = float(sample[key])
            except (TypeError, ValueError):
                raise ValueError(f"Sample {index + 1} has a non-numeric '{key}' value.")
            if not math.isfinite(value):
                raise ValueError(f"Sample {index + 1} has a non-finite '{key}' value.")
            axes[axis_index].append(value)

    mags = [math.sqrt(sum(v*v for v in a)) for a in zip(*axes)]
    mean = statistics.mean(mags)
    std = statistics.pstdev(mags) or 1e-9
    sorted_mags = sorted(mags)
    p95 = sorted_mags[min(len(sorted_mags)-1, int(.95*(len(sorted_mags)-1)))]
    centered = [x-mean for x in mags]
    kurt = sum(x**4 for x in centered)/len(centered)/(std**4)
    return {"ax_rms":_rms(axes[0]), "ay_rms":_rms(axes[1]), "az_rms":_rms(axes[2]),
            "magnitude_rms":_rms(mags), "magnitude_std":std, "magnitude_peak":max(mags),
            "magnitude_p95":p95, "magnitude_mean":mean, "z_peak_abs":max(abs(x) for x in axes[2]),
            "z_std":statistics.pstdev(axes[2]), "crest_factor":max(mags)/(_rms(mags) or 1e-9), "kurtosis":kurt}


def predict_window(samples):
    features = extract_features(samples)
    try:
        import joblib
        if MODEL_PATH.exists():
            model = joblib.load(MODEL_PATH)
            vector = [[features[k] for k in FEATURE_NAMES]]
            probabilities = model.predict_proba(vector)[0]
            classes = model.classes_
            idx = int(max(range(len(probabilities)), key=lambda i: probabilities[i]))
            return {"classification":str(classes[idx]), "confidence":round(float(probabilities[idx]),4),
                    "mode":"trained-model", "features":features,
                    "probabilities":{str(classes[i]):round(float(probabilities[i]),4) for i in range(len(classes))}}
    except Exception as e:
        return {"classification":"Model error", "confidence":0, "mode":"model-unavailable", "features":features, "error":str(e)}
    # Non-trained fallback: anomaly flag only. It cannot distinguish potholes from bumps.
    score = features["magnitude_peak"]
    label = "Impact-like event (unclassified)" if score >= 2.3 or features["kurtosis"] >= 5 else "No strong impact signature"
    return {"classification":label, "confidence":None, "mode":"heuristic-not-trained", "features":features,
            "warning":"No trained classifier file found. This heuristic does not identify potholes specifically."}

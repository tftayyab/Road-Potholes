"""Train a windowed RandomForest on genuinely labelled accelerometer recordings.

CSV columns: ax, ay, az, label. A recording_id column is strongly recommended.
Every recording_id must contain one label. Each recording becomes one feature window,
so samples from the same recording are not split across train and test sets.
"""
import argparse
import csv
from collections import Counter, defaultdict
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import classification_report, confusion_matrix
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline

from app.vibration_ml import FEATURE_NAMES, MODEL_PATH, extract_features


def load_recording_windows(csv_path: Path, minimum_samples: int):
    with csv_path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        required = {"ax", "ay", "az", "label"}
        fields = set(reader.fieldnames or [])
        if not required.issubset(fields):
            raise ValueError("CSV must contain ax, ay, az and label columns.")
        rows = list(reader)

    if not rows:
        raise ValueError("CSV contains no sensor rows.")

    recordings = defaultdict(list)
    window_size = max(20, minimum_samples)
    for index, row in enumerate(rows):
        recording_id = (row.get("recording_id") or "").strip() or f"rowgroup-{index // window_size}"
        recordings[recording_id].append(row)

    features, labels = [], []
    skipped = []
    for recording_id, recording_rows in recordings.items():
        recording_labels = {(row.get("label") or "").strip() for row in recording_rows}
        recording_labels.discard("")
        if len(recording_labels) != 1:
            skipped.append(f"{recording_id}: missing or inconsistent labels")
            continue

        samples = []
        for row in recording_rows:
            try:
                point = {axis: float(row[axis]) for axis in ("ax", "ay", "az")}
            except (KeyError, TypeError, ValueError):
                continue
            if not all(np.isfinite(value) for value in point.values()):
                continue
            samples.append(point)

        if len(samples) < minimum_samples:
            skipped.append(f"{recording_id}: only {len(samples)} valid samples")
            continue

        extracted = extract_features(samples)
        features.append([extracted[name] for name in FEATURE_NAMES])
        labels.append(next(iter(recording_labels)))

    if skipped:
        print("Skipped recordings:")
        for item in skipped[:20]:
            print(" -", item)
    return np.asarray(features, dtype=float), np.asarray(labels, dtype=str)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path, help="Path to the labelled accelerometer CSV")
    parser.add_argument("--window", type=int, default=100, help="Minimum samples per recording/window (default: 100)")
    parser.add_argument("--test-size", type=float, default=0.25, help="Fraction of recordings held out for testing")
    parser.add_argument("--random-state", type=int, default=42)
    parser.add_argument("--output", type=Path, default=MODEL_PATH, help="Output joblib path")
    args = parser.parse_args()

    if args.window < 20:
        raise SystemExit("--window must be at least 20 samples.")
    if not 0.1 <= args.test_size <= 0.4:
        raise SystemExit("--test-size must be between 0.10 and 0.40.")

    try:
        X, y = load_recording_windows(args.csv, args.window)
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from error

    counts = Counter(y.tolist())
    if len(counts) < 2:
        raise SystemExit("Need at least two different labels in the usable recordings.")
    if min(counts.values()) < 2:
        raise SystemExit("Each label needs at least two independent recordings for a stratified train/test split.")
    if len(y) < 10:
        raise SystemExit(f"Only {len(y)} valid recordings found. Collect at least 10; more is strongly recommended.")

    test_recordings = max(1, int(np.ceil(len(y) * args.test_size)))
    train_recordings = len(y) - test_recordings
    if test_recordings < len(counts) or train_recordings < len(counts):
        raise SystemExit("Not enough recordings for every label to appear in both train and test sets. Collect more labelled recordings.")

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=args.test_size, random_state=args.random_state, stratify=y
    )
    model = Pipeline([
        ("imputer", SimpleImputer()),
        ("rf", RandomForestClassifier(
            n_estimators=350, class_weight="balanced", random_state=args.random_state, n_jobs=-1
        )),
    ])
    model.fit(X_train, y_train)

    print("RECORDINGS PER LABEL:")
    for label, count in sorted(counts.items()):
        print(f"  {label}: {count}")
    print(f"Train recordings: {len(y_train)} | Test recordings: {len(y_test)}")
    print("HELD-OUT TEST REPORT (not Karachi field validation):")
    print(classification_report(y_test, model.predict(X_test), zero_division=0))
    print("Confusion matrix:")
    print(confusion_matrix(y_test, model.predict(X_test), labels=model.classes_))

    args.output.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, args.output)
    print("Saved trained model:", args.output.resolve())
    print("Important: this result only measures the supplied dataset. Validate on separate real drives, devices and riders before field use.")


if __name__ == "__main__":
    main()

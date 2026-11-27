#!/usr/bin/env python3
"""Fine-tune and validate an Ultralytics YOLO road-damage model on a labelled dataset."""
from __future__ import annotations
import argparse
import json
import shutil
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Train an optional road-damage detector from a YOLO-format dataset YAML.")
    parser.add_argument("--data", required=True, help="Path to the dataset YAML (must define train, val, and class names).")
    parser.add_argument("--base-model", default="yolo11n.pt", help="Ultralytics starter weights, e.g. yolo11n.pt")
    parser.add_argument("--epochs", type=int, default=100)
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--batch", type=int, default=-1, help="-1 lets Ultralytics choose a batch size for available memory.")
    parser.add_argument("--device", default="", help="Optional device such as 0, cpu, or mps. Empty means automatic selection.")
    parser.add_argument("--project", default="runs/road_damage")
    parser.add_argument("--name", default="karachi-road-damage")
    parser.add_argument("--output", default="models/road_damage.pt")
    args = parser.parse_args()

    dataset = Path(args.data).expanduser().resolve()
    if not dataset.is_file():
        raise SystemExit(f"Dataset YAML not found: {dataset}")
    if args.epochs < 1 or args.imgsz < 128 or args.batch == 0:
        raise SystemExit("Use epochs >= 1, image size >= 128, and a non-zero batch size.")

    try:
        from ultralytics import YOLO
    except ImportError as exc:
        raise SystemExit("Install the vision extras first: python -m pip install -r backend/requirements-vision.txt") from exc

    model = YOLO(args.base_model)
    train_kwargs = {"data": str(dataset), "epochs": args.epochs, "imgsz": args.imgsz,
                    "batch": args.batch, "project": args.project, "name": args.name,
                    "patience": 25, "save": True, "plots": True}
    if args.device:
        train_kwargs["device"] = args.device
    model.train(**train_kwargs)
    trainer = getattr(model, "trainer", None)
    if trainer is None or not getattr(trainer, "save_dir", None):
        raise SystemExit("Ultralytics did not expose the training output directory; inspect the training log before retrying.")
    best_weights = Path(trainer.save_dir) / "weights" / "best.pt"
    if not best_weights.is_file():
        raise SystemExit(f"Training completed but best weights were not found at {best_weights}")

    # Evaluate the saved best weights on the configured validation split.
    best_model = YOLO(str(best_weights))
    metrics = best_model.val(data=str(dataset), imgsz=args.imgsz, plots=True)
    output = Path(args.output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(best_weights, output)

    results = getattr(metrics, "results_dict", {}) or {}
    metric_values = {}
    for key, value in results.items():
        try:
            metric_values[str(key)] = float(value)
        except (TypeError, ValueError):
            continue
    metrics_path = output.with_suffix(".metrics.json")
    metrics_path.write_text(json.dumps({"weights": str(output), "dataset_yaml": str(dataset),
        "base_model": args.base_model, "epochs": args.epochs, "imgsz": args.imgsz,
        "metrics": metric_values}, indent=2), encoding="utf-8")
    print(f"Best weights copied to: {output}")
    print(f"Validation metrics saved to: {metrics_path}")
    print("Do not use the detector operationally until it is evaluated on independent, representative Karachi road images.")


if __name__ == "__main__":
    main()

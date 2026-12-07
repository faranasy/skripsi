"""Evaluasi baseline dan latih ulang empat model untuk bundel inferensi."""

import argparse
import hashlib
import logging
from pathlib import Path

import yaml
from threadpoolctl import threadpool_limits
from xgboost.core import XGBoostError

from src.imu_pipeline.dataset import DatasetConfig, validate_dataset
from src.imu_pipeline.evaluation_figures import confusion_figure
from src.imu_pipeline.feature_dataset import csv_bytes, json_bytes, write_feature_archive
from src.imu_pipeline.features import FeatureSettings
from src.imu_pipeline.final_evaluation import PREDICTION_FIELDS, evaluate_baseline
from src.imu_pipeline.model_bundle import fit_release_models
from src.imu_pipeline.models import TrainingSettings
from src.imu_pipeline.training_data import load_feature_tables

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Akar repository.")
    parser.add_argument("--config", type=Path, default=Path("configs/dataset.yaml"))
    parser.add_argument("--feature-config", type=Path, default=Path("configs/features.yaml"))
    parser.add_argument("--model-config", type=Path, default=Path("configs/models.yaml"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    try:
        dataset = DatasetConfig.load(args.root, args.config)
        feature_settings = FeatureSettings.load(args.root / args.feature_config, dataset)
        settings = TrainingSettings.load(args.root / args.model_config)
        recordings = validate_dataset(dataset).validated_recordings()
        tables, schema, hashes = load_feature_tables(args.root / "data/processed/features.zip",
                                                     recordings, dataset, feature_settings, ("record", "window"))
        baseline = args.root / "reports/experiments/baseline.zip"
        evaluation, scores, errors = evaluate_baseline(baseline, tables, settings, hashes)
        evaluation["dataset_manifest_sha256"] = hashlib.sha256(dataset.manifest.read_bytes()).hexdigest()
        logging.info("Model terpilih berdasarkan hasil per rekaman: %s.", evaluation["selected_model"])
        with threadpool_limits(limits=1):
            entries, manifest = fit_release_models(tables["record"], schema, evaluation, settings)
        entries.update({
            "evaluation.json": json_bytes(evaluation),
            "metrics_per_fold.csv": csv_bytes(tuple(scores[0]), scores),
            "prediction_errors.csv": csv_bytes(PREDICTION_FIELDS, errors),
            "confusion_matrices.png": confusion_figure(evaluation["models"], evaluation["selected_model"]),
        })
        output = args.root / "models/final_bundle.zip"
        write_feature_archive(output, entries)
    except (OSError, ValueError, XGBoostError, yaml.YAMLError) as exc:
        logging.error("%s", exc)
        return 1
    logging.info("%d model telah dilatih ulang dan diverifikasi. Bundel tersedia di %s.",
                 len(manifest["models"]), output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Latih baseline dengan python -m scripts.train_models dari akar repository."""

import argparse
import logging
import platform
from importlib.metadata import version
from pathlib import Path

import numpy as np
import scipy
import sklearn
import xgboost
import yaml
from threadpoolctl import threadpool_limits

from src.imu_pipeline.dataset import DatasetConfig, validate_dataset
from src.imu_pipeline.feature_dataset import write_feature_archive
from src.imu_pipeline.features import FeatureSettings
from src.imu_pipeline.models import TrainingSettings
from src.imu_pipeline.training import train_baseline
from src.imu_pipeline.training_data import load_feature_tables

LOGGER = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description="Latih empat model baseline tanpa augmentation.")
    parser.add_argument("--root", type=Path, default=ROOT, help="Akar repository dataset.")
    parser.add_argument("--config", type=Path, default=Path("configs/dataset.yaml"),
                        help="Konfigurasi dataset.")
    parser.add_argument("--feature-config", type=Path, default=Path("configs/features.yaml"),
                        help="Konfigurasi ekstraksi fitur.")
    parser.add_argument("--model-config", type=Path, default=Path("configs/models.yaml"),
                        help="Konfigurasi pelatihan model.")
    parser.add_argument("--mode", choices=("both", "record", "window"), default="both",
                        help="Pilih unit evaluasi per rekaman, per window, atau keduanya.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    modes = ("record", "window") if args.mode == "both" else (args.mode,)
    required_modes = ("record", "window") if "window" in modes else ("record",)

    try:
        dataset = DatasetConfig.load(args.root, args.config)
        feature_settings = FeatureSettings.load(args.root / args.feature_config, dataset)
        settings = TrainingSettings.load(args.root / args.model_config)
        validation = validate_dataset(dataset)
        for check in validation.checks:
            if check.errors:
                LOGGER.error("%s: %s", check.candidate.record_id, ", ".join(check.errors))
        recordings = validation.validated_recordings()
        bundle = args.root / "data/processed/features.zip"
        tables, schema, hashes = load_feature_tables(bundle, recordings, dataset, feature_settings, required_modes)
        provenance = {
            "versions": {
                "python": platform.python_version(),
                "numpy": np.__version__,
                "scipy": scipy.__version__,
                "scikit_learn": sklearn.__version__,
                "threadpoolctl": version("threadpoolctl"),
                "joblib": version("joblib"),
                "pyyaml": yaml.__version__,
                "xgboost": xgboost.__version__,
            },
            "feature_schema": schema,
            "feature_artifact_hashes": hashes,
        }
        with threadpool_limits(limits=1):
            artifacts, comparison = train_baseline(
                tables["record"], {mode: tables[mode] for mode in modes}, settings, provenance,
            )
        filename = "baseline.zip" if args.mode == "both" else f"baseline_{args.mode}.zip"
        output = args.root / "reports/experiments" / filename
        write_feature_archive(output, artifacts)
    except (OSError, ValueError, TypeError, yaml.YAMLError, xgboost.core.XGBoostError) as exc:
        LOGGER.error("%s", exc)
        return 1

    for row in comparison:
        LOGGER.info("%s | %s | F1 OOF BERISIKO %.3f | false negative %d",
                    row["mode"], row["model"], row["oof_f1"], row["oof_fn"])
    LOGGER.info("Laporan dan prediksi baseline %s", output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

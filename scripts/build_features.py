"""Jalankan dengan python -m scripts.build_features dari akar repository."""

import argparse
import logging
from pathlib import Path

import yaml

from src.imu_pipeline.dataset import DatasetConfig, DatasetError, validate_dataset
from src.imu_pipeline.feature_dataset import build_feature_artifacts, write_feature_archive
from src.imu_pipeline.features import FeatureSettings

LOGGER = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description="Bangun dataset fitur IMU per rekaman dan per window.")
    parser.add_argument("--root", type=Path, default=ROOT, help="Akar repository dataset.")
    parser.add_argument("--config", type=Path, default=Path("configs/dataset.yaml"),
                        help="Konfigurasi dataset, relatif terhadap akar repository.")
    parser.add_argument("--feature-config", type=Path, default=Path("configs/features.yaml"),
                        help="Konfigurasi fitur, relatif terhadap akar repository.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    try:
        config = DatasetConfig.load(args.root, args.config)
        settings = FeatureSettings.load(args.root / args.feature_config, config)
        validation = validate_dataset(config)
        for check in validation.checks:
            if check.errors:
                LOGGER.error("%s: %s", check.candidate.record_id, ", ".join(check.errors))
        recordings = validation.validated_recordings()
        artifacts, summary = build_feature_artifacts(recordings, config, settings)
        output = args.root / "data/processed/features.zip"
        write_feature_archive(output, artifacts)
    except (DatasetError, OSError, yaml.YAMLError) as exc:
        LOGGER.error("%s", exc)
        return 1

    LOGGER.info("%d rekaman, %d window terpilih dari %d, %d fitur per baris.",
                summary["per_rekaman"]["jumlah_baris"], summary["per_window"]["jumlah_baris"],
                summary["jumlah_window_diperiksa"], summary["jumlah_fitur"])
    LOGGER.info("Dataset dan laporan fitur %s", output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Prediksi NORMAL atau BERISIKO dari satu rekaman CSV terkalibrasi."""

import argparse
import csv
import json
import logging
from pathlib import Path

from threadpoolctl import threadpool_limits
from xgboost.core import XGBoostError

from src.imu_pipeline.model_bundle import predict_recording
from src.imu_pipeline.models import MODEL_NAMES

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path, help="Path satu rekaman CSV.")
    parser.add_argument("--bundle", type=Path, default=ROOT / "models/final_bundle.zip")
    parser.add_argument("--model", choices=MODEL_NAMES, help="Estimator dari bundel. Default memakai model terpilih.")
    args = parser.parse_args()
    try:
        with threadpool_limits(limits=1):
            result = predict_recording(args.bundle, args.csv.read_bytes(), args.model)
    except (OSError, ValueError, csv.Error, XGBoostError) as exc:
        logging.error("%s", exc)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

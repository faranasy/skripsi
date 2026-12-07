"""Jalankan dengan python -m scripts.validate_dataset dari akar repository."""

import argparse
import json
import logging
from pathlib import Path
from tempfile import NamedTemporaryFile

import yaml

from src.imu_pipeline.dataset import DatasetConfig, DatasetError, validate_dataset

LOGGER = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]


def write_report(output: Path, report: dict[str, object]) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent,
                                prefix=".validation-", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(report, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        temporary.replace(output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Validasi whitelist dataset IMU terkurasi.")
    parser.add_argument("--root", type=Path, default=ROOT, help="Akar repository dataset.")
    parser.add_argument("--config", type=Path, default=Path("configs/dataset.yaml"),
                        help="Konfigurasi dataset, relatif terhadap akar repository.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    try:
        config = DatasetConfig.load(args.root, args.config)
        validation = validate_dataset(config)
        report = validation.report()
    except (DatasetError, OSError, yaml.YAMLError) as exc:
        LOGGER.error("%s", exc)
        report = {"status": "GAGAL", "masalah": [str(exc)]}
    output = args.root / "reports/dataset_audit/validation.json"
    try:
        write_report(output, report)
    except OSError as exc:
        LOGGER.error("Gagal menulis laporan: %s", exc)
        return 1
    LOGGER.info("Laporan validasi %s", output)
    if "jumlah_kandidat" in report:
        LOGGER.info("%d/%d rekaman lolos (%d sampel). %d rekaman dikecualikan berdasarkan log.",
                    report["jumlah_lolos"], report["jumlah_kandidat"], report["sampel_lolos"],
                    sum(report["eksklusi_tercatat"].values()))
    return 0 if report["status"] == "LOLOS" else 1


if __name__ == "__main__":
    raise SystemExit(main())

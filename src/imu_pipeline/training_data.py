"""Muat tabel fitur dan cocokkan metadata dengan dataset yang tervalidasi."""

import csv
import hashlib
import io
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import numpy as np
from numpy.typing import NDArray

from .dataset import LABELS, SENSOR_COLUMNS, DatasetConfig, DatasetError, Recording, csv_rows
from .feature_dataset import METADATA_COLUMNS
from .features import FeatureSettings, feature_units
from .windowing import recording_windows


@dataclass(frozen=True)
class FeatureTable:
    values: NDArray[np.float64]
    metadata: list[dict[str, str]]

    @property
    def labels(self) -> NDArray[np.int64]:
        return np.array([int(row["label"]) for row in self.metadata], dtype=np.int64)

    def indices_for(self, record_ids: frozenset[str]) -> NDArray[np.int64]:
        return np.flatnonzero([row["record_id"] in record_ids for row in self.metadata])


def load_feature_tables(
    archive_path: Path, recordings: list[Recording], dataset: DatasetConfig,
    settings: FeatureSettings, modes: tuple[str, ...],
) -> tuple[dict[str, FeatureTable], dict, dict[str, str]]:
    try:
        with ZipFile(archive_path) as archive:
            summary = json.loads(archive.read("summary.json"))
            files = ["feature_schema.json"]
            for mode in modes:
                files.extend((f"features_per_{mode}.csv", f"metadata_per_{mode}.csv"))
            contents = {name: archive.read(name) for name in files}
        hashes = {name: hashlib.sha256(content).hexdigest() for name, content in contents.items()}
        if any(value != summary["sha256_artefak"][name] for name, value in hashes.items()):
            raise DatasetError("Checksum tabel fitur berbeda. Jalankan ulang scripts.build_features.")
        schema = json.loads(contents["feature_schema.json"])
        if not isinstance(schema, dict):
            raise DatasetError("Skema fitur harus berupa pemetaan.")
        required_schema = {
            "versi_skema": 1,
            "input_channels": list(SENSOR_COLUMNS),
            "label_mapping": LABELS,
            "feature_columns": [{"name": name, "unit": unit} for name, unit in feature_units().items()],
            "sampling": {"samples_per_record": dataset.samples_per_record,
                         "interval_ms": dataset.interval_ms},
            "settings": json.loads(json.dumps(asdict(settings))),
            "split_group_column": "record_id",
        }
        if any(schema.get(key) != value for key, value in required_schema.items()):
            raise DatasetError("Skema fitur berbeda dari konfigurasi aktif. Bangun ulang fitur.")
        tables = {
            mode: read_table_pair(
                contents[f"features_per_{mode}.csv"], contents[f"metadata_per_{mode}.csv"],
                recordings, dataset, settings, mode,
            )
            for mode in modes
        }
    except DatasetError:
        raise
    except (KeyError, ValueError, TypeError, csv.Error, BadZipFile) as exc:
        raise DatasetError("Arsip fitur tidak valid. Jalankan ulang scripts.build_features.") from exc
    return tables, schema, hashes


def read_table_pair(
    features: bytes, metadata: bytes, recordings: list[Recording],
    dataset: DatasetConfig, settings: FeatureSettings, mode: str,
) -> FeatureTable:
    feature_columns = tuple(feature_units())
    data_rows = list(csv_rows(io.StringIO(features.decode("utf-8"), newline=""), feature_columns))
    meta_rows = list(csv_rows(io.StringIO(metadata.decode("utf-8"), newline=""), METADATA_COLUMNS))
    header = next(csv.reader(io.StringIO(features.decode("utf-8"), newline="")))
    if tuple(header) != feature_columns or len(data_rows) != len(meta_rows):
        raise DatasetError("Urutan fitur atau jumlah baris fitur dan metadata tidak cocok.")
    values = np.array([[row[name] for name in feature_columns] for row in data_rows],
                      dtype=float).reshape(-1, len(feature_columns))
    if not np.isfinite(values).all():
        raise DatasetError("Tabel fitur mengandung NaN atau nilai tak hingga.")

    expected = {}
    for recording in recordings:
        candidate = recording.candidate
        labels = (candidate.record_id, candidate.path, candidate.sha256, candidate.rider_id,
                  candidate.session_id, str(recording.label), candidate.scenario, candidate.event_time_estimate)
        if mode == "record":
            expected[candidate.record_id] = labels
        else:
            for window in recording_windows(recording, dataset.interval_ms, settings):
                if window.exclusion_reason is None:
                    row_id = f"{candidate.record_id}:{window.start_index}-{window.stop_index}"
                    expected[row_id] = labels
    observed = {row["row_id"]: tuple(row[name] for name in METADATA_COLUMNS[1:]) for row in meta_rows}
    if len(observed) != len(meta_rows) or observed != expected:
        raise DatasetError("Metadata fitur tidak cocok dengan dataset dan window tervalidasi saat ini.")
    return FeatureTable(values, meta_rows)

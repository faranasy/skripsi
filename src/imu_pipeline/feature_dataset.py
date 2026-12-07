"""Susun matriks fitur, metadata, dan laporan dari dataset tervalidasi."""

import csv
import hashlib
import io
import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np

from .dataset import LABELS, SENSOR_COLUMNS, DatasetConfig, Recording
from .features import FeatureSettings, extract_features, feature_units
from .windowing import recording_windows

METADATA_COLUMNS = (
    "row_id", "record_id", "path", "sha256", "rider_id", "session_id",
    "label", "scenario", "event_time_estimate",
)
WINDOW_COLUMNS = (
    "start_sample", "stop_sample_exclusive", "start_ms", "stop_ms_exclusive", "event_overlap_ms",
)


def csv_bytes(columns: Sequence[str], rows: Iterable[Mapping[str, object]]) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8")


def json_bytes(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def describe_features(rows: list[dict[str, float]], names: tuple[str, ...]) -> dict:
    """Audit deskriptif tanpa mengubah daftar fitur pelatihan."""
    threshold = 0.98
    if not rows:
        return {"fitur_konstan": [], "ambang_korelasi_absolut": threshold, "pasangan_berkorelasi": []}
    matrix = np.array([[row[name] for name in names] for row in rows])
    constant = np.ptp(matrix, axis=0) == 0
    varying_names = [name for name, fixed in zip(names, constant) if not fixed]
    varying = matrix[:, ~constant]
    pairs = []
    if len(varying_names) >= 2:
        correlations = np.corrcoef(varying, rowvar=False)
        left, right = np.where(np.triu(np.abs(correlations) >= threshold, k=1))
        pairs = [{"fitur_1": varying_names[i], "fitur_2": varying_names[j],
                  "pearson": float(correlations[i, j])} for i, j in zip(left, right)]
    return {
        "fitur_konstan": [name for name, fixed in zip(names, constant) if fixed],
        "ambang_korelasi_absolut": threshold,
        "pasangan_berkorelasi": pairs,
    }


def describe_dataset(rows: list[dict], features: list[dict[str, float]], names: tuple[str, ...]) -> dict:
    return {
        "jumlah_baris": len(rows),
        "jumlah_rekaman_unik": len({row["record_id"] for row in rows}),
        "distribusi_label": dict(Counter(row["label"] for row in rows)),
        "distribusi_skenario": dict(Counter(row["scenario"] for row in rows)),
        **describe_features(features, names),
    }


def build_feature_artifacts(
    recordings: list[Recording], config: DatasetConfig, settings: FeatureSettings,
) -> tuple[dict[str, bytes], dict]:
    interval = config.interval_ms
    record_features = []
    record_metadata = []
    window_features = []
    window_metadata = []
    window_audit = []
    for recording in recordings:
        candidate = recording.candidate
        metadata = {
            "row_id": candidate.record_id, "record_id": candidate.record_id,
            "path": candidate.path, "sha256": candidate.sha256,
            "rider_id": candidate.rider_id, "session_id": candidate.session_id,
            "label": recording.label, "scenario": candidate.scenario,
            "event_time_estimate": candidate.event_time_estimate,
        }
        record_features.append(extract_features(recording.sensor, interval, settings))
        record_metadata.append(metadata)
        for window in recording_windows(recording, interval, settings):
            start, stop = window.start_index, window.stop_index
            row = {
                **metadata, "row_id": f"{candidate.record_id}:{start}-{stop}",
                "start_sample": start, "stop_sample_exclusive": stop,
                "start_ms": start * interval, "stop_ms_exclusive": stop * interval,
                "event_overlap_ms": window.overlap_ms,
            }
            audit_row = dict(row)
            audit_row["record_label"] = audit_row.pop("label")
            audit_row["window_label"] = recording.label if window.exclusion_reason is None else None
            audit_row["exclusion_reason"] = window.exclusion_reason
            window_audit.append(audit_row)
            if window.exclusion_reason is None:
                window_features.append(extract_features(recording.sensor[start:stop], interval, settings))
                window_metadata.append(row)

    units = feature_units()
    names = tuple(units)
    window_fields = (*METADATA_COLUMNS, *WINDOW_COLUMNS)
    schema = {
        "versi_skema": 1,
        "numpy_version": np.__version__,
        "input_channels": SENSOR_COLUMNS,
        "feature_columns": [{"name": name, "unit": unit} for name, unit in units.items()],
        "aliases": {"peak_to_peak": "range"},
        "label_mapping": LABELS,
        "sampling": {"samples_per_record": config.samples_per_record, "interval_ms": interval},
        "settings": asdict(settings),
        "row_alignment": "Baris data ke-i pada matriks fitur sesuai dengan baris data ke-i pada metadata.",
        "split_group_column": "record_id",
    }
    artifacts = {
        "features_per_record.csv": csv_bytes(names, record_features),
        "metadata_per_record.csv": csv_bytes(METADATA_COLUMNS, record_metadata),
        "features_per_window.csv": csv_bytes(names, window_features),
        "metadata_per_window.csv": csv_bytes(window_fields, window_metadata),
        "window_audit.csv": csv_bytes(
            (*(field for field in window_fields if field != "label"),
             "record_label", "window_label", "exclusion_reason"), window_audit,
        ),
        "feature_schema.json": json_bytes(schema),
    }
    represented = {row["record_id"] for row in window_metadata}
    summary = {
        "jumlah_fitur": len(names),
        "per_rekaman": describe_dataset(record_metadata, record_features, names),
        "per_window": describe_dataset(window_metadata, window_features, names),
        "jumlah_window_diperiksa": len(window_audit),
        "eksklusi_window": dict(Counter(row["exclusion_reason"] for row in window_audit
                                       if row["exclusion_reason"] is not None)),
        "rekaman_tanpa_window": [
            {"record_id": row["record_id"], "path": row["path"], "scenario": row["scenario"],
             "event_time_estimate": row["event_time_estimate"]}
            for row in record_metadata if row["record_id"] not in represented
        ],
        "sha256_artefak": {name: hashlib.sha256(content).hexdigest()
                          for name, content in artifacts.items()},
    }
    artifacts["summary.json"] = json_bytes(summary)
    return artifacts, summary


def write_feature_archive(output: Path, artifacts: dict[str, bytes]) -> None:
    """Terbitkan seluruh tabel sekaligus setelah build berhasil."""
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=output.parent, prefix=".features-", delete=False) as stream:
            temporary = Path(stream.name)
            with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
                for name, content in artifacts.items():
                    archive.writestr(name, content)
        temporary.replace(output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)

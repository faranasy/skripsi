"""Pembacaan kandidat terkurasi dan validasi rekaman tanpa perubahan data mentah."""

import csv
import hashlib
import io
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import numpy as np
import yaml
from numpy.typing import NDArray

LABELS = {"NORMAL": 0, "BERISIKO": 1}
RISK_SCENARIOS = frozenset({"PENGEREMAN", "AKSELERASI", "SUDDEN_LANE_CHANGE", "ZIGZAG"})
SENSOR_COLUMNS = (
    "accel_x_mps2", "accel_y_mps2", "accel_z_mps2",
    "gyro_x_cal_rads", "gyro_y_cal_rads", "gyro_z_cal_rads",
)
DIAGNOSTIC_COLUMNS = (
    "gyro_x_raw_rads", "gyro_y_raw_rads", "gyro_z_raw_rads", "temp_C", "temp_valid",
)
NUMERIC_COLUMNS = ("sample_index", "elapsed_ms", *SENSOR_COLUMNS, *DIAGNOSTIC_COLUMNS)
MANIFEST_FIELDS = (
    "record_id", "path", "sha256", "label", "raw_scenario", "scenario",
    "rider_id", "session_id", "event_time_estimate",
)
APPROVED_STATUS = "PASS_KANDIDAT"


class DatasetError(ValueError):
    """Kesalahan skema, integritas, atau persetujuan dataset."""


@dataclass(frozen=True)
class DatasetConfig:
    root: Path
    manifest: Path
    audit: Path
    exclusion_log: Path
    quarantine: Path
    samples_per_record: int
    interval_ms: int

    @classmethod
    def load(cls, root: Path, config_path: Path) -> "DatasetConfig":
        root = root.resolve()
        path = root / config_path
        with path.open(encoding="utf-8") as stream:
            settings = yaml.safe_load(stream)
        if not isinstance(settings, dict):
            raise DatasetError(f"Konfigurasi dataset harus berupa pemetaan: {path}")
        files = {}
        for key in ("manifest", "audit", "exclusion_log", "quarantine"):
            value = settings.get(key)
            if not isinstance(value, str) or not value:
                raise DatasetError(f"Konfigurasi {key} harus berisi path relatif.")
            files[key] = checked_path(root, value)
        dimensions = {}
        for key in ("samples_per_record", "interval_ms"):
            value = settings.get(key)
            if type(value) is not int or value <= 0:
                raise DatasetError(f"Konfigurasi {key} harus berupa bilangan bulat positif.")
            dimensions[key] = value
        return cls(root=root, **files, **dimensions)


@dataclass(frozen=True)
class Candidate:
    record_id: str
    path: str
    sha256: str
    label: str
    raw_scenario: str
    scenario: str
    rider_id: str
    session_id: str
    event_time_estimate: str


@dataclass(frozen=True)
class Recording:
    candidate: Candidate
    label: int
    sensor: NDArray[np.float64]


@dataclass
class Check:
    candidate: Candidate
    actual_sha256: str | None = None
    sample_count: int | None = None
    errors: list[str] = field(default_factory=list)
    recording: Recording | None = None


@dataclass
class Validation:
    checks: list[Check]
    exclusions: dict[str, int]

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(not check.errors for check in self.checks)

    def validated_recordings(self) -> list[Recording]:
        """Akses kandidat untuk tahap berikutnya jika seluruh whitelist lolos."""
        if not self.passed:
            raise DatasetError("Validasi gagal. Periksa laporan sebelum memproses fitur.")
        return [check.recording for check in self.checks if check.recording is not None]

    def report(self) -> dict[str, object]:
        valid = [check for check in self.checks if not check.errors]
        return {
            "status": "LOLOS" if self.passed else "GAGAL",
            "jumlah_kandidat": len(self.checks),
            "jumlah_lolos": len(valid),
            "jumlah_ditolak": len(self.checks) - len(valid),
            "sampel_lolos": sum(check.sample_count or 0 for check in valid),
            "distribusi_label_lolos": dict(Counter(check.candidate.label for check in valid)),
            "distribusi_skenario_lolos": dict(Counter(check.candidate.scenario for check in valid)),
            "eksklusi_tercatat": self.exclusions,
            "rekaman": [
                {
                    "record_id": check.candidate.record_id,
                    "path": check.candidate.path,
                    "label": check.candidate.label,
                    "scenario_csv": check.candidate.raw_scenario,
                    "scenario_normalisasi": check.candidate.scenario,
                    "jumlah_sampel": check.sample_count,
                    "sha256": check.actual_sha256,
                    "status": "DITOLAK" if check.errors else "LOLOS",
                    "masalah": check.errors,
                }
                for check in self.checks
            ],
        }


def checked_path(root: Path, name: str) -> Path:
    relative = PurePosixPath(name)
    if relative.is_absolute() or not relative.parts or ".." in relative.parts or "\\" in name:
        raise DatasetError(f"Path relatif tidak valid: {name!r}")
    result = (root / relative).resolve()
    if not result.is_relative_to(root):
        raise DatasetError(f"Path berada di luar dataset: {name!r}")
    return result


def csv_rows(stream: Iterable[str], required: tuple[str, ...]) -> Iterator[dict[str, str]]:
    """Validasi header dan jumlah kolom per baris, lalu kembalikan isian berdasarkan nama."""
    reader = csv.reader(stream, strict=True)
    header = next(reader, [])
    if len(header) != len(set(header)) or "" in header:
        raise DatasetError("Nama kolom kosong atau duplikat.")
    missing = set(required).difference(header)
    if missing:
        raise DatasetError(f"Kolom wajib hilang: {', '.join(sorted(missing))}")
    for row in reader:
        if len(row) != len(header):
            raise DatasetError(f"Jumlah kolom tidak sesuai pada baris {reader.line_num}.")
        yield {key: value.strip() for key, value in zip(header, row)}


def read_table(path: Path, required: tuple[str, ...]) -> list[dict[str, str]]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            return list(csv_rows(stream, required))
    except (OSError, UnicodeError, csv.Error, DatasetError) as exc:
        raise DatasetError(f"Gagal membaca {path.name}: {exc}") from exc


def read_sample_rows(raw: bytes, required: tuple[str, ...], sample_count: int) -> list[dict[str, str]]:
    stream = io.StringIO(raw.decode("utf-8-sig"), newline="")
    rows = list(csv_rows(stream, required))
    if len(rows) != sample_count:
        raise DatasetError(f"Jumlah sampel {len(rows)}, seharusnya {sample_count}.")
    if any(not row[name] for row in rows for name in required):
        raise DatasetError("Ada nilai kosong pada kolom wajib.")
    return rows


def numeric_samples(rows: list[dict[str, str]], columns: tuple[str, ...]) -> NDArray[np.float64]:
    try:
        numbers = np.array([[row[name] for name in columns] for row in rows], dtype=float)
    except ValueError as exc:
        raise DatasetError("Ada nilai nonnumerik pada kolom numerik.") from exc
    if not np.isfinite(numbers).all():
        raise DatasetError("Ada NaN atau nilai tak hingga.")
    return numbers


def calibrated_signal(numbers: NDArray[np.float64], interval_ms: int) -> NDArray[np.float64]:
    """Ekstrak enam kanal setelah pemeriksaan indeks dan timestamp."""
    indices = np.arange(len(numbers))
    if not np.array_equal(numbers[:, 0], indices + 1):
        raise DatasetError("sample_index harus berurutan mulai dari 1.")
    if not np.array_equal(numbers[:, 1], indices * interval_ms):
        raise DatasetError(f"elapsed_ms harus berurutan mulai dari 0 dengan interval {interval_ms} ms.")
    sensor = np.array(numbers[:, 2:2 + len(SENSOR_COLUMNS)], order="C", dtype="<f8", copy=True)
    sensor[sensor == 0] = 0.0
    sensor.setflags(write=False)
    return sensor


def parse_recording(raw: bytes, config: DatasetConfig) -> tuple[list[dict[str, str]], NDArray[np.float64]]:
    rows = read_sample_rows(raw, (*NUMERIC_COLUMNS, "label", "scenario"), config.samples_per_record)
    numbers = numeric_samples(rows, NUMERIC_COLUMNS)
    sensor = calibrated_signal(numbers, config.interval_ms)
    if not np.isin(numbers[:, -1], (0, 1)).all():
        raise DatasetError("temp_valid harus bernilai 0 atau 1.")
    return rows, sensor


def parse_inference_recording(raw: bytes, sample_count: int, interval_ms: int) -> NDArray[np.float64]:
    columns = ("sample_index", "elapsed_ms", *SENSOR_COLUMNS)
    rows = read_sample_rows(raw, columns, sample_count)
    return calibrated_signal(numeric_samples(rows, columns), interval_ms)


def validate_annotations(candidate: Candidate, rows: list[dict[str, str]]) -> int:
    labels = {row["label"] for row in rows}
    if labels.difference(LABELS) or candidate.label not in LABELS:
        raise DatasetError("Label tidak dikenal.")
    if labels != {candidate.label}:
        raise DatasetError("Label dalam CSV tidak konsisten dengan whitelist.")
    allowed = {"TIDAK_ADA"} if candidate.label == "NORMAL" else RISK_SCENARIOS
    if candidate.scenario not in allowed:
        raise DatasetError("Skenario whitelist tidak sesuai dengan label.")
    if {row["scenario"] for row in rows} != {candidate.raw_scenario}:
        raise DatasetError("Skenario dalam CSV tidak konsisten dengan whitelist.")
    if candidate.raw_scenario != candidate.scenario and (
        candidate.raw_scenario, candidate.scenario
    ) != ("SUDDEN_TURN", "SUDDEN_LANE_CHANGE"):
        raise DatasetError("Pemetaan skenario tidak dikenal.")
    return LABELS[candidate.label]


def validate_dataset(config: DatasetConfig) -> Validation:
    approved = [Candidate(**{key: row[key] for key in MANIFEST_FIELDS})
                for row in read_table(config.manifest, MANIFEST_FIELDS)]
    if not approved:
        raise DatasetError("Whitelist tidak memuat kandidat.")

    audit_fields = ("virtual_path", "audit_status", "expected_class", "expected_scenario",
                    "csv_label", "csv_scenario")
    audit_by_path = defaultdict(list)
    for row in read_table(config.audit, audit_fields):
        audit_by_path[row["virtual_path"]].append(row)
    excluded = read_table(config.exclusion_log, ("filename", "audit_status"))
    excluded_names = {row["filename"] for row in excluded}
    blocked_names = excluded_names | {
        PurePosixPath(path).name for path, entries in audit_by_path.items()
        if any(entry["audit_status"] in {"HOLD", "REVIEW"} for entry in entries)
    }

    checks = [Check(candidate) for candidate in approved]
    ids = Counter(candidate.record_id for candidate in approved)
    names = Counter(PurePosixPath(candidate.path).name for candidate in approved)
    signal_groups = defaultdict(list)

    for check in checks:
        candidate = check.candidate
        try:
            if not candidate.record_id or ids[candidate.record_id] != 1:
                raise DatasetError("record_id kosong atau duplikat.")
            if not re.fullmatch(r"[0-9a-f]{64}", candidate.sha256):
                raise DatasetError("SHA-256 whitelist tidak valid.")
            path = checked_path(config.root, candidate.path)
            name = PurePosixPath(candidate.path).name
            if path.is_relative_to(config.quarantine) or {name, path.name} & blocked_names:
                raise DatasetError("Rekaman tercatat dalam karantina, REVIEW, atau HOLD.")
            if names[name] != 1 or path.suffix.lower() != ".csv":
                raise DatasetError("Nama file duplikat atau ekstensi bukan CSV.")
            audit = audit_by_path[candidate.path]
            if len(audit) != 1 or audit[0]["audit_status"] != APPROVED_STATUS:
                raise DatasetError("Audit harus memiliki tepat satu entri PASS_KANDIDAT untuk path ini.")
            expected = (candidate.label, candidate.scenario, candidate.label, candidate.raw_scenario)
            if tuple(audit[0][key] for key in audit_fields[2:]) != expected:
                raise DatasetError("Label atau skenario whitelist tidak konsisten dengan audit.")
            raw = path.read_bytes()
            check.actual_sha256 = hashlib.sha256(raw).hexdigest()
            if check.actual_sha256 != candidate.sha256:
                check.errors.append("SHA-256 berbeda dari snapshot yang disetujui.")
            rows, sensor = parse_recording(raw, config)
            check.sample_count = len(rows)
            signal_groups[hashlib.sha256(sensor.tobytes()).hexdigest()].append(check)
            label = validate_annotations(candidate, rows)
            check.recording = Recording(candidate, label, sensor)
        except (DatasetError, OSError, UnicodeError, csv.Error, RuntimeError) as exc:
            check.errors.append(str(exc))

    for duplicates in signal_groups.values():
        if len(duplicates) > 1:
            paths = ", ".join(check.candidate.path for check in duplicates)
            for check in duplicates:
                check.errors.append(f"Sinyal enam kanal duplikat: {paths}")

    return Validation(checks, dict(Counter(row["audit_status"] for row in excluded)))

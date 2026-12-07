"""Uji skema, metadata, integritas, serta aturan whitelist."""

import csv
import hashlib
import io
import tempfile
import unittest
from pathlib import Path

from src.imu_pipeline.dataset import (
    MANIFEST_FIELDS,
    NUMERIC_COLUMNS,
    SENSOR_COLUMNS,
    DatasetConfig,
    DatasetError,
    validate_dataset,
)

AUDIT_FIELDS = (
    "virtual_path", "audit_status", "expected_class", "expected_scenario",
    "csv_label", "csv_scenario",
)


def write_rows(path, columns, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def recording_bytes(label="NORMAL", scenario="TIDAK_ADA", *, delta=0, change=None, omit=None):
    columns = [name for name in (*NUMERIC_COLUMNS, "label", "scenario") if name != omit]
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=columns)
    writer.writeheader()
    for i in range(3):
        row = dict.fromkeys(NUMERIC_COLUMNS, 0)
        row.update(sample_index=i + 1, elapsed_ms=i * 20, label=label, scenario=scenario,
                   temp_C=30, temp_valid=1, accel_x_mps2=i + delta, gyro_z_cal_rads=0.1)
        if change and i == 1:
            row.update(change)
        writer.writerow({name: row[name] for name in columns})
    return stream.getvalue().encode("utf-8")


class DatasetTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.config = DatasetConfig(root, root / "manifest.csv", root / "audit.csv",
                                    root / "excluded.csv", root / "carantina", 3, 20)
        self.manifest = []
        self.audit = []
        self.excluded = []

    def add_record(self, name, raw, *, label="NORMAL", raw_scenario="TIDAK_ADA",
                   scenario="TIDAK_ADA", status="PASS_KANDIDAT"):
        path = self.config.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        self.manifest.append({
            "record_id": f"REC_{len(self.manifest) + 1}", "path": name,
            "sha256": hashlib.sha256(raw).hexdigest(), "label": label,
            "raw_scenario": raw_scenario, "scenario": scenario, "rider_id": "",
            "session_id": "", "event_time_estimate": "",
        })
        self.audit.append(dict(zip(AUDIT_FIELDS, (name, status, label, scenario, label, raw_scenario))))

    def validate(self):
        write_rows(self.config.manifest, MANIFEST_FIELDS, self.manifest)
        write_rows(self.config.audit, AUDIT_FIELDS, self.audit)
        write_rows(self.config.exclusion_log, ("filename", "audit_status"), self.excluded)
        return validate_dataset(self.config)

    def test_csv_label_mapping_and_sensor_order(self):
        self.add_record("a.csv", recording_bytes())
        self.add_record("b.csv", recording_bytes("BERISIKO", "ZIGZAG", delta=10),
                        label="BERISIKO", raw_scenario="ZIGZAG", scenario="ZIGZAG")
        result = self.validate()
        self.assertTrue(result.passed)
        normal, risk = result.validated_recordings()
        self.assertEqual((normal.label, risk.label), (0, 1))
        self.assertEqual(normal.sensor.shape, (3, len(SENSOR_COLUMNS)))
        self.assertEqual(normal.sensor[1].tolist(), [1, 0, 0, 0, 0, 0.1])
        self.assertFalse(normal.sensor.flags.writeable)

    def test_accepts_only_explicit_legacy_mapping(self):
        raw = recording_bytes("BERISIKO", "SUDDEN_TURN")
        self.add_record("change.csv", raw, label="BERISIKO", raw_scenario="SUDDEN_TURN",
                        scenario="SUDDEN_LANE_CHANGE")
        self.assertEqual(self.validate().validated_recordings()[0].candidate.scenario, "SUDDEN_LANE_CHANGE")
        self.manifest[0]["raw_scenario"] = "SUDDEN_LANE_CHANGE"
        self.audit[0]["csv_scenario"] = "SUDDEN_LANE_CHANGE"
        self.assertIn("Skenario dalam CSV tidak konsisten", self.validate().checks[0].errors[0])

    def test_rejects_bad_schema_and_values(self):
        cases = [
            (recording_bytes(omit="accel_x_mps2"), "Kolom wajib hilang"),
            (recording_bytes(change={"temp_C": ""}), "nilai kosong"),
            (recording_bytes(change={"gyro_z_cal_rads": "inf"}), "tak hingga"),
            (recording_bytes(change={"elapsed_ms": "21"}), "elapsed_ms"),
            (recording_bytes(change={"sample_index": "1"}), "sample_index"),
            (recording_bytes(change={"label": "AMAN"}), "Label tidak dikenal"),
            (recording_bytes(change={"scenario": "ZIGZAG"}), "Skenario dalam CSV"),
            (b"\n".join(recording_bytes().splitlines()[:-1]), "Jumlah sampel"),
        ]
        for raw, expected in cases:
            with self.subTest(expected=expected):
                self.manifest.clear()
                self.audit.clear()
                self.add_record("record.csv", raw)
                result = self.validate()
                self.assertIn(expected, result.checks[0].errors[0])
                with self.assertRaises(DatasetError):
                    result.validated_recordings()

    def test_rejects_review_hold_quarantine_and_unapproved(self):
        self.add_record("review.csv", recording_bytes(), status="REVIEW")
        self.add_record("hold.csv", recording_bytes(), status="HOLD")
        self.add_record("carantina/moved.csv", recording_bytes())
        self.add_record("moved-out.csv", recording_bytes())
        self.excluded.append({"filename": "moved-out.csv", "audit_status": "HOLD"})
        self.add_record("no-audit.csv", recording_bytes())
        self.audit.pop()
        result = self.validate()
        self.assertEqual(result.report()["jumlah_ditolak"], 5)

    def test_ignores_files_outside_whitelist(self):
        self.add_record("allowed.csv", recording_bytes())
        (self.config.root / "other.csv").write_bytes(recording_bytes())
        self.audit.append(dict(zip(AUDIT_FIELDS, ("other.csv", "PASS_KANDIDAT", "NORMAL",
                                                  "TIDAK_ADA", "NORMAL", "TIDAK_ADA"))))
        self.assertEqual(len(self.validate().validated_recordings()), 1)

    def test_rejects_duplicate_signals_across_labels_and_changed_checksum(self):
        self.add_record("a.csv", recording_bytes())
        self.add_record("b.csv", recording_bytes("BERISIKO", "ZIGZAG"),
                        label="BERISIKO", raw_scenario="ZIGZAG", scenario="ZIGZAG")
        self.manifest[0]["sha256"] = "0" * 64
        first, second = self.validate().checks
        self.assertIn("SHA-256 berbeda", first.errors[0])
        self.assertIn("duplikat", first.errors[1])
        self.assertIn("duplikat", second.errors[0])

    def test_rejects_file_escaping_dataset_root(self):
        self.add_record("allowed.csv", recording_bytes())
        self.manifest[0]["path"] = "../outside.csv"
        self.assertIn("Path relatif tidak valid", self.validate().checks[0].errors[0])

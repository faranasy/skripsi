"""Uji analitis fitur, aturan overlap, dan kontrak artefak Fase 3."""

import csv
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

import numpy as np

from src.imu_pipeline.dataset import Candidate, DatasetConfig, DatasetError, Recording
from src.imu_pipeline.feature_dataset import build_feature_artifacts, write_feature_archive
from src.imu_pipeline.features import (
    FeatureSettings,
    extract_features,
    feature_units,
    moving_average,
    yaw_band_energy,
    yaw_reversals,
)
from src.imu_pipeline.windowing import parse_event_interval, recording_windows

SETTINGS = FeatureSettings(125, 62, 50, 500, 0.15, (0.2, 1.5))
INTERVAL_MS = 20


def make_recording(record_id: str, label: int, estimate: str) -> Recording:
    name = "NORMAL" if label == 0 else "BERISIKO"
    scenario = "TIDAK_ADA" if label == 0 else "PENGEREMAN"
    candidate = Candidate(record_id, f"{record_id}.csv", "a" * 64, name, scenario, scenario,
                          "pengendara", "sesi", estimate)
    sensor = np.zeros((500, 6))
    sensor[:, 2] = 9.81
    return Recording(candidate, label, sensor)


def read_rows(content: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(content.decode("utf-8"), newline="")))


class FeatureTests(unittest.TestCase):
    def test_moments_magnitude_and_yaw_for_constant_signal(self):
        sensor = np.tile([3.0, 4.0, 0.0, 0.0, 0.0, 0.1], (125, 1))
        original = sensor.copy()
        features = extract_features(sensor, INTERVAL_MS, SETTINGS)
        self.assertEqual(list(features), list(feature_units()))
        self.assertEqual(len(features), 123)
        self.assertEqual(features["accel_mag_mean"], 5.0)
        self.assertEqual(features["accel_mag_range"], 0.0)
        self.assertAlmostEqual(features["accel_mag_energy"], 62.5)
        self.assertEqual(features["gyro_z_cal_rads_std"], 0.0)
        self.assertAlmostEqual(features["gyro_z_net_yaw"], 0.25)
        self.assertAlmostEqual(features["gyro_z_band_energy"], 0.0)
        self.assertTrue(all(np.isfinite(list(features.values()))))
        np.testing.assert_array_equal(sensor, original)

    def test_statistics_use_segment_and_physical_units(self):
        sensor = np.zeros((125, 6))
        sensor[:, 0] = np.arange(-62, 63)
        features = extract_features(sensor, INTERVAL_MS, SETTINGS)
        self.assertEqual(features["accel_x_mps2_mean"], 0.0)
        self.assertEqual(features["accel_x_mps2_median"], 0.0)
        self.assertEqual(features["accel_x_mps2_range"], 124.0)
        self.assertEqual(features["accel_x_mps2_iqr"], 62.0)
        self.assertAlmostEqual(features["accel_x_mps2_variance"], np.var(sensor[:, 0]))
        self.assertAlmostEqual(features["accel_x_mps2_rms"], np.sqrt(np.mean(sensor[:, 0] ** 2)))
        self.assertLess(features["accel_x_ma_range"], features["accel_x_mps2_range"])
        np.testing.assert_allclose(moving_average(np.array([1.0, 2.0, 3.0, 6.0]), 3),
                                   [1.5, 2., 11 / 3, 4.5])

    def test_yaw_spectral_band_and_hysteresis(self):
        step = INTERVAL_MS / 1000
        t = np.arange(500) * step
        in_band = yaw_band_energy(np.sin(2 * np.pi * t * 1.0), step, SETTINGS.yaw_band_hz)
        outside = yaw_band_energy(np.sin(2 * np.pi * t * 8.0), step, SETTINGS.yaw_band_hz)
        self.assertAlmostEqual(in_band, 5.0, places=5)
        self.assertLess(outside, 1e-6)
        self.assertEqual(yaw_reversals(np.array([0.2, 0.0, 0.3, -0.3, 0.1, 0.4]), 0.15), 2)

    def test_rejects_nonfinite_and_wrong_channel_count(self):
        with self.assertRaises(DatasetError):
            extract_features(np.zeros((125, 7)), INTERVAL_MS, SETTINGS)
        sensor = np.full((125, 6), np.inf)
        with self.assertRaises(DatasetError):
            extract_features(sensor, INTERVAL_MS, SETTINGS)


class WindowTests(unittest.TestCase):
    def test_uses_inclusive_threshold_and_exclusive_end(self):
        record = make_recording("risk", 1, "1.25-2.50s (ESTIMASI_SINYAL; puncak 2.00s)")
        windows = recording_windows(record, INTERVAL_MS, SETTINGS)
        first = windows[0]
        self.assertEqual((first.start_index, first.stop_index, first.overlap_ms), (0, 125, 1250))
        self.assertIsNone(first.exclusion_reason)
        self.assertEqual(len(windows), 7)
        self.assertEqual(windows[-1].stop_index, 497)
        later = [window for window in windows if window.start_index * INTERVAL_MS >= 2500]
        self.assertTrue(all(window.exclusion_reason for window in later))
        rejected = recording_windows(make_recording("short", 1, "1.25-2.499s"), INTERVAL_MS, SETTINGS)
        self.assertTrue(all(window.exclusion_reason for window in rejected))

    def test_missing_or_invalid_event_cannot_create_positive_windows(self):
        for value in ("", "NONE", "7.0s", "7.5-7.5s", "9.0-10.001s"):
            with self.subTest(value=value):
                self.assertIsNone(parse_event_interval(value, 10000))
                windows = recording_windows(make_recording("risk", 1, value), INTERVAL_MS, SETTINGS)
                self.assertTrue(all(w.exclusion_reason == "ESTIMASI_WAKTU_TIDAK_VALID" for w in windows))
        normal_windows = recording_windows(make_recording("normal", 0, "NONE"), INTERVAL_MS, SETTINGS)
        self.assertTrue(all(w.exclusion_reason is None and w.overlap_ms is None for w in normal_windows))

    def test_exports_feature_only_matrices_and_groups_excluded_windows(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = DatasetConfig(root, root / "manifest.csv", root / "audit.csv",
                                   root / "excluded.csv", root / "carantina", 500, INTERVAL_MS)
            recordings = [make_recording("normal", 0, "NONE"), make_recording("risk", 1, "")]
            artifacts, summary = build_feature_artifacts(recordings, config, SETTINGS)
            output = root / "features.zip"
            write_feature_archive(output, artifacts)
            with ZipFile(output) as archive:
                schema = json.loads(archive.read("feature_schema.json"))
                for mode, count in (("record", 2), ("window", 7)):
                    features = read_rows(archive.read(f"features_per_{mode}.csv"))
                    metadata = read_rows(archive.read(f"metadata_per_{mode}.csv"))
                    self.assertEqual(len(features), count)
                    self.assertEqual(len(metadata), count)
                    self.assertEqual(list(features[0]), [col["name"] for col in schema["feature_columns"]])
                    self.assertFalse(set(metadata[0]) & set(features[0]))
                self.assertEqual({row["record_id"] for row in metadata}, {"normal"})
                audit = read_rows(archive.read("window_audit.csv"))
                excluded = [row for row in audit if row["record_id"] == "risk"]
                self.assertEqual(len(excluded), 7)
                self.assertTrue(all(row["window_label"] == "" and row["record_label"] == "1"
                                    for row in excluded))
                self.assertEqual(summary["rekaman_tanpa_window"][0]["record_id"], "risk")
                for name, checksum in summary["sha256_artefak"].items():
                    self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(), checksum)

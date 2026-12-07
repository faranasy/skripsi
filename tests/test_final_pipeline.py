"""Uji format input inferensi, integritas bundel, dan prediksi setelah pemuatan."""

import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from threadpoolctl import threadpool_limits

from src.imu_pipeline.dataset import LABELS, SENSOR_COLUMNS, DatasetError, parse_inference_recording
from src.imu_pipeline.feature_dataset import json_bytes, write_feature_archive
from src.imu_pipeline.features import FeatureSettings, extract_features, feature_units
from src.imu_pipeline.model_bundle import fit_release_models, predict_recording
from src.imu_pipeline.models import TrainingSettings
from src.imu_pipeline.training_data import FeatureTable


def sample_csv(*, extra_metadata=False, first_index=1, invalid_value=False):
    columns = ["sample_index", "elapsed_ms", *SENSOR_COLUMNS]
    if extra_metadata:
        columns.extend(("label", "scenario"))
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(columns)
    for sample in range(125):
        acceleration = "nan" if invalid_value and sample == 5 else 2
        row = [sample + first_index, sample * 20, acceleration, 4, 9, 0, 0, 0.3]
        if extra_metadata:
            row.extend(["BUKAN_LABEL_PELATIHAN", "METADATA_DIABAIKAN"])
        writer.writerow(row)
    return stream.getvalue().encode()


class BundleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name)
        feature_settings = FeatureSettings(125, 62, 50, 500, 0.15, (0.2, 1.5))
        sensor = parse_inference_recording(sample_csv(), 125, 20)
        np.testing.assert_array_equal(
            sensor, parse_inference_recording(sample_csv(extra_metadata=True), 125, 20),
        )
        record_feature = np.array(list(extract_features(sensor, 20, feature_settings).values()))
        values = np.array([record_feature + index % 2 + index / 100 for index in range(24)])
        metadata = [{"record_id": f"REC_{index}", "label": str(index % 2), "rider_id": "RIDER_01"}
                    for index in range(24)]
        schema = {
            "feature_columns": [{"name": name, "unit": unit} for name, unit in feature_units().items()],
            "input_channels": SENSOR_COLUMNS,
            "label_mapping": LABELS,
            "sampling": {"samples_per_record": 125, "interval_ms": 20},
            "settings": vars(feature_settings),
        }
        settings = TrainingSettings(42, 5, 3, 0.5, {
            "decision_tree": [{"max_depth": 2}], "knn": [{"n_neighbors": 3}],
            "random_forest": [{"n_estimators": 5}], "xgboost": [{"n_estimators": 5}],
        })
        evaluation = {
            "selected_model": "random_forest", "augmentation": "none",
            "split_strategy": "StratifiedGroupKFold(record_id)", "baseline_sha256": "",
            "dataset_manifest_sha256": "", "feature_artifact_hashes": {},
        }
        with threadpool_limits(limits=1):
            cls.entries, _ = fit_release_models(FeatureTable(values, metadata), schema, evaluation, settings)
        cls.bundle = cls.root / "valid.zip"
        write_feature_archive(cls.bundle, cls.entries)

    def test_all_four_estimators_reload_with_valid_probabilities(self):
        for name in ("decision_tree", "knn", "random_forest", "xgboost"):
            with self.subTest(name=name), threadpool_limits(limits=1):
                result = predict_recording(self.bundle, sample_csv(), name)
                self.assertEqual(result["model"], name)
                self.assertAlmostEqual(sum(result["probabilities"].values()), 1.0)
                self.assertEqual(result["confidence"], result["probabilities"][result["label"]])

    def test_default_ignores_label_and_scenario(self):
        with threadpool_limits(limits=1):
            plain = predict_recording(self.bundle, sample_csv())
            with_metadata = predict_recording(self.bundle, sample_csv(extra_metadata=True))
        self.assertEqual(plain["model"], "random_forest")
        self.assertEqual(plain, with_metadata)

    def test_wrong_feature_order_and_changed_estimator_are_rejected(self):
        altered = json.loads(self.entries["manifest.json"])
        altered["feature_schema"]["feature_columns"].reverse()
        bad_order = self.root / "bad_order.zip"
        write_feature_archive(bad_order, {**self.entries, "manifest.json": json_bytes(altered)})
        with self.assertRaisesRegex(DatasetError, "Urutan fitur"):
            predict_recording(bad_order, sample_csv())
        bad_estimator = self.root / "bad_estimator.zip"
        write_feature_archive(bad_estimator, {**self.entries, "estimators/random_forest.skops": b"changed"})
        with self.assertRaisesRegex(DatasetError, "Checksum estimator"):
            predict_recording(bad_estimator, sample_csv())

    def test_invalid_sample_value_and_index_are_rejected(self):
        with self.assertRaisesRegex(DatasetError, "NaN"):
            predict_recording(self.bundle, sample_csv(invalid_value=True))
        with self.assertRaisesRegex(DatasetError, "sample_index"):
            predict_recording(self.bundle, sample_csv(first_index=0))

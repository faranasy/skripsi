"""Uji pemisahan fold, pelatihan empat model, dan perhitungan metrik."""

import unittest
from collections import Counter
from unittest.mock import patch

import numpy as np
from threadpoolctl import threadpool_limits

from src.imu_pipeline.metrics import binary_metrics
from src.imu_pipeline.models import MODEL_NAMES, TrainingSettings, fit_model, risk_probability
from src.imu_pipeline.splitting import make_folds
from src.imu_pipeline.training import fit_outer_fold
from src.imu_pipeline.training_data import FeatureTable


def make_table(count=30, *, riders=1, windows=1):
    meta, features = [], []
    for index in range(count):
        label = index % 2
        for window in range(windows):
            meta.append({
                "row_id": f"REC_{index}:{window}", "record_id": f"REC_{index}",
                "label": str(label), "scenario": "PENGEREMAN" if label else "TIDAK_ADA",
                "rider_id": f"rider{(index // 2) % riders}",
            })
            features.append([index, label + 0.01 * window])
    return FeatureTable(np.array(features, dtype=float), meta)


class SplitTests(unittest.TestCase):
    def test_nested_group_splits_are_disjoint_reproducible_and_exhaustive(self):
        reference = make_table()
        windows = make_table(windows=3)
        strategy, folds = make_folds(reference, 5, 3, 42)
        self.assertEqual(strategy, "StratifiedGroupKFold(record_id)")
        self.assertEqual(folds, make_folds(reference, 5, 3, 42)[1])
        self.assertEqual(len(folds), 5)
        for fold in folds:
            self.assertFalse(fold.training_ids & fold.testing_ids)
            self.assertEqual(len(windows.indices_for(fold.testing_ids)), len(fold.testing_ids) * 3)
            for fit, validation in fold.validation:
                self.assertFalse(fit & validation)
                self.assertFalse((fit | validation) & fold.testing_ids)
                self.assertEqual(fit | validation, fold.training_ids)
        observed = Counter(record for fold in folds for record in fold.testing_ids)
        self.assertEqual(observed, Counter(row["record_id"] for row in reference.metadata))

    def test_loso_keeps_rider_ids_separate(self):
        table = make_table(riders=3)
        rider_by_record = {row["record_id"]: row["rider_id"] for row in table.metadata}
        strategy, folds = make_folds(table, 5, 3, 42)
        self.assertEqual(strategy, "LeaveOneGroupOut(rider_id)")
        self.assertEqual(len(folds), 3)
        for fold in folds:
            testing = {rider_by_record[record] for record in fold.testing_ids}
            training = {rider_by_record[record] for record in fold.training_ids}
            self.assertEqual(len(testing), 1)
            self.assertFalse(testing & training)
            self.assertEqual(len(fold.validation), 2)


class TrainingTests(unittest.TestCase):
    def test_real_models_fit_and_predict_using_fold_only(self):
        table = make_table(windows=2)
        settings = TrainingSettings(42, 5, 3, 0.5, {
            "decision_tree": [{"max_depth": 2}],
            "knn": [{"n_neighbors": 3}],
            "random_forest": [{"n_estimators": 5}],
            "xgboost": [{"n_estimators": 5, "max_depth": 2, "eval_metric": "logloss"}],
        })
        _, folds = make_folds(make_table(), 5, 3, 42)
        fold = folds[0]
        with threadpool_limits(limits=1), patch("src.imu_pipeline.training.fit_model", wraps=fit_model) as fit:
            scores, predictions, tuning, diagnostics = fit_outer_fold("window", table, fold, 1, settings)
        self.assertEqual(tuple(row["model"] for row in scores), MODEL_NAMES)
        self.assertEqual(len(tuning), 4)
        self.assertFalse(diagnostics["invalid_validation_folds"])
        tested = {int(record.removeprefix("REC_")) for record in fold.testing_ids}
        for call in fit.call_args_list:
            fitted_values = call.args[3]
            self.assertFalse(set(fitted_values[:, 0]) & tested)
        self.assertEqual({row["record_id"] for row in predictions}, fold.testing_ids)
        self.assertTrue(all(0 <= row["probability_berisiko"] <= 1 for row in predictions))
        self.assertEqual(len(predictions), len(fold.testing_ids) * 2 * len(MODEL_NAMES))

    def test_knn_scaler_keeps_training_statistics_during_prediction(self):
        values = np.array([[0.0], [2.0], [4.0], [6.0]])
        labels = np.array([0, 0, 1, 1])
        with threadpool_limits(limits=1):
            model = fit_model("knn", {"n_neighbors": 1}, 42, values, labels)
            probability = risk_probability(model, np.array([[1000.0]]))
        np.testing.assert_array_equal(model.named_steps["scaler"].mean_, [3.0])
        np.testing.assert_array_equal(probability, [1.0])

    def test_metrics_threshold_and_single_class(self):
        metrics = binary_metrics(np.array([0, 0, 1, 1]), np.array([0.1, 0.6, 0.4, 0.5]), 0.5)
        self.assertEqual([metrics[key] for key in ("tn", "fp", "fn", "tp")], [1, 1, 1, 1])
        self.assertEqual(metrics["recall"], 0.5)
        self.assertEqual(metrics["f1"], 0.5)
        self.assertEqual(metrics["specificity"], 0.5)
        single = binary_metrics(np.array([0, 0]), np.array([0.2, 0.2]), 0.5)
        self.assertEqual(single["accuracy"], 1)
        self.assertIsNone(single["roc_auc"])
        self.assertIsNone(single["recall"])

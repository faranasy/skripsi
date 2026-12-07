"""Tuning internal, pelatihan baseline, dan prediksi di fold pengujian."""

import logging
from collections import Counter
from dataclasses import asdict

import numpy as np

from .dataset import DatasetError, RISK_SCENARIOS
from .feature_dataset import csv_bytes, json_bytes
from .metrics import METRICS, binary_metrics, mean_std
from .models import MODEL_NAMES, TrainingSettings, fit_model, risk_probability
from .splitting import Fold, make_folds
from .training_data import FeatureTable

LOGGER = logging.getLogger(__name__)


def two_classes(labels: np.ndarray) -> bool:
    return set(labels) == {0, 1}


def select_parameters(
    name: str, settings: TrainingSettings, table: FeatureTable, labels: np.ndarray,
    validation: list[tuple[int, np.ndarray, np.ndarray]],
) -> tuple[dict, list[dict]]:
    minimum_training_rows = min(len(train) for _, train, _ in validation)
    trials = []
    best = None
    for params in settings.grids[name]:
        trial = {"parameters": params, "validation_scores": []}
        trials.append(trial)
        if name == "knn" and params.get("n_neighbors", 5) > minimum_training_rows:
            trial["skipped_reason"] = "n_neighbors melebihi jumlah baris subset pelatihan terkecil."
            continue
        for fold_index, train, validate in validation:
            model = fit_model(name, params, settings.seed, table.values[train], labels[train])
            result = binary_metrics(labels[validate], risk_probability(model, table.values[validate]),
                                    settings.threshold)
            trial["validation_scores"].append(
                {"inner_fold": fold_index, "f1": result["f1"], "balanced_accuracy": result["balanced_accuracy"]}
            )
        summary = mean_std(trial["validation_scores"], ("f1", "balanced_accuracy"))
        trial.update(summary)
        rank = (summary["f1_mean"], summary["balanced_accuracy_mean"])
        if best is None or rank > best[0]:
            best = (rank, params)
    if best is None:
        raise DatasetError(f"Tidak ada kandidat parameter {name} yang bisa dilatih.")
    return best[1], trials


def fit_outer_fold(
    mode: str, table: FeatureTable, fold: Fold, number: int, settings: TrainingSettings,
) -> tuple[list[dict], list[dict], list[dict], dict]:
    labels = table.labels
    train = table.indices_for(fold.training_ids)
    test = table.indices_for(fold.testing_ids)
    if not two_classes(labels[train]):
        raise DatasetError(f"Mode {mode}, fold {number}: subset pelatihan luar tidak memuat dua kelas.")
    if not len(test):
        raise DatasetError(f"Mode {mode}, fold {number}: subset pengujian luar kosong.")
    if not two_classes(labels[test]):
        LOGGER.warning("Mode %s, fold %d: pengujian hanya berisi satu kelas.", mode, number)

    validation = []
    skipped = []
    for inner_number, (inner_ids, validation_ids) in enumerate(fold.validation, 1):
        fit = table.indices_for(inner_ids)
        validate = table.indices_for(validation_ids)
        if two_classes(labels[fit]) and two_classes(labels[validate]):
            validation.append((inner_number, fit, validate))
        else:
            skipped.append({
                "inner_fold": inner_number,
                "train_labels": dict(Counter(int(label) for label in labels[fit])),
                "validation_labels": dict(Counter(int(label) for label in labels[validate])),
            })
    if not validation:
        raise DatasetError(f"Mode {mode}, fold {number}: tidak ada validasi internal dengan dua kelas.")

    scores, predictions, tuning = [], [], []
    for name in MODEL_NAMES:
        params, trials = select_parameters(name, settings, table, labels, validation)
        tuning.append({"mode": mode, "fold": number, "model": name, "selected": params, "trials": trials})
        model = fit_model(name, params, settings.seed, table.values[train], labels[train])
        probability = risk_probability(model, table.values[test])
        keys = {"mode": mode, "fold": number, "model": name}
        scores.append({**keys, "n_train": len(train), **binary_metrics(labels[test], probability, settings.threshold)})
        for index, score in zip(test, probability):
            meta = table.metadata[index]
            predictions.append({
                **keys, "row_id": meta["row_id"], "record_id": meta["record_id"], "scenario": meta["scenario"],
                "label": int(labels[index]), "probability_berisiko": float(score),
                "prediction": int(score >= settings.threshold),
            })
    diagnostic = {
        "mode": mode, "fold": number,
        "record_ids_train": sorted({table.metadata[i]["record_id"] for i in train}),
        "record_ids_test": sorted({table.metadata[i]["record_id"] for i in test}),
        "invalid_validation_folds": skipped, "test_has_both_classes": two_classes(labels[test]),
    }
    return scores, predictions, tuning, diagnostic


def compare_models(
    modes: tuple[str, ...], scores: list[dict], predictions: list[dict], settings: TrainingSettings,
) -> tuple[list[dict], list[dict]]:
    comparison, scenarios = [], []
    for mode in modes:
        for name in MODEL_NAMES:
            fold_rows = [row for row in scores if (row["mode"], row["model"]) == (mode, name)]
            model_rows = [row for row in predictions if (row["mode"], row["model"]) == (mode, name)]
            labels = np.array([row["label"] for row in model_rows])
            probabilities = np.array([row["probability_berisiko"] for row in model_rows])
            pooled = binary_metrics(labels, probabilities, settings.threshold)
            comparison.append({
                "mode": mode, "model": name, **mean_std(fold_rows, METRICS),
                **{f"oof_{key}": value for key, value in pooled.items()},
            })
            for scenario in sorted(RISK_SCENARIOS):
                risky = [row for row in model_rows if row["scenario"] == scenario and row["label"] == 1]
                positives = sum(row["prediction"] for row in risky)
                scenarios.append({
                    "mode": mode, "model": name, "scenario": scenario, "n_berisiko": len(risky),
                    "record_ids": len({row["record_id"] for row in risky}),
                    "predicted_berisiko": positives, "false_negative": len(risky) - positives,
                    "recall": positives / len(risky) if risky else None,
                })
    return comparison, scenarios


def train_baseline(
    reference: FeatureTable, tables: dict[str, FeatureTable], settings: TrainingSettings,
    provenance: dict,
) -> tuple[dict[str, bytes], list[dict]]:
    strategy, folds = make_folds(reference, settings.outer_splits, settings.inner_splits, settings.seed)
    scores, predictions, tuning, diagnostics = [], [], [], []
    for mode, table in tables.items():
        LOGGER.info("Baseline %s: %d baris, %d fold luar.", mode, len(table.metadata), len(folds))
        for fold_index, fold in enumerate(folds, 1):
            fold_scores, fold_predictions, fold_tuning, diagnostic = fit_outer_fold(
                mode, table, fold, fold_index, settings,
            )
            scores.extend(fold_scores)
            predictions.extend(fold_predictions)
            tuning.extend(fold_tuning)
            diagnostics.append(diagnostic)
            LOGGER.info("Baseline %s: fold %d/%d selesai.", mode, fold_index, len(folds))
        for name in MODEL_NAMES:
            counts = Counter(row["row_id"] for row in predictions if (row["mode"], row["model"]) == (mode, name))
            if counts != Counter(row["row_id"] for row in table.metadata):
                raise DatasetError("Setiap baris harus memiliki tepat satu prediksi uji per model.")

    comparison, scenarios = compare_models(tuple(tables), scores, predictions, settings)
    false_negatives = [row for row in predictions if row["label"] == 1 and row["prediction"] == 0]
    run = {
        **provenance, "settings": asdict(settings), "split_strategy": strategy,
        "augmentation": "none", "selection": ["validation_f1_berisiko", "validation_balanced_accuracy",
                                               "ordered_candidates"],
        "folds": [
            {"fold": number, "train": sorted(fold.training_ids), "test": sorted(fold.testing_ids),
             "validation": [{"train": sorted(fit), "validation": sorted(validate)}
                            for fit, validate in fold.validation]}
            for number, fold in enumerate(folds, 1)
        ],
        "fold_diagnostics": diagnostics,
    }
    return {
        "run.json": json_bytes(run),
        "tuning.json": json_bytes(tuning),
        "metrics_per_fold.csv": csv_bytes(tuple(scores[0]), scores),
        "model_comparison.csv": csv_bytes(tuple(comparison[0]), comparison),
        "predictions.csv": csv_bytes(tuple(predictions[0]), predictions),
        "false_negatives.csv": csv_bytes(tuple(predictions[0]), false_negatives),
        "scenario_recall.csv": csv_bytes(tuple(scenarios[0]), scenarios),
    }, comparison

"""Evaluasi prediksi uji baseline dan seleksi model untuk inferensi per rekaman."""

import csv
import hashlib
import io
import json
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import numpy as np

from .dataset import DatasetError, csv_rows
from .metrics import binary_metrics
from .models import MODEL_NAMES, TrainingSettings
from .splitting import make_folds
from .training import compare_models
from .training_data import FeatureTable

PREDICTION_FIELDS = (
    "mode", "fold", "model", "row_id", "record_id", "scenario", "label",
    "probability_berisiko", "prediction",
)


def evaluate_baseline(
    path: Path, tables: dict[str, FeatureTable], settings: TrainingSettings,
    feature_hashes: dict[str, str],
) -> tuple[dict, list[dict], list[dict]]:
    """Hitung ulang metrik dari prediksi OOF yang cocok dengan split dan snapshot aktif."""
    try:
        raw = path.read_bytes()
        with ZipFile(io.BytesIO(raw)) as archive:
            run = json.loads(archive.read("run.json"))
            rows = list(csv_rows(io.StringIO(archive.read("predictions.csv").decode()), PREDICTION_FIELDS))
    except (BadZipFile, KeyError, ValueError, csv.Error) as exc:
        raise DatasetError("Arsip baseline tidak valid. Jalankan ulang scripts.train_models.") from exc
    if (not isinstance(run, dict) or run.get("augmentation") != "none" or
            run.get("settings") != asdict(settings) or run.get("feature_artifact_hashes") != feature_hashes):
        raise DatasetError("Baseline berbeda dari konfigurasi atau fitur saat ini. Latih ulang baseline.")

    strategy, folds = make_folds(tables["record"], settings.outer_splits, settings.inner_splits, settings.seed)
    fold_description = [
        {"fold": number, "train": sorted(fold.training_ids), "test": sorted(fold.testing_ids),
         "validation": [{"train": sorted(train), "validation": sorted(validate)}
                        for train, validate in fold.validation]}
        for number, fold in enumerate(folds, 1)
    ]
    if strategy != run.get("split_strategy") or fold_description != run.get("folds"):
        raise DatasetError("Daftar fold pada arsip baseline tidak cocok dengan pembagian aktif.")

    fold_by_record = {record_id: number for number, fold in enumerate(folds, 1)
                      for record_id in fold.testing_ids}
    expected = {
        (mode, name, row["row_id"]): row
        for mode, table in tables.items() for name in MODEL_NAMES for row in table.metadata
    }
    predictions = []
    by_fold = defaultdict(list)
    for row in rows:
        key = (row["mode"], row["model"], row["row_id"])
        meta = expected.pop(key, None)
        prob = float(row["probability_berisiko"])
        if (meta is None or any(row[field] != meta[field] for field in ("label", "record_id", "scenario"))
                or row["fold"] != str(fold_by_record[meta["record_id"]])
                or not 0 <= prob <= 1 or row["prediction"] != str(int(prob >= settings.threshold))):
            raise DatasetError(f"Prediksi OOF duplikat atau tidak sesuai dengan metadata fold: {key}.")
        entry = {**row, "fold": int(row["fold"]), "label": int(row["label"]),
                 "prediction": int(row["prediction"]), "probability_berisiko": prob}
        predictions.append(entry)
        by_fold[(entry["mode"], entry["model"], entry["fold"])].append(entry)
    if expected:
        raise DatasetError("Baseline tidak memuat seluruh prediksi uji yang diperlukan.")

    scores = []
    for (mode, name, fold), entries in sorted(by_fold.items()):
        labels = np.array([entry["label"] for entry in entries])
        probabilities = np.array([entry["probability_berisiko"] for entry in entries])
        scores.append({"mode": mode, "model": name, "fold": fold,
                       **binary_metrics(labels, probabilities, settings.threshold)})
    comparison, scenarios = compare_models(tuple(tables), scores, predictions, settings)
    ranking = sorted((row for row in comparison if row["mode"] == "record"), key=rank_key, reverse=True)
    errors = [row for row in predictions if row["label"] != row["prediction"]]
    return {
        "selected_model": ranking[0]["model"],
        "model_ranking_per_record": [row["model"] for row in ranking],
        "ranking_criteria": [
            "oof_recall_berisiko", "oof_f1_berisiko", "oof_balanced_accuracy",
            "f1_std_rendah", "false_negative_rendah",
        ],
        "threshold": settings.threshold,
        "evaluation_unit_for_selection": "record",
        "baseline_sha256": hashlib.sha256(raw).hexdigest(),
        "feature_artifact_hashes": feature_hashes,
        "split_strategy": strategy,
        "folds": fold_description,
        "augmentation": "none",
        "evaluation_design": "grouped_nested_cross_validation",
        "models": comparison,
        "scenario_recall": scenarios,
    }, scores, errors


def rank_key(row: dict) -> tuple[float, ...]:
    f1_std = row["f1_std"]
    return (row["oof_recall"], row["oof_f1"], row["oof_balanced_accuracy"],
            -f1_std if f1_std is not None else float("-inf"), -row["oof_fn"])

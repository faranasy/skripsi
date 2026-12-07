"""Latih ulang, serialisasi aman, dan gunakan model dari bundel terversi."""

import hashlib
import json
from importlib.metadata import version
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import numpy as np
import skops.io
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import LeaveOneGroupOut, StratifiedGroupKFold
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier
from xgboost import XGBClassifier, __version__ as xgboost_version

from .dataset import LABELS, SENSOR_COLUMNS, DatasetError, parse_inference_recording
from .feature_dataset import json_bytes
from .features import FeatureSettings, extract_features, feature_units
from .models import MODEL_NAMES, TrainingSettings, fit_model, risk_probability
from .training import select_parameters, two_classes
from .training_data import FeatureTable


def deserialize_model(name: str, data: bytes):
    if name == "xgboost":
        model = XGBClassifier(n_jobs=1)
        model.load_model(bytearray(data))
        return model
    expected_types = {"decision_tree": DecisionTreeClassifier, "random_forest": RandomForestClassifier,
                      "knn": Pipeline}
    if name not in expected_types:
        raise DatasetError(f"Model tidak dikenal: {name}.")
    untrusted = skops.io.get_untrusted_types(data=data)
    allowed = {
        "decision_tree": {"sklearn.tree._tree.Tree"},
        "random_forest": {"sklearn.tree._tree.Tree"},
        "knn": set(),
    }[name]
    if set(untrusted) - allowed:
        raise DatasetError(f"Tipe model {name} di luar daftar yang diizinkan: {untrusted}.")
    model = skops.io.loads(data, trusted=untrusted)
    if type(model) is not expected_types[name]:
        raise DatasetError(f"Bundel tidak memuat estimator {name} yang diharapkan.")
    if name == "knn" and (
        list(model.named_steps) != ["scaler", "knn"] or
        type(model.named_steps["scaler"]) is not StandardScaler or
        type(model.named_steps["knn"]) is not KNeighborsClassifier
    ):
        raise DatasetError("Bundel KNN tidak memuat pipeline scaler dan KNN yang diharapkan.")
    return model


def fit_release_models(
    reference: FeatureTable, schema: dict, evaluation: dict, settings: TrainingSettings,
) -> tuple[dict[str, bytes], dict]:
    """Pilih parameter dengan CV pada semua kandidat, lalu fit model untuk digunakan."""
    ids = np.array([row["record_id"] for row in reference.metadata])
    labels = reference.labels
    if evaluation["split_strategy"] == "LeaveOneGroupOut(rider_id)":
        groups = np.array([row["rider_id"].strip() for row in reference.metadata])
        cv = LeaveOneGroupOut()
    else:
        groups = ids
        cv = StratifiedGroupKFold(settings.inner_splits, shuffle=True, random_state=settings.seed)
    validation = [(number, train, test) for number, (train, test) in
                  enumerate(cv.split(ids, labels, groups), 1)
                  if two_classes(labels[train]) and two_classes(labels[test])]
    if not validation:
        raise DatasetError("Data tidak memiliki fold tuning dengan kedua kelas untuk refit.")

    entries, models = {}, {}
    for name in MODEL_NAMES:
        params, trials = select_parameters(name, settings, reference, labels, validation)
        model = fit_model(name, params, settings.seed, reference.values, labels)
        if name == "xgboost":
            data = bytes(model.get_booster().save_raw(raw_format="ubj"))
            path = f"estimators/{name}.ubj"
        else:
            data = skops.io.dumps(model)
            path = f"estimators/{name}.skops"
        restored = deserialize_model(name, data)
        before = risk_probability(model, reference.values)
        after = risk_probability(restored, reference.values)
        if not np.array_equal(before, after):
            raise DatasetError(f"Probabilitas {name} berubah setelah model dimuat ulang.")
        entries[path] = data
        models[name] = {"file": path, "sha256": hashlib.sha256(data).hexdigest(),
                        "parameters": params, "tuning": trials}

    manifest = {
        "schema_version": 1,
        "selected_model": evaluation["selected_model"],
        "mode": "record",
        "augmentation": evaluation["augmentation"],
        "seed": settings.seed,
        "threshold": settings.threshold,
        "feature_schema": schema,
        "training_records": len(ids),
        "training_label_counts": {str(label): int(np.count_nonzero(labels == label)) for label in LABELS.values()},
        "rider_ids": sorted({row["rider_id"] for row in reference.metadata}),
        "dataset_manifest_sha256": evaluation["dataset_manifest_sha256"],
        "baseline_sha256": evaluation["baseline_sha256"],
        "feature_artifact_hashes": evaluation["feature_artifact_hashes"],
        "refit_validation": [
            {"fold": number, "train": sorted(ids[train]), "validation": sorted(ids[validate])}
            for number, train, validate in validation
        ],
        "models": models,
        "versions": {library: version(library) for library in ("numpy", "scikit-learn", "skops")},
    }
    manifest["versions"]["xgboost"] = xgboost_version
    entries["manifest.json"] = json_bytes(manifest)
    return entries, manifest


def predict_recording(bundle: Path, raw: bytes, requested_model: str | None = None) -> dict:
    try:
        with ZipFile(bundle) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            if manifest["schema_version"] != 1 or manifest["mode"] != "record":
                raise DatasetError("Versi atau mode bundel tidak didukung.")
            name = requested_model or manifest["selected_model"]
            if name not in MODEL_NAMES:
                raise DatasetError(f"Model tidak dikenal: {name}.")
            model_info = manifest["models"][name]
            data = archive.read(model_info["file"])
        if hashlib.sha256(data).hexdigest() != model_info["sha256"]:
            raise DatasetError("Checksum estimator berbeda dari manifest.")
        schema = manifest["feature_schema"]
        columns = [entry["name"] for entry in schema["feature_columns"]]
        if (columns != list(feature_units()) or schema["input_channels"] != list(SENSOR_COLUMNS)
                or schema["label_mapping"] != LABELS):
            raise DatasetError("Urutan fitur, kanal input, atau pemetaan label tidak cocok.")
        threshold = manifest["threshold"]
        if type(threshold) not in (float, int) or not 0 < threshold < 1:
            raise DatasetError("Threshold bundel tidak valid.")
        if name != "xgboost" and any(manifest["versions"][lib] != version(lib)
                                     for lib in ("scikit-learn", "skops")):
            raise DatasetError("Versi scikit-learn atau skops berbeda dari bundel. Gunakan requirements.txt.")
        samples, interval = (schema["sampling"][key] for key in ("samples_per_record", "interval_ms"))
        if type(samples) is not int or samples < 3 or type(interval) is not int or interval <= 0:
            raise DatasetError("Konfigurasi sampling bundel tidak valid.")
        settings = FeatureSettings(**schema["settings"])
        sensor = parse_inference_recording(raw, samples, interval)
        features = extract_features(sensor, interval, settings)
        model = deserialize_model(name, data)
        risk = float(risk_probability(model, np.array([[features[column] for column in columns]]))[0])
        if not 0 <= risk <= 1:
            raise DatasetError("Estimator menghasilkan probabilitas tidak valid.")
    except (BadZipFile, KeyError, TypeError, UnicodeError) as exc:
        raise DatasetError("Arsip model atau input CSV tidak dapat dibaca.") from exc
    predicted = "BERISIKO" if risk >= threshold else "NORMAL"
    probabilities = {"NORMAL": 1 - risk, "BERISIKO": risk}
    return {"model": name, "label": predicted, "label_id": LABELS[predicted], "probabilities": probabilities,
            "confidence": probabilities[predicted], "threshold": threshold}

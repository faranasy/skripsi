"""Konfigurasi dan pembuatan empat estimator baseline."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import yaml
from sklearn.ensemble import RandomForestClassifier
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier
from sklearn.utils.class_weight import compute_sample_weight
from xgboost import XGBClassifier

from .dataset import DatasetError

MODEL_NAMES = ("decision_tree", "knn", "random_forest", "xgboost")


@dataclass(frozen=True)
class TrainingSettings:
    seed: int
    outer_splits: int
    inner_splits: int
    threshold: float
    grids: dict[str, list[dict]]

    @classmethod
    def load(cls, path: Path) -> "TrainingSettings":
        with path.open(encoding="utf-8") as stream:
            options = yaml.safe_load(stream)
        if not isinstance(options, dict):
            raise DatasetError("Konfigurasi model harus berupa pemetaan.")
        seed, outer, inner = (options.get(name) for name in ("seed", "outer_splits", "inner_splits"))
        if type(seed) is not int or not 0 <= seed < 2**32:
            raise DatasetError("Seed harus bilangan bulat dalam rentang uint32.")
        if any(type(value) is not int or value < 2 for value in (outer, inner)):
            raise DatasetError("Jumlah fold luar dan dalam harus bilangan bulat minimal dua.")
        threshold = options.get("threshold")
        if type(threshold) not in (int, float) or not 0 < threshold < 1:
            raise DatasetError("Threshold harus lebih dari nol dan kurang dari satu.")
        models = options.get("models")
        if not isinstance(models, dict) or set(models) != set(MODEL_NAMES):
            raise DatasetError("Konfigurasi harus memuat Decision Tree, KNN, Random Forest, dan XGBoost.")
        grids = {}
        for name in MODEL_NAMES:
            model = models[name]
            base = model.get("base") if isinstance(model, dict) else None
            overrides = model.get("candidates") if isinstance(model, dict) else None
            if (not isinstance(base, dict) or not isinstance(overrides, list) or not overrides or
                    any(not isinstance(candidate, dict) for candidate in overrides)):
                raise DatasetError(f"Model {name} memerlukan base dan daftar candidates.")
            grids[name] = [{**base, **candidate} for candidate in overrides]
        return cls(seed, outer, inner, float(threshold), grids)


def fit_model(name: str, params: dict, seed: int, values: np.ndarray, labels: np.ndarray):
    """Buat estimator baru dan fit hanya dengan baris yang diterima."""
    if name == "decision_tree":
        estimator = DecisionTreeClassifier(**{**params, "random_state": seed})
    elif name == "knn":
        estimator = Pipeline([("scaler", StandardScaler()), ("knn", KNeighborsClassifier(**params))])
    elif name == "random_forest":
        estimator = RandomForestClassifier(**{**params, "random_state": seed, "n_jobs": 1})
    elif name == "xgboost":
        estimator = XGBClassifier(**{**params, "random_state": seed, "n_jobs": 1,
                                    "tree_method": "hist", "objective": "binary:logistic"})
        return estimator.fit(values, labels, sample_weight=compute_sample_weight("balanced", labels))
    else:
        raise DatasetError(f"Algoritma tidak dikenal: {name}")
    return estimator.fit(values, labels)


def risk_probability(estimator, values: np.ndarray) -> np.ndarray:
    classes = list(estimator.classes_)
    if classes != [0, 1]:
        raise DatasetError("Estimator harus mengenali kedua kelas biner.")
    return estimator.predict_proba(values)[:, classes.index(1)]

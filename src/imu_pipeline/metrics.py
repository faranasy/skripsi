"""Metrik klasifikasi biner dengan BERISIKO sebagai kelas positif."""

import numpy as np
from sklearn.metrics import confusion_matrix, roc_auc_score

METRICS = (
    "accuracy", "precision", "recall", "specificity", "f1", "f1_macro",
    "balanced_accuracy", "roc_auc",
)


def binary_metrics(labels: np.ndarray, probabilities: np.ndarray, threshold: float) -> dict:
    predicted = probabilities >= threshold
    tn, fp, fn, tp = (int(value) for value in confusion_matrix(labels, predicted, labels=[0, 1]).ravel())
    has_normal = tn + fp > 0
    has_risk = tp + fn > 0
    recall = tp / (tp + fn) if has_risk else None
    specificity = tn / (tn + fp) if has_normal else None
    f1 = 2 * tp / (2 * tp + fp + fn) if has_risk else None
    both_classes = has_normal and has_risk
    return {
        "n_test": len(labels),
        "n_normal": tn + fp,
        "n_berisiko": tp + fn,
        "tn": tn, "fp": fp, "fn": fn, "tp": tp,
        "accuracy": (tn + tp) / len(labels) if len(labels) else None,
        "precision": (tp / (tp + fp) if tp + fp else 0.0) if has_risk else None,
        "recall": recall,
        "specificity": specificity,
        "f1": f1,
        "f1_macro": (f1 + 2 * tn / (2 * tn + fp + fn)) / 2 if both_classes else None,
        "balanced_accuracy": (recall + specificity) / 2 if both_classes else None,
        "roc_auc": float(roc_auc_score(labels, probabilities)) if both_classes else None,
    }


def mean_std(rows: list[dict], metrics: tuple[str, ...]) -> dict:
    result = {}
    for name in metrics:
        values = [row[name] for row in rows if row[name] is not None]
        result[f"{name}_mean"] = float(np.mean(values)) if values else None
        result[f"{name}_std"] = float(np.std(values, ddof=1)) if len(values) > 1 else None
        result[f"{name}_n_folds"] = len(values)
    return result

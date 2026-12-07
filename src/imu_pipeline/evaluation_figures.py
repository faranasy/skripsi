"""Visualisasi confusion matrix biner dari prediksi out-of-fold."""

import io

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure


def confusion_figure(comparisons: list[dict], selected_model: str) -> bytes:
    rows = [row for row in comparisons if row["model"] in {selected_model, "xgboost"}]
    figure = Figure(figsize=(9, 7), layout="constrained")
    FigureCanvasAgg(figure)
    plots = figure.subplots((len(rows) + 1) // 2, 2, squeeze=False).ravel()
    for axis in plots[len(rows):]:
        axis.set_visible(False)
    for axis, row in zip(plots, rows):
        matrix = [[row["oof_tn"], row["oof_fp"]], [row["oof_fn"], row["oof_tp"]]]
        largest = max(value for line in matrix for value in line)
        axis.imshow(matrix, cmap="Blues", vmin=0, vmax=max(largest, 1))
        axis.set_xticks([0, 1], ["NORMAL", "BERISIKO"])
        axis.set_yticks([0, 1], ["NORMAL", "BERISIKO"])
        axis.set_xlabel("Prediksi")
        axis.set_ylabel("Label aktual")
        model = {"random_forest": "Random Forest", "xgboost": "XGBoost", "knn": "KNN",
                 "decision_tree": "Decision Tree"}[row["model"]]
        unit = "per rekaman" if row["mode"] == "record" else "per window"
        axis.set_title(f"{model} {unit}")
        for i, line in enumerate(matrix):
            for j, value in enumerate(line):
                axis.text(j, i, str(value), color="white" if value > largest / 2 else "#081c38",
                          ha="center", va="center", fontsize=16)
    figure.suptitle("Confusion matrix dari fold uji")
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png", dpi=160)
    return buffer.getvalue()

"""Ekspor Random Forest per rekaman dari bundel ke header C++ ESP32."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

from src.imu_pipeline.dataset import LABELS, SENSOR_COLUMNS
from src.imu_pipeline.features import feature_units
from src.imu_pipeline.model_bundle import deserialize_model


def render(bundle: Path, expected_records: int) -> str:
    with ZipFile(bundle) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        if manifest["training_records"] != expected_records:
            raise ValueError(f"Bundel berisi {manifest['training_records']} rekaman, target {expected_records}.")
        info = manifest["models"]["random_forest"]
        data = archive.read(info["file"])
    if hashlib.sha256(data).hexdigest() != info["sha256"]:
        raise ValueError("Checksum Random Forest berbeda dari manifest.")
    schema = manifest["feature_schema"]
    settings = schema["settings"]
    if (manifest["mode"] != "record" or schema["input_channels"] != list(SENSOR_COLUMNS)
            or [item["name"] for item in schema["feature_columns"]] != list(feature_units())
            or schema["label_mapping"] != LABELS
            or schema["sampling"] != {"samples_per_record": 500, "interval_ms": 20}
            or settings["moving_average_ms"] != 500
            or settings["yaw_reversal_threshold_rads"] != 0.15
            or settings["yaw_band_hz"] != [0.2, 1.5]):
        raise ValueError("Kontrak fitur bundel berbeda dari firmware.")
    model = deserialize_model("random_forest", data)
    if model.classes_.tolist() != [0, 1] or model.n_features_in_ != len(feature_units()):
        raise ValueError("Random Forest harus memakai label biner dan kontrak fitur IMU yang sama.")
    nodes, roots = [], []
    for estimator in model.estimators_:
        tree = estimator.tree_
        offset = len(nodes)
        roots.append(offset)
        for i in range(tree.node_count):
            if tree.children_left[i] == -1:
                values = tree.value[i, 0]
                nodes.append((0, 0, -1, float(values[1] / values.sum())))
            else:
                nodes.append((offset + tree.children_left[i], offset + tree.children_right[i],
                              tree.feature[i], float(tree.threshold[i])))
    if len(nodes) > 65536:
        raise ValueError("Jumlah node melebihi kapasitas indeks 16 bit.")
    rows = "\n".join(f"  {{{a}, {b}, {column}, {value:.17g}}}," for a, b, column, value in nodes)
    return f"""// Dihasilkan oleh scripts.export_esp32. Jangan diedit manual.
#pragma once
#include <cstdint>
namespace imu_model {{
constexpr int training_records = {expected_records};
constexpr double threshold = {manifest['threshold']:.17g};
constexpr char estimator_sha256[] = "{info['sha256']}";
struct Node {{ uint16_t left, right; int16_t feature; double value; }};
constexpr Node nodes[] = {{
{rows}
}};
constexpr uint16_t roots[] = {{{', '.join(map(str, roots))}}};
}}  // namespace imu_model
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--records", type=int, required=True)
    parser.add_argument("--output", type=Path, default=Path("esp32/imu_risk/ModelData.h"))
    args = parser.parse_args()
    try:
        header = render(args.bundle, args.records)
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")
    args.output.write_text(header, encoding="utf-8")


if __name__ == "__main__":
    main()

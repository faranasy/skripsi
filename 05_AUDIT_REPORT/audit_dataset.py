"""Audit menyeluruh dataset IMU ESP32-MPU6050 untuk deteksi perilaku berkendara berisiko.

Script ini bersifat read-only terhadap data mentah:
- Menelusuri CSV secara rekursif, termasuk file ZIP dan ZIP di dalam ZIP.
- Memvalidasi skema, integritas timestamp, batas fisik sensor (±8 G, ±500 dps),
  diagnostik temperatur (-40..+85 °C), dan konsistensi kalibrasi gyroscope.
- Menghitung statistik lengkap, mendeteksi sampel/rekaman anomali dengan pendekatan
  robust (MAD/IQR/persentil), serta mengevaluasi konsistensi label & skenario.
- Menyimpan laporan CSV, template metadata, dan visualisasi sinyal ke 05_AUDIT_REPORT/.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import re
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

os.environ.setdefault("MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "matplotlib_cache"))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


EXPECTED_COLUMNS = [
    "sample_index",
    "elapsed_ms",
    "label",
    "scenario",
    "accel_x_mps2",
    "accel_y_mps2",
    "accel_z_mps2",
    "gyro_x_raw_rads",
    "gyro_y_raw_rads",
    "gyro_z_raw_rads",
    "gyro_x_cal_rads",
    "gyro_y_cal_rads",
    "gyro_z_cal_rads",
    "temp_C",
    "temp_valid",
]

NUMERIC_COLUMNS = [
    "sample_index",
    "elapsed_ms",
    "accel_x_mps2",
    "accel_y_mps2",
    "accel_z_mps2",
    "gyro_x_raw_rads",
    "gyro_y_raw_rads",
    "gyro_z_raw_rads",
    "gyro_x_cal_rads",
    "gyro_y_cal_rads",
    "gyro_z_cal_rads",
    "temp_C",
    "temp_valid",
]

STANDARD_GRAVITY = 9.80665
ACCEL_8G_LIMIT_MPS2 = 78.4532     # ±8 G dalam m/s²
GYRO_500DPS_LIMIT_RADS = 8.72665  # ±500 deg/s dalam rad/s
TARGET_SAMPLES = 500
TARGET_INTERVAL_MS = 20
TARGET_END_MS = 9980
MA_WINDOW_SAMPLES = 25            # 25 sampel @ 50 Hz = 0.50 detik

# Parameter referensi kalibrasi 6 posisi dari dokumentasi penelitian
REF_ACCEL_BIAS = (0.230450, -0.082959, -0.481035)
REF_ACCEL_SCALE = (1.003755, 1.002045, 1.003235)


@dataclass
class SourceRecord:
    """Representasi satu file CSV dari filesystem atau dari dalam arsip ZIP."""

    source_type: str      # "FILE" atau "ZIP"
    virtual_path: str     # Path relatif atau path arsip virtual (zip::inner)
    folder_path: str
    filename: str
    size_bytes: int
    raw_bytes: bytes


def iter_zip_csvs(raw_bytes: bytes, parent_virtual: str) -> Iterator[SourceRecord]:
    """Menelusuri CSV dan ZIP bersarang di dalam buffer ZIP secara rekursif."""
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            inner_name = info.filename
            inner_virtual = f"{parent_virtual}::{inner_name}"
            lower_name = inner_name.lower()
            data = zf.read(info)
            if lower_name.endswith(".csv"):
                inner_path = Path(inner_name)
                yield SourceRecord(
                    source_type="ZIP",
                    virtual_path=inner_virtual,
                    folder_path=f"{parent_virtual}::{inner_path.parent.as_posix()}",
                    filename=inner_path.name,
                    size_bytes=len(data),
                    raw_bytes=data,
                )
            elif lower_name.endswith(".zip"):
                yield from iter_zip_csvs(data, inner_virtual)


def discover_csv_sources(root_dir: Path, output_dir: Path) -> list[SourceRecord]:
    """Menemukan seluruh file CSV (termasuk dalam ZIP/ZIP bersarang) secara rekursif."""
    sources: list[SourceRecord] = []
    output_resolved = output_dir.resolve()
    excluded_dir = (root_dir / "99_EXCLUDED_HOLD_REVIEW").resolve()

    for dirpath, dirnames, filenames in os.walk(root_dir):
        current_dir = Path(dirpath)
        cur_res = current_dir.resolve()
        if (
            cur_res == output_resolved
            or output_resolved in cur_res.parents
            or cur_res == excluded_dir
            or excluded_dir in cur_res.parents
        ):
            dirnames[:] = []
            continue
        dirnames[:] = sorted(
            d for d in dirnames
            if (current_dir / d).resolve() not in (output_resolved, excluded_dir)
        )

        for fname in sorted(filenames):
            fpath = current_dir / fname
            rel = fpath.relative_to(root_dir).as_posix()
            lower = fname.lower()
            if lower.endswith(".csv"):
                raw = fpath.read_bytes()
                sources.append(
                    SourceRecord(
                        source_type="FILE",
                        virtual_path=rel,
                        folder_path=fpath.parent.relative_to(root_dir).as_posix(),
                        filename=fname,
                        size_bytes=len(raw),
                        raw_bytes=raw,
                    )
                )
            elif lower.endswith(".zip"):
                raw = fpath.read_bytes()
                sources.extend(iter_zip_csvs(raw, rel))
    return sources


def parse_filename_metadata(filename: str) -> dict[str, str]:
    """Mengekstrak pola kelas, nomor rekaman, dan timestamp dari nama file tanpa menebak pengendara."""
    stem = Path(filename).stem
    rec_id = "UNKNOWN"
    ts_token = "NOT_RECORDED"
    date_str = "NOT_RECORDED"

    m_std = re.match(r"^(NORMAL|BERISIKO_[A-Z_]+)_(\d{3})_(\d{8})_(\d{6})$", stem)
    m_upt = re.match(r"^(NORMAL|BERISIKO_[A-Z_]+)_(\d{3})_(UPTIME_\d+s)$", stem)
    m_fw_new = re.match(r"^(NORMAL|BERISIKO_[A-Z_]+)_(\d{6})_(\d{8})(?:_(\d+))?$", stem)

    if m_std:
        rec_id = m_std.group(2)
        d, t = m_std.group(3), m_std.group(4)
        ts_token = f"{d}_{t}"
        date_str = f"{d[:4]}-{d[4:6]}-{d[6:8]} {t[:2]}:{t[2:4]}:{t[4:6]}"
    elif m_upt:
        rec_id = m_upt.group(2)
        ts_token = m_upt.group(3)
    elif m_fw_new:
        t, d = m_fw_new.group(2), m_fw_new.group(3)
        ts_token = f"{d}_{t}"
        date_str = f"{d[:4]}-{d[4:6]}-{d[6:8]} {t[:2]}:{t[2:4]}:{t[4:6]}"
        if m_fw_new.group(4):
            rec_id = m_fw_new.group(4)

    return {"record_seq": rec_id, "timestamp_token": ts_token, "datetime_str": date_str}


def infer_folder_expectation(folder_path: str) -> tuple[str, str]:
    """Menentukan kelas dan skenario yang diharapkan berdasarkan nama folder."""
    fl = folder_path.lower()
    if "normal" in fl:
        return "NORMAL", "TIDAK_ADA"
    if "brake" in fl or "pengereman" in fl:
        return "BERISIKO", "PENGEREMAN"
    if "aksel" in fl:
        return "BERISIKO", "AKSELERASI"
    if "sudden lane" in fl or "sudden_lane" in fl:
        return "BERISIKO", "SUDDEN_LANE_CHANGE"
    if "sudden turn" in fl or "sudden_turn" in fl:
        return "BERISIKO", "SUDDEN_TURN_LEGACY"
    if "zigzag" in fl:
        return "BERISIKO", "ZIGZAG"
    return "UNKNOWN", "UNKNOWN"


def moving_average(arr: np.ndarray, window: int = MA_WINDOW_SAMPLES) -> np.ndarray:
    """Menghitung moving average simetris (center=True, min_periods=1) tanpa duplikasi tepi."""
    return pd.Series(arr).rolling(window=window, center=True, min_periods=1).mean().to_numpy(dtype=float)


def count_hysteresis_cycles(signal: np.ndarray, threshold: float = 0.15) -> int:
    """Menghitung jumlah pembalikan arah berulang pada sinyal gyro terhalus."""
    state = 0
    reversals = 0
    for val in signal:
        if val > threshold:
            if state == -1:
                reversals += 1
            state = 1
        elif val < -threshold:
            if state == 1:
                reversals += 1
            state = -1
    return reversals


def compute_axis_stats(arr: np.ndarray, prefix: str) -> dict[str, float]:
    """Menghitung statistik lengkap untuk satu kanal sensor."""
    s = pd.Series(arr)
    diffs = np.abs(np.diff(arr)) if len(arr) > 1 else np.array([0.0])
    return {
        f"{prefix}_mean": float(np.mean(arr)),
        f"{prefix}_median": float(np.median(arr)),
        f"{prefix}_std": float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0,
        f"{prefix}_var": float(np.var(arr, ddof=1)) if len(arr) > 1 else 0.0,
        f"{prefix}_rms": float(np.sqrt(np.mean(arr ** 2))),
        f"{prefix}_min": float(np.min(arr)),
        f"{prefix}_max": float(np.max(arr)),
        f"{prefix}_p5": float(np.percentile(arr, 5)),
        f"{prefix}_p25": float(np.percentile(arr, 25)),
        f"{prefix}_p75": float(np.percentile(arr, 75)),
        f"{prefix}_p95": float(np.percentile(arr, 95)),
        f"{prefix}_p99": float(np.percentile(arr, 99)),
        f"{prefix}_skew": float(s.skew()) if len(arr) > 2 else 0.0,
        f"{prefix}_kurt": float(s.kurt()) if len(arr) > 3 else 0.0,
        f"{prefix}_max_step_diff": float(np.max(diffs)),
    }


def detect_flagged_samples(
    df: pd.DataFrame,
    virtual_path: str,
    amag: np.ndarray,
    gmag: np.ndarray,
) -> list[dict]:
    """Mengidentifikasi sampel yang melanggar batas fisik atau merupakan lonjakan ekstrem."""
    flagged: list[dict] = []
    seen_reasons: dict[int, list[tuple[str, str]]] = {}

    def add_flag(idx: int, ftype: str, reason: str) -> None:
        seen_reasons.setdefault(idx, []).append((ftype, reason))

    ax = df["accel_x_mps2"].to_numpy()
    ay = df["accel_y_mps2"].to_numpy()
    az = df["accel_z_mps2"].to_numpy()
    gxr = df["gyro_x_raw_rads"].to_numpy()
    gyr = df["gyro_y_raw_rads"].to_numpy()
    gzr = df["gyro_z_raw_rads"].to_numpy()
    gx = df["gyro_x_cal_rads"].to_numpy()
    gy = df["gyro_y_cal_rads"].to_numpy()
    gz = df["gyro_z_cal_rads"].to_numpy()
    temp = df["temp_C"].to_numpy()
    tvalid = df["temp_valid"].to_numpy()

    for i in range(len(df)):
        vals = [ax[i], ay[i], az[i], gxr[i], gyr[i], gzr[i], gx[i], gy[i], gz[i], temp[i]]
        if any(np.isnan(v) or np.isinf(v) for v in vals):
            add_flag(i, "NON_FINITE", "Nilai NaN atau Inf terdeteksi.")
        if ax[i] == 0 and ay[i] == 0 and az[i] == 0 and gxr[i] == 0 and gyr[i] == 0 and gzr[i] == 0:
            add_flag(i, "ALL_ZERO_MOTION", "Keenam kanal accelerometer dan gyroscope bernilai tepat nol.")
        if max(abs(ax[i]), abs(ay[i]), abs(az[i])) > ACCEL_8G_LIMIT_MPS2:
            add_flag(i, "ACCEL_OVER_8G", f"Sumbu accel melebihi batas ±8 G ({ACCEL_8G_LIMIT_MPS2:.2f} m/s²).")
        if max(abs(gxr[i]), abs(gyr[i]), abs(gzr[i])) > GYRO_500DPS_LIMIT_RADS:
            add_flag(i, "GYRO_OVER_500DPS", f"Sumbu gyro raw melebihi batas ±500 dps ({GYRO_500DPS_LIMIT_RADS:.2f} rad/s).")
        if temp[i] < -40.0 or temp[i] > 85.0 or tvalid[i] != 1:
            add_flag(i, "TEMP_OUT_OF_RANGE", f"Temperatur {temp[i]:.2f} °C atau flag temp_valid={tvalid[i]} tidak valid.")
        if amag[i] > 3.0 * STANDARD_GRAVITY:
            add_flag(i, "ACCEL_SPIKE_GT_3G", f"Magnitudo accel {amag[i]:.2f} m/s² (> 3G = 29.42 m/s²), perlu verifikasi kondisi jalan/benturan.")
        if gmag[i] > 3.5:
            add_flag(i, "GYRO_SPIKE_GT_3_5", f"Magnitudo gyro {gmag[i]:.2f} rad/s (> 3.5 rad/s), rotasi/getaran kuat.")

    for i, reasons in sorted(seen_reasons.items()):
        types = "|".join(r[0] for r in reasons)
        detail = "; ".join(r[1] for r in reasons)
        flagged.append(
            {
                "source_file": virtual_path,
                "sample_index": int(df["sample_index"].iloc[i]),
                "elapsed_ms": int(df["elapsed_ms"].iloc[i]),
                "accel_x_mps2": float(ax[i]),
                "accel_y_mps2": float(ay[i]),
                "accel_z_mps2": float(az[i]),
                "gyro_x_cal_rads": float(gx[i]),
                "gyro_y_cal_rads": float(gy[i]),
                "gyro_z_cal_rads": float(gz[i]),
                "accel_mag_mps2": float(amag[i]),
                "gyro_mag_rads": float(gmag[i]),
                "temp_C": float(temp[i]),
                "anomaly_type": types,
                "reason": detail,
            }
        )
    return flagged


def classify_audit_status(
    tech_errors: list[str],
    scenario_csv: str,
    expected_scenario: str,
    amag: np.ndarray,
    gmag: np.ndarray,
    ax_ma: np.ndarray,
    gz_ma: np.ndarray,
    gy_std: float,
    az_std: float,
    gz_cycles: int,
    yaw_deg: float,
    ts_token: str,
) -> tuple[str, str]:
    """Menentukan status audit terpisah antara kelayakan teknis dan kelayakan perilaku/label."""
    if tech_errors:
        return "REJECT_TEKNIS", " | ".join(tech_errors)

    n_gt_3g = int(np.sum(amag > 3.0 * STANDARD_GRAVITY))
    amag_max = float(np.max(amag))
    gmag_mean = float(np.mean(gmag))
    gmag_max = float(np.max(gmag))

    # Kasus khusus: osilasi pitch/vertikal ekstrem 4-9 Hz pada kelas NORMAL
    if expected_scenario == "TIDAK_ADA" and (gy_std > 1.0 or gmag_mean > 1.0):
        reasons = [
            f"Osilasi pitch/vertikal ekstrem (gyro_y_std={gy_std:.2f} rad/s, accel_z_std={az_std:.2f} m/s², "
            f"gyro_mag_mean={gmag_mean:.2f} rad/s, >3G={n_gt_3g} sampel) yang menyimpang jauh dari 31 rekaman NORMAL lainnya."
        ]
        if "UPTIME" in ts_token:
            reasons.append("Jam lokal ESP32 belum diatur (UPTIME fallback).")
        reasons.append("Perlu investigasi apakah akibat jalan sangat rusak/berbatu atau dudukan sensor longgar sebelum masuk dataset final.")
        return "HOLD", " ".join(reasons)

    # Pemeriksaan konsistensi pola sinyal terhadap label
    notes: list[str] = []
    status = "PASS_KANDIDAT"

    if expected_scenario == "TIDAK_ADA":
        if amag_max >= 50.0 or n_gt_3g >= 2:
            status = "REVIEW"
            notes.append(f"Terdapat lonjakan benturan kuat ({n_gt_3g} sampel >3G, max={amag_max:.2f} m/s²), kemungkinan polisi tidur/lubang.")
        elif n_gt_3g >= 1 or gmag_max > 3.5:
            status = "REVIEW"
            notes.append(f"Terdapat gangguan sesaat (amag_max={amag_max:.2f} m/s², gmag_max={gmag_max:.2f} rad/s), perlu konfirmasi kondisi jalan.")
        else:
            notes.append("Kualitas teknis baik dan sinyal relatif stabil sesuai pola NORMAL; menunggu metadata sesi/pengendara.")

    elif expected_scenario == "PENGEREMAN":
        ax_ma_min = float(np.min(ax_ma))
        if ax_ma_min > -4.0:
            status = "REVIEW"
            notes.append(f"Perlambatan longitudinal terhalus kurang menonjol (ax_ma_min={ax_ma_min:.2f} m/s²).")
        elif n_gt_3g >= 1 or gmag_max > 3.5:
            status = "REVIEW"
            notes.append(f"Pola pengereman kuat jelas (ax_ma_min={ax_ma_min:.2f} m/s²), namun ada lonjakan tambahan (amag_max={amag_max:.2f} m/s², gmag_max={gmag_max:.2f} rad/s).")
        else:
            notes.append(f"Kualitas teknis baik; pola perlambatan longitudinal jelas (ax_ma_min={ax_ma_min:.2f} m/s²), menunggu konfirmasi metadata kecepatan.")

    elif expected_scenario == "AKSELERASI":
        ax_ma_max = float(np.max(ax_ma))
        if ax_ma_max < 0.5:
            status = "REVIEW"
            notes.append(f"Lonjakan akselerasi maju terhalus lemah (ax_ma_max={ax_ma_max:.2f} m/s²).")
        elif n_gt_3g >= 1 or gmag_max > 3.5:
            status = "REVIEW"
            notes.append(f"Pola akselerasi maju jelas (ax_ma_max={ax_ma_max:.2f} m/s²), disertai {n_gt_3g} sampel >3G (amag_max={amag_max:.2f} m/s²), perlu konfirmasi metadata.")
        else:
            notes.append(f"Kualitas teknis baik; pola akselerasi longitudinal jelas (ax_ma_max={ax_ma_max:.2f} m/s²), menunggu konfirmasi metadata kecepatan.")

    elif expected_scenario == "SUDDEN_LANE_CHANGE":
        legacy_note = ""
        if scenario_csv == "SUDDEN_TURN":
            legacy_note = "Kandidat migrasi nomenklatur: kolom scenario CSV masih tertulis 'SUDDEN_TURN' dari firmware lama, padahal manuver fisik berpola perpindahan jalur (yaw neto=%.1f deg). " % yaw_deg
        if n_gt_3g >= 2 or amag_max > 35.0:
            status = "REVIEW"
            notes.append(legacy_note + f"Terdapat {n_gt_3g} sampel >3G (amag_max={amag_max:.2f} m/s²) di luar manuver lateral, perlu konfirmasi metadata.")
        elif gz_cycles >= 5:
            status = "REVIEW"
            notes.append(legacy_note + f"Terdeteksi {gz_cycles} transisi arah yaw terhalus; perlu konfirmasi apakah hanya satu perpindahan jalur atau ada koreksi ganda.")
        else:
            notes.append(legacy_note + f"Pola rotasi roll/yaw dan percepatan lateral konsisten dengan satu manuver perpindahan jalur; menunggu metadata jalur awal/tujuan.")

    elif expected_scenario == "ZIGZAG":
        if gy_std > 1.5 or az_std > 5.0:
            status = "REVIEW"
            notes.append(f"Pola zigzag jelas ({gz_cycles} transisi arah yaw), namun terkontaminasi getaran pitch/vertikal kuat (gyro_y_std={gy_std:.2f} rad/s, accel_z_std={az_std:.2f} m/s²).")
        elif gy_std > 0.8:
            status = "REVIEW"
            notes.append(f"Pola zigzag jelas ({gz_cycles} transisi arah yaw), disertai peningkatan komponen pitch/getaran (gyro_y_std={gy_std:.2f} rad/s).")
        elif gz_cycles < 3:
            status = "REVIEW"
            notes.append(f"Siklus perubahan arah terdeteksi sedikit ({gz_cycles}), perlu verifikasi pola zigzag.")
        else:
            notes.append(f"Kualitas teknis baik; pola perubahan arah berulang jelas ({gz_cycles} transisi yaw), menunggu konfirmasi metadata.")

    return status, " ".join(notes)


def estimate_event_metadata(
    t: np.ndarray,
    ax_ma: np.ndarray,
    ay_ma: np.ndarray,
    gz_ma: np.ndarray,
    scen: str,
) -> dict[str, str]:
    """Mengestimasi jendela waktu manuver dan arah dari sinyal terhalus (ESTIMASI_SINYAL)."""
    if scen == "TIDAK_ADA":
        return {"event_time": "NONE", "lc_dir": "N/A", "lc_time": "N/A", "lc_obs": "N/A", "zz_pat": "N/A", "zz_obs": "N/A"}

    if scen == "PENGEREMAN":
        base = float(np.median(ax_ma[:min(150, len(ax_ma))]))
        idx = np.where((ax_ma - base) < -1.5)[0]
        if len(idx) == 0:
            idx = np.array([int(np.argmin(ax_ma))])
        return {
            "event_time": f"{t[idx[0]]:.2f}-{t[idx[-1]]:.2f}s (ESTIMASI_SINYAL; puncak {t[np.argmin(ax_ma)]:.2f}s)",
            "lc_dir": "N/A", "lc_time": "N/A", "lc_obs": "N/A", "zz_pat": "N/A", "zz_obs": "N/A",
        }

    if scen == "AKSELERASI":
        base = float(np.median(ax_ma[:min(200, len(ax_ma))]))
        idx = np.where((ax_ma - base) > 1.2)[0]
        if len(idx) == 0:
            idx = np.array([int(np.argmax(ax_ma))])
        return {
            "event_time": f"{t[idx[0]]:.2f}-{t[idx[-1]]:.2f}s (ESTIMASI_SINYAL; puncak {t[np.argmax(ax_ma)]:.2f}s)",
            "lc_dir": "N/A", "lc_time": "N/A", "lc_obs": "N/A", "zz_pat": "N/A", "zz_obs": "N/A",
        }

    if scen == "SUDDEN_LANE_CHANGE":
        peak_i = int(np.argmax(np.abs(gz_ma)))
        ay_base = float(np.median(ay_ma[:min(150, len(ay_ma))]))
        active = (np.abs(gz_ma) > 0.15) | (np.abs(ay_ma - ay_base) > 0.65)
        left, gap = peak_i, 0
        while left > 0:
            left -= 1
            if active[left]:
                gap = 0
            else:
                gap += 1
                if gap > 15:
                    left += gap
                    break
        right, gap = peak_i, 0
        while right < len(t) - 1:
            right += 1
            if active[right]:
                gap = 0
            else:
                gap += 1
                if gap > 15:
                    right -= gap
                    break
        main_gz_peak = float(gz_ma[peak_i])
        direction = "KIRI_LALU_LURUS (ESTIMASI_GYRO_Z+)" if main_gz_peak > 0 else "KANAN_LALU_LURUS (ESTIMASI_GYRO_Z-)"
        win_str = f"{t[left]:.2f}-{t[right]:.2f}s (ESTIMASI_SINYAL)"
        return {
            "event_time": win_str,
            "lc_dir": direction,
            "lc_time": win_str,
            "lc_obs": f"Satu manuver S-curve lateral (puncak gz_utama={main_gz_peak:+.2f} rad/s)",
            "zz_pat": "N/A", "zz_obs": "N/A",
        }

    if scen == "ZIGZAG":
        ay_base = float(np.median(ay_ma[:min(75, len(ay_ma))]))
        idx = np.where((np.abs(gz_ma) > 0.20) | (np.abs(ay_ma - ay_base) > 0.65))[0]
        win_str = f"{t[idx[0]]:.2f}-{t[idx[-1]]:.2f}s (ESTIMASI_SINYAL)" if len(idx) else "NOT_RECORDED"
        first_val = next((v for v in gz_ma[idx] if abs(v) >= 0.25), 0.0) if len(idx) else 0.0
        pat = "KIRI-KANAN_BERGANTIAN (ESTIMASI_SINYAL)" if first_val > 0 else "KANAN-KIRI_BERGANTIAN (ESTIMASI_SINYAL)"
        return {
            "event_time": win_str,
            "lc_dir": "N/A", "lc_time": "N/A", "lc_obs": "N/A",
            "zz_pat": pat,
            "zz_obs": "Osilasi roll/yaw dan percepatan lateral berulang terdeteksi di grafik sinyal",
        }

    return {"event_time": "NOT_RECORDED", "lc_dir": "N/A", "lc_time": "N/A", "lc_obs": "N/A", "zz_pat": "N/A", "zz_obs": "N/A"}


def plot_single_record(df: pd.DataFrame, record_meta: dict, out_path: Path) -> None:
    """Membuat grafik 4-panel (Accel XYZ, Gyro XYZ cal, Accel Mag, Gyro Mag) beserta moving average."""
    t_s = df["elapsed_ms"].to_numpy(dtype=float) / 1000.0
    ax, ay, az = df["accel_x_mps2"].to_numpy(), df["accel_y_mps2"].to_numpy(), df["accel_z_mps2"].to_numpy()
    gx, gy, gz = df["gyro_x_cal_rads"].to_numpy(), df["gyro_y_cal_rads"].to_numpy(), df["gyro_z_cal_rads"].to_numpy()
    amag = np.sqrt(ax ** 2 + ay ** 2 + az ** 2)
    gmag = np.sqrt(gx ** 2 + gy ** 2 + gz ** 2)

    fig, axes = plt.subplots(4, 1, figsize=(12, 10), sharex=True)
    fig.suptitle(
        f"{record_meta['filename']}\n"
        f"Skenario Folder: {record_meta['expected_scenario']} | CSV: {record_meta['csv_label']}/{record_meta['csv_scenario']} | Status: {record_meta['audit_status']}",
        fontsize=10,
        fontweight="bold",
    )

    # Panel 1: Accelerometer XYZ
    axes[0].plot(t_s, ax, alpha=0.35, lw=0.8, color="#d62728")
    axes[0].plot(t_s, ay, alpha=0.35, lw=0.8, color="#2ca02c")
    axes[0].plot(t_s, az, alpha=0.35, lw=0.8, color="#1f77b4")
    axes[0].plot(t_s, moving_average(ax), lw=1.6, color="#d62728", label="Accel X (MA 25 / 0.5s)")
    axes[0].plot(t_s, moving_average(ay), lw=1.6, color="#2ca02c", label="Accel Y (MA 25 / 0.5s)")
    axes[0].plot(t_s, moving_average(az), lw=1.6, color="#1f77b4", label="Accel Z (MA 25 / 0.5s)")
    axes[0].set_ylabel("Accel (m/s²)")
    axes[0].legend(loc="upper right", ncol=3, fontsize=8)
    axes[0].grid(True, alpha=0.3)

    # Panel 2: Gyroscope XYZ (Calibrated)
    axes[1].plot(t_s, gx, alpha=0.35, lw=0.8, color="#9467bd")
    axes[1].plot(t_s, gy, alpha=0.35, lw=0.8, color="#ff7f0e")
    axes[1].plot(t_s, gz, alpha=0.35, lw=0.8, color="#17becf")
    axes[1].plot(t_s, moving_average(gx), lw=1.6, color="#9467bd", label="Gyro X cal (MA 25 / 0.5s)")
    axes[1].plot(t_s, moving_average(gy), lw=1.6, color="#ff7f0e", label="Gyro Y cal (MA 25 / 0.5s)")
    axes[1].plot(t_s, moving_average(gz), lw=1.6, color="#17becf", label="Gyro Z cal (MA 25 / 0.5s)")
    axes[1].set_ylabel("Gyro (rad/s)")
    axes[1].legend(loc="upper right", ncol=3, fontsize=8)
    axes[1].grid(True, alpha=0.3)

    # Panel 3: Accel Magnitude
    axes[2].plot(t_s, amag, alpha=0.45, lw=0.9, color="#444444", label="Magnitudo Accel")
    axes[2].plot(t_s, moving_average(amag), lw=1.8, color="#000000", label="MA 25 sampel (0.5 s)")
    axes[2].axhline(STANDARD_GRAVITY, color="green", ls="--", lw=0.9, label="1G (9.81 m/s²)")
    axes[2].axhline(3.0 * STANDARD_GRAVITY, color="red", ls=":", lw=1.0, label="3G (29.42 m/s²)")
    axes[2].set_ylabel("|Accel| (m/s²)")
    axes[2].legend(loc="upper right", ncol=4, fontsize=8)
    axes[2].grid(True, alpha=0.3)

    # Panel 4: Gyro Magnitude
    axes[3].plot(t_s, gmag, alpha=0.45, lw=0.9, color="#8c564b", label="Magnitudo Gyro")
    axes[3].plot(t_s, moving_average(gmag), lw=1.8, color="#5c2d16", label="MA 25 sampel (0.5 s)")
    axes[3].set_ylabel("|Gyro| (rad/s)")
    axes[3].set_xlabel("Waktu (detik, dari elapsed_ms)")
    axes[3].legend(loc="upper right", ncol=2, fontsize=8)
    axes[3].grid(True, alpha=0.3)

    fig.tight_layout(rect=[0, 0, 1, 0.96])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=130)
    plt.close(fig)


def plot_class_overlays(
    scenario_dfs: dict[str, list[tuple[str, pd.DataFrame]]],
    viz_dir: Path,
) -> None:
    """Membuat grafik perbandingan antarrekaman dalam setiap kelas dan antar-kelas."""
    comp_dir = viz_dir / "class_comparison"
    comp_dir.mkdir(parents=True, exist_ok=True)

    # 1. Per-skenario overlay (MA 25 sampel = 0.5 s)
    for scen, items in sorted(scenario_dfs.items()):
        fig, axes = plt.subplots(3, 1, figsize=(13, 9), sharex=True)
        fig.suptitle(
            f"Perbandingan Intra-Kelas: {scen} (n={len(items)} rekaman, Moving Average 25 sampel / 0.50 detik)",
            fontsize=12,
            fontweight="bold",
        )
        for fname, df in items:
            t_s = df["elapsed_ms"].to_numpy(dtype=float) / 1000.0
            ax_ma = moving_average(df["accel_x_mps2"].to_numpy())
            ay_ma = moving_average(df["accel_y_mps2"].to_numpy())
            gz_ma = moving_average(df["gyro_z_cal_rads"].to_numpy())
            is_hold = any(k in fname for k in ("NORMAL_054", "NORMAL_055", "NORMAL_056", "ZIGZAG_003", "NORMAL_043"))
            lw = 1.6 if is_hold else 0.9
            alpha = 0.95 if is_hold else 0.55
            lbl = fname.replace(".csv", "") if is_hold else None
            axes[0].plot(t_s, ax_ma, lw=lw, alpha=alpha, label=lbl)
            axes[1].plot(t_s, ay_ma, lw=lw, alpha=alpha)
            axes[2].plot(t_s, gz_ma, lw=lw, alpha=alpha)

        axes[0].set_ylabel("Accel X MA (m/s²)")
        axes[1].set_ylabel("Accel Y MA (m/s²)")
        axes[2].set_ylabel("Gyro Z MA (rad/s)")
        axes[2].set_xlabel("Waktu (detik)")
        for ax_sub in axes:
            ax_sub.grid(True, alpha=0.3)
        if axes[0].get_legend_handles_labels()[1]:
            axes[0].legend(loc="upper right", fontsize=8)
        fig.tight_layout(rect=[0, 0, 1, 0.96])
        fig.savefig(comp_dir / f"overlay_{scen}.png", dpi=140)
        plt.close(fig)


def plot_cross_class_boxplots(audit_df: pd.DataFrame, viz_dir: Path) -> None:
    """Membuat grafik boxplot perbandingan fitur kunci antar 5 skenario."""
    comp_dir = viz_dir / "class_comparison"
    comp_dir.mkdir(parents=True, exist_ok=True)

    order = ["TIDAK_ADA", "PENGEREMAN", "AKSELERASI", "SUDDEN_LANE_CHANGE", "ZIGZAG"]
    labels_short = ["NORMAL", "PENGEREMAN", "AKSELERASI", "SUDDEN_LANE", "ZIGZAG"]

    metrics = [
        ("ax_ma_min", "Min Accel X MA 0.5s (m/s²) - Deteksi Pengereman"),
        ("ax_ma_max", "Max Accel X MA 0.5s (m/s²) - Deteksi Akselerasi"),
        ("gz_ma_ptp", "Peak-to-Peak Gyro Z MA 0.5s (rad/s) - Manuver Lateral"),
        ("gz_cycles_015", "Jumlah Transisi Arah Gyro Z (>0.15 rad/s) - Lane vs Zigzag"),
        ("gyro_y_std", "Std Dev Gyro Y (rad/s) - Deteksi Osilasi Pitch"),
        ("gyro_mag_mean", "Rata-rata Magnitudo Gyro (rad/s)"),
    ]

    fig, axes = plt.subplots(2, 3, figsize=(16, 9))
    fig.suptitle("Perbandingan Distribusi Fitur Sinyal Antar-Skenario (Seluruh 70 Rekaman)", fontsize=13, fontweight="bold")
    for ax_sub, (col, title) in zip(axes.flat, metrics):
        data = [audit_df.loc[audit_df["expected_scenario"] == s, col].dropna().to_numpy() for s in order]
        ax_sub.boxplot(data, tick_labels=labels_short, showfliers=True)
        ax_sub.set_title(title, fontsize=9.5)
        ax_sub.tick_params(axis="x", rotation=20, labelsize=8)
        ax_sub.grid(True, alpha=0.3)

    fig.tight_layout(rect=[0, 0, 1, 0.95])
    fig.savefig(comp_dir / "cross_class_feature_comparison.png", dpi=150)
    plt.close(fig)


def audit_all(root_dir: Path, output_dir: Path, skip_plots: bool = False) -> None:
    """Menjalankan pipeline audit lengkap dan menulis seluruh keluaran laporan."""
    output_dir.mkdir(parents=True, exist_ok=True)
    viz_dir = output_dir / "07_VISUALIZATIONS"
    if not skip_plots and viz_dir.exists():
        import shutil
        shutil.rmtree(viz_dir)
    viz_dir.mkdir(parents=True, exist_ok=True)

    sources = discover_csv_sources(root_dir, output_dir)
    if not sources:
        print("Tidak ada file CSV ditemukan.")
        return

    hash_map: dict[str, list[str]] = {}
    name_map: dict[str, list[str]] = {}
    for src in sources:
        md5 = hashlib.md5(src.raw_bytes).hexdigest()
        hash_map.setdefault(md5, []).append(src.virtual_path)
        name_map.setdefault(src.filename, []).append(src.virtual_path)

    meta_path = output_dir / "09_METADATA_TEMPLATE.csv"
    existing_meta: dict[str, dict] = {}
    if meta_path.exists():
        try:
            prev_df = pd.read_csv(meta_path, dtype=str).fillna("")
            for _, pr in prev_df.iterrows():
                existing_meta[str(pr["filename"])] = pr.to_dict()
        except Exception:
            existing_meta = {}

    inventory_rows: list[dict] = []
    audit_rows: list[dict] = []
    flagged_rows: list[dict] = []
    metadata_rows: list[dict] = []
    scenario_dfs: dict[str, list[tuple[str, pd.DataFrame]]] = {}

    for idx_rec, src in enumerate(sources, start=1):
        md5 = hashlib.md5(src.raw_bytes).hexdigest()
        is_dup_content = len(hash_map[md5]) > 1
        is_dup_name = len(name_map[src.filename]) > 1
        fn_meta = parse_filename_metadata(src.filename)
        exp_label, exp_scenario = infer_folder_expectation(src.folder_path)

        read_status = "OK"
        tech_errors: list[str] = []
        try:
            df = pd.read_csv(io.BytesIO(src.raw_bytes))
        except Exception as exc:
            read_status = f"READ_ERROR: {exc}"
            tech_errors.append(read_status)
            inventory_rows.append(
                {
                    "filename": src.filename,
                    "source_type": src.source_type,
                    "folder_path": src.folder_path,
                    "virtual_path": src.virtual_path,
                    "size_bytes": src.size_bytes,
                    "md5": md5,
                    "expected_class": exp_label,
                    "expected_scenario": exp_scenario,
                    "csv_label": "UNREADABLE",
                    "csv_scenario": "UNREADABLE",
                    "record_seq": fn_meta["record_seq"],
                    "timestamp_token": fn_meta["timestamp_token"],
                    "sample_count": 0,
                    "duration_ms": 0,
                    "read_status": read_status,
                    "duplicate_content": is_dup_content,
                    "duplicate_filename": is_dup_name,
                }
            )
            continue

        # Validasi skema
        cols_ok = list(df.columns) == EXPECTED_COLUMNS
        if not cols_ok:
            tech_errors.append(f"Skema kolom tidak sesuai: {list(df.columns)}")
        n_rows = len(df)
        if n_rows != TARGET_SAMPLES:
            tech_errors.append(f"Jumlah sampel {n_rows} != {TARGET_SAMPLES}")

        # Konversi numerik & cek NaN/Inf
        missing_count = 0
        inf_count = 0
        non_numeric_count = 0
        for col in NUMERIC_COLUMNS:
            if col in df.columns:
                converted = pd.to_numeric(df[col], errors="coerce")
                non_num = int(converted.isna().sum() - df[col].isna().sum())
                non_numeric_count += max(non_num, 0)
                missing_count += int(converted.isna().sum())
                arr_c = converted.to_numpy(dtype=float)
                inf_count += int(np.isinf(arr_c).sum())
                df[col] = converted

        if missing_count > 0 or inf_count > 0 or non_numeric_count > 0:
            tech_errors.append(f"Nilai invalid: NaN={missing_count}, Inf={inf_count}, NonNumeric={non_numeric_count}")

        # Cek sample_index & timestamp
        idx_ok = list(df["sample_index"]) == list(range(1, n_rows + 1)) if "sample_index" in df.columns else False
        if not idx_ok:
            tech_errors.append("sample_index tidak berurutan 1..N")

        t_ms = df["elapsed_ms"].to_numpy(dtype=float)
        t0 = float(t_ms[0]) if n_rows > 0 else -1.0
        t_end = float(t_ms[-1]) if n_rows > 0 else -1.0
        dt = np.diff(t_ms) if n_rows > 1 else np.array([0.0])
        bad_intervals = int(np.sum(dt != TARGET_INTERVAL_MS))
        dt_mean = float(np.mean(dt))
        dt_min = float(np.min(dt))
        dt_max = float(np.max(dt))
        dup_timestamps = int(len(t_ms) - len(np.unique(t_ms)))

        if t0 != 0 or abs(t_end - TARGET_END_MS) > 25 or bad_intervals > 0:
            tech_errors.append(f"Timestamp anomali: t0={t0}, t_end={t_end}, bad_dt={bad_intervals}")

        csv_label = "|".join(map(str, df["label"].dropna().unique()))
        csv_scenario = "|".join(map(str, df["scenario"].dropna().unique()))

        ax = df["accel_x_mps2"].to_numpy(dtype=float)
        ay = df["accel_y_mps2"].to_numpy(dtype=float)
        az = df["accel_z_mps2"].to_numpy(dtype=float)
        gxr = df["gyro_x_raw_rads"].to_numpy(dtype=float)
        gyr = df["gyro_y_raw_rads"].to_numpy(dtype=float)
        gzr = df["gyro_z_raw_rads"].to_numpy(dtype=float)
        gx = df["gyro_x_cal_rads"].to_numpy(dtype=float)
        gy = df["gyro_y_cal_rads"].to_numpy(dtype=float)
        gz = df["gyro_z_cal_rads"].to_numpy(dtype=float)
        temp = df["temp_C"].to_numpy(dtype=float)
        tvalid = df["temp_valid"].to_numpy(dtype=float)

        amag = np.sqrt(ax ** 2 + ay ** 2 + az ** 2)
        gmag = np.sqrt(gx ** 2 + gy ** 2 + gz ** 2)

        # Zero-all-6 & consecutive identical
        all_zero_rows = int(np.sum((ax == 0) & (ay == 0) & (az == 0) & (gxr == 0) & (gyr == 0) & (gzr == 0)))
        motion_mat = np.column_stack([ax, ay, az, gxr, gyr, gzr])
        consec_identical = int(np.sum(np.all(np.diff(motion_mat, axis=0) == 0, axis=1)))
        if all_zero_rows > 0:
            tech_errors.append(f"Terdapat {all_zero_rows} baris semua kanal nol")

        # Konsistensi kalibrasi gyro
        bx = gxr - gx
        by = gyr - gy
        bz = gzr - gz
        bias_ptp_max = float(max(np.ptp(bx), np.ptp(by), np.ptp(bz)))
        if bias_ptp_max > 1e-3:
            tech_errors.append(f"Bias gyro tidak konstan dalam rekaman (ptp={bias_ptp_max:.5f})")

        # Batas fisik sensor & temperatur
        over_8g = int(np.sum((np.abs(ax) > ACCEL_8G_LIMIT_MPS2) | (np.abs(ay) > ACCEL_8G_LIMIT_MPS2) | (np.abs(az) > ACCEL_8G_LIMIT_MPS2)))
        over_500dps = int(np.sum((np.abs(gxr) > GYRO_500DPS_LIMIT_RADS) | (np.abs(gyr) > GYRO_500DPS_LIMIT_RADS) | (np.abs(gzr) > GYRO_500DPS_LIMIT_RADS)))
        temp_out = int(np.sum((temp < -40.0) | (temp > 85.0) | (tvalid != 1)))
        if over_8g > 0 or over_500dps > 0 or temp_out > 0:
            tech_errors.append(f"Pelanggaran batas sensor: >8G={over_8g}, >500dps={over_500dps}, temp_invalid={temp_out}")

        # Moving average & fitur perilaku
        ax_ma = moving_average(ax)
        ay_ma = moving_average(ay)
        gx_ma = moving_average(gx)
        gz_ma = moving_average(gz)
        gz_cycles = count_hysteresis_cycles(gz_ma, threshold=0.15)
        gx_cycles = count_hysteresis_cycles(gx_ma, threshold=0.15)
        yaw_deg = float(np.degrees(np.sum(gz) * 0.02))

        # Sampel ditandai
        rec_flagged = detect_flagged_samples(df, src.virtual_path, amag, gmag)
        flagged_rows.extend(rec_flagged)

        gy_std = float(np.std(gy, ddof=1))
        az_std = float(np.std(az, ddof=1))
        audit_status, audit_reason = classify_audit_status(
            tech_errors=tech_errors,
            scenario_csv=csv_scenario,
            expected_scenario=exp_scenario,
            amag=amag,
            gmag=gmag,
            ax_ma=ax_ma,
            gz_ma=gz_ma,
            gy_std=gy_std,
            az_std=az_std,
            gz_cycles=gz_cycles,
            yaw_deg=yaw_deg,
            ts_token=fn_meta["timestamp_token"],
        )

        # Estimasi gravitasi terkalibrasi vs tanpa kalibrasi 6-posisi
        mean_vec_norm = float(np.sqrt(np.mean(ax) ** 2 + np.mean(ay) ** 2 + np.mean(az) ** 2))
        uncal_vec_norm = float(
            np.sqrt(
                (np.mean(ax) * REF_ACCEL_SCALE[0] + REF_ACCEL_BIAS[0]) ** 2
                + (np.mean(ay) * REF_ACCEL_SCALE[1] + REF_ACCEL_BIAS[1]) ** 2
                + (np.mean(az) * REF_ACCEL_SCALE[2] + REF_ACCEL_BIAS[2]) ** 2
            )
        )

        inventory_rows.append(
            {
                "filename": src.filename,
                "source_type": src.source_type,
                "folder_path": src.folder_path,
                "virtual_path": src.virtual_path,
                "size_bytes": src.size_bytes,
                "md5": md5,
                "expected_class": exp_label,
                "expected_scenario": exp_scenario,
                "csv_label": csv_label,
                "csv_scenario": csv_scenario,
                "record_seq": fn_meta["record_seq"],
                "timestamp_token": fn_meta["timestamp_token"],
                "sample_count": n_rows,
                "duration_ms": int(t_end),
                "read_status": read_status,
                "duplicate_content": is_dup_content,
                "duplicate_filename": is_dup_name,
            }
        )

        rec_dict: dict = {
            "filename": src.filename,
            "virtual_path": src.virtual_path,
            "expected_class": exp_label,
            "expected_scenario": exp_scenario,
            "csv_label": csv_label,
            "csv_scenario": csv_scenario,
            "timestamp_token": fn_meta["timestamp_token"],
            "sample_count": n_rows,
            "duration_ms": int(t_end),
            "dt_mean_ms": dt_mean,
            "dt_min_ms": dt_min,
            "dt_max_ms": dt_max,
            "bad_intervals": bad_intervals,
            "dup_timestamps": dup_timestamps,
            "missing_values": missing_count + inf_count + non_numeric_count,
            "all_zero_rows": all_zero_rows,
            "consec_identical_all6": consec_identical,
            "temp_min_C": float(np.min(temp)),
            "temp_max_C": float(np.max(temp)),
            "temp_mean_C": float(np.mean(temp)),
            "temp_invalid_count": temp_out,
            "gyro_bias_x_rads": float(np.mean(bx)),
            "gyro_bias_y_rads": float(np.mean(by)),
            "gyro_bias_z_rads": float(np.mean(bz)),
            "gyro_bias_ptp_max": bias_ptp_max,
            "accel_mean_vec_norm": mean_vec_norm,
            "accel_uncal_est_norm": uncal_vec_norm,
            "ax_ma_min": float(np.min(ax_ma)),
            "ax_ma_max": float(np.max(ax_ma)),
            "ay_ma_min": float(np.min(ay_ma)),
            "ay_ma_max": float(np.max(ay_ma)),
            "gz_ma_ptp": float(np.ptp(gz_ma)),
            "gz_cycles_015": gz_cycles,
            "gx_cycles_015": gx_cycles,
            "net_yaw_deg": yaw_deg,
            "n_samples_gt_2g": int(np.sum(amag > 2.0 * STANDARD_GRAVITY)),
            "n_samples_gt_3g": int(np.sum(amag > 3.0 * STANDARD_GRAVITY)),
            "n_samples_gt_4g": int(np.sum(amag > 4.0 * STANDARD_GRAVITY)),
            "anomaly_sample_count": len(rec_flagged),
            "audit_status": audit_status,
            "audit_reason": audit_reason,
        }
        rec_dict.update(compute_axis_stats(ax, "accel_x"))
        rec_dict.update(compute_axis_stats(ay, "accel_y"))
        rec_dict.update(compute_axis_stats(az, "accel_z"))
        rec_dict.update(compute_axis_stats(amag, "accel_mag"))
        rec_dict.update(compute_axis_stats(gx, "gyro_x"))
        rec_dict.update(compute_axis_stats(gy, "gyro_y"))
        rec_dict.update(compute_axis_stats(gz, "gyro_z"))
        rec_dict.update(compute_axis_stats(gmag, "gyro_mag"))
        audit_rows.append(rec_dict)

        scenario_dfs.setdefault(exp_scenario, []).append((src.filename, df))

        # Template metadata (pertahankan isian yang sudah ada per filename)
        if src.filename in existing_meta:
            meta_row = dict(existing_meta[src.filename])
            meta_row["record_id"] = f"REC_{idx_rec:03d}"
            meta_row["notes"] = f"Status audit: {audit_status}."
        else:
            ev_meta = estimate_event_metadata(t_ms / 1000.0, ax_ma, ay_ma, gz_ma, exp_scenario)
            meta_row = {
                "record_id": f"REC_{idx_rec:03d}",
                "filename": src.filename,
                "rider_id": "RIDER_01",
                "session_id": fn_meta["timestamp_token"][:8] if "_" in fn_meta["timestamp_token"] and not fn_meta["timestamp_token"].startswith("UPTIME") else "UNKNOWN",
                "date": fn_meta["datetime_str"],
                "class_label": exp_label,
                "scenario": exp_scenario,
                "initial_speed_kmh": "N/A (Desain IMU-only)",
                "final_speed_kmh": "N/A (Desain IMU-only)",
                "road_condition": "ASPAL_UMUM_TIDAK_TERCATAT_DETAIL",
                "event_time_estimate": ev_meta["event_time"],
                "sensor_mount_position": "jok_belakang",
                "sensor_orientation": "TERKONFIRMASI (+X depan, +Y kiri, +Z atas)",
                "calibration_id": "UNKNOWN (Terkonfirmasi konsisten dgn NVS ref secara statistik)",
                "power_source": "powerbank_USB",
                "notes": f"Status audit: {audit_status}.",
                "initial_lane": "NOT_RECORDED" if exp_scenario == "SUDDEN_LANE_CHANGE" else "N/A",
                "target_lane": "NOT_RECORDED" if exp_scenario == "SUDDEN_LANE_CHANGE" else "N/A",
                "lane_change_direction": ev_meta["lc_dir"],
                "lane_change_event_time": ev_meta["lc_time"],
                "lane_change_observation": ev_meta["lc_obs"],
                "zigzag_pattern": ev_meta["zz_pat"],
                "approximate_direction_changes": str(gz_cycles) if exp_scenario == "ZIGZAG" else "N/A",
                "maneuver_observation": ev_meta["zz_obs"],
            }
        metadata_rows.append(meta_row)

        if not skip_plots:
            plot_path = viz_dir / "per_record" / exp_scenario / f"{Path(src.filename).stem}.png"
            plot_single_record(df, rec_dict, plot_path)

    inv_df = pd.DataFrame(inventory_rows)
    audit_df = pd.DataFrame(audit_rows)
    flagged_df = pd.DataFrame(flagged_rows)
    meta_df = pd.DataFrame(metadata_rows)

    inv_df.to_csv(output_dir / "01_FILE_INVENTORY.csv", index=False)
    audit_df.to_csv(output_dir / "02_PER_RECORD_AUDIT.csv", index=False)
    flagged_df.to_csv(output_dir / "03_FLAGGED_SAMPLES.csv", index=False)
    meta_df.to_csv(output_dir / "09_METADATA_TEMPLATE.csv", index=False)

    if not skip_plots and len(audit_df) > 0:
        plot_class_overlays(scenario_dfs, viz_dir)
        plot_cross_class_boxplots(audit_df, viz_dir)

    print(f"Audit selesai: {len(inv_df)} file, {len(flagged_df)} sampel ditandai.")
    print("Rekap status audit:")
    print(audit_df.groupby(["expected_scenario", "audit_status"]).size().to_string())


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit dataset IMU ESP32-MPU6050.")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent, help="Folder akar dataset")
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent, help="Folder output 05_AUDIT_REPORT")
    parser.add_argument("--skip-plots", action="store_true", help="Lewati pembuatan grafik PNG")
    args = parser.parse_args()
    audit_all(args.root, args.out, skip_plots=args.skip_plots)


if __name__ == "__main__":
    main()

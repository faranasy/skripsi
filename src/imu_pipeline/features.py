"""Ekstraksi fitur deterministik per segmen dari enam kanal IMU terkalibrasi."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import yaml
from numpy.typing import NDArray

from .dataset import DatasetConfig, DatasetError, SENSOR_COLUMNS

ACCEL_UNIT = "m/s²"
GYRO_UNIT = "rad/s"
CHANNEL_UNITS = dict(zip((*SENSOR_COLUMNS, "accel_mag", "gyro_mag"),
                         (ACCEL_UNIT,) * 3 + (GYRO_UNIT,) * 3 + (ACCEL_UNIT, GYRO_UNIT)))
STATISTICS = (
    "mean", "std", "variance", "rms", "min", "max", "range", "median",
    "iqr", "p05", "p95", "energy", "skewness", "excess_kurtosis",
)
SMOOTHED_STATISTICS = ("mean", "min", "max", "p05", "p95", "range")


@dataclass(frozen=True)
class FeatureSettings:
    window_samples: int
    window_stride_samples: int
    minimum_event_overlap_percent: int
    moving_average_ms: int
    yaw_reversal_threshold_rads: float
    yaw_band_hz: tuple[float, float]

    @classmethod
    def load(cls, path: Path, dataset: DatasetConfig) -> "FeatureSettings":
        with path.open(encoding="utf-8") as stream:
            settings = yaml.safe_load(stream)
        if not isinstance(settings, dict):
            raise DatasetError("Konfigurasi fitur harus berupa pemetaan.")
        integers = {}
        for key in ("window_samples", "window_stride_samples", "minimum_event_overlap_percent",
                    "moving_average_ms"):
            value = settings.get(key)
            if type(value) is not int or value <= 0:
                raise DatasetError(f"{key} harus berupa bilangan bulat positif.")
            integers[key] = value

        size = integers["window_samples"]
        if not 3 <= size <= dataset.samples_per_record:
            raise DatasetError("Ukuran window harus di antara 3 sampel dan panjang rekaman.")
        if integers["window_stride_samples"] > size:
            raise DatasetError("Langkah window tidak boleh melebihi ukuran window.")
        if integers["minimum_event_overlap_percent"] > 100:
            raise DatasetError("Persentase overlap minimal harus berada dalam rentang 1–100.")
        duration = integers["moving_average_ms"]
        if duration % dataset.interval_ms or duration > size * dataset.interval_ms:
            raise DatasetError("Durasi moving average harus kelipatan interval dan muat dalam window.")

        threshold = settings.get("yaw_reversal_threshold_rads")
        if type(threshold) not in (int, float) or not np.isfinite(threshold) or threshold <= 0:
            raise DatasetError("Ambang transisi gyro-z harus positif dan hingga.")
        band = settings.get("yaw_band_hz")
        if (not isinstance(band, list) or len(band) != 2 or
                any(type(value) not in (int, float) for value in band)):
            raise DatasetError("Pita gyro-z harus berisi dua frekuensi numerik.")
        low, high = band
        if not 0 < low < high <= 500 / dataset.interval_ms:
            raise DatasetError("Pita gyro-z harus positif, terurut, dan di bawah atau pada Nyquist.")
        if not any(low <= hz <= high for hz in np.fft.rfftfreq(size, dataset.interval_ms / 1000)):
            raise DatasetError("Pita gyro-z tidak memuat bin FFT untuk panjang window tersebut.")
        return cls(**integers, yaw_reversal_threshold_rads=float(threshold),
                   yaw_band_hz=(float(low), float(high)))


def feature_units() -> dict[str, str]:
    """Definisi kolom terurut yang dipakai ulang saat ekspor dan inference."""
    units = {}
    for channel, unit in CHANNEL_UNITS.items():
        statistic_units = {
            "variance": f"({unit})²",
            "energy": f"({unit})²·s",
            "skewness": "tanpa satuan",
            "excess_kurtosis": "tanpa satuan",
        }
        units.update({f"{channel}_{stat}": statistic_units.get(stat, unit) for stat in STATISTICS})
    units.update({f"accel_x_ma_{stat}": ACCEL_UNIT for stat in SMOOTHED_STATISTICS})
    units.update(accel_sma=ACCEL_UNIT, gyro_sma=GYRO_UNIT,
                 gyro_z_direction_reversals="jumlah", gyro_z_net_yaw="rad",
                 gyro_z_band_energy=f"({GYRO_UNIT})²·s")
    return units


def moving_average(values: NDArray[np.float64], size: int) -> NDArray[np.float64]:
    """Rata-rata terpusat dengan jumlah sampel tersedia di tepi segmen."""
    indices = np.arange(len(values))
    left = np.maximum(0, indices - size // 2)
    right = np.minimum(len(values), indices + (size + 1) // 2)
    sums = np.concatenate(([0.0], np.cumsum(values)))
    return (sums[right] - sums[left]) / (right - left)


def channel_statistics(values: NDArray[np.float64], step: float) -> dict[str, float]:
    low, high = values.min(), values.max()
    mean = low if low == high else np.mean(values)
    variance = np.mean((values - mean) ** 2)
    std = np.sqrt(variance)
    centered = (values - mean) / std if std else np.zeros_like(values)
    p05, q1, median, q3, p95 = np.percentile(values, (5, 25, 50, 75, 95))
    power = np.mean(values**2)
    return {
        "mean": mean, "std": std, "variance": variance, "rms": np.sqrt(power),
        "min": low, "max": high, "range": high - low,
        "median": median, "iqr": q3 - q1, "p05": p05, "p95": p95,
        "energy": power * len(values) * step,
        "skewness": np.mean(centered**3),
        "excess_kurtosis": np.mean(centered**4) - 3 if std else 0.0,
    }


def yaw_reversals(values: NDArray[np.float64], threshold: float) -> int:
    states = np.sign(values[np.abs(values) > threshold])
    return int(np.count_nonzero(np.diff(states)))


def yaw_band_energy(values: NDArray[np.float64], step: float, band: tuple[float, float]) -> float:
    taper = np.hanning(len(values))
    spectrum = np.abs(np.fft.rfft((values - values.mean()) * taper)) ** 2
    stop = -1 if len(values) % 2 == 0 else None
    spectrum[1:stop] *= 2
    bins = np.fft.rfftfreq(len(values), step)
    selected = (band[0] <= bins) & (bins <= band[1])
    return float(spectrum[selected].sum() * step / np.sum(taper**2))


def extract_features(
    sensor: NDArray[np.float64], interval_ms: int, settings: FeatureSettings,
) -> dict[str, float]:
    """Hitung fitur dari segmen IMU tanpa menggunakan label atau metadata."""
    if (sensor.ndim != 2 or sensor.shape[1] != len(SENSOR_COLUMNS) or
            len(sensor) < 3 or not np.isfinite(sensor).all() or interval_ms <= 0):
        raise DatasetError("Ekstraktor memerlukan segmen hingga dengan enam kanal dan sampling reguler.")

    accel, gyro = sensor[:, :3], sensor[:, 3:]
    values = (*sensor.T, np.linalg.norm(accel, axis=1), np.linalg.norm(gyro, axis=1))
    step = interval_ms / 1000
    features = {}
    for channel, signal in zip(CHANNEL_UNITS, values):
        for name, value in channel_statistics(signal, step).items():
            features[f"{channel}_{name}"] = value

    average_samples = settings.moving_average_ms // interval_ms
    accel_x_ma = moving_average(accel[:, 0], average_samples)
    smooth_stats = channel_statistics(accel_x_ma, step)
    features.update({f"accel_x_ma_{name}": smooth_stats[name] for name in SMOOTHED_STATISTICS})

    yaw = gyro[:, 2]
    features.update(
        accel_sma=np.abs(accel).sum(axis=1).mean(),
        gyro_sma=np.abs(gyro).sum(axis=1).mean(),
        gyro_z_direction_reversals=yaw_reversals(moving_average(yaw, average_samples),
                                                settings.yaw_reversal_threshold_rads),
        gyro_z_net_yaw=yaw.sum() * step,
        gyro_z_band_energy=yaw_band_energy(yaw, step, settings.yaw_band_hz),
    )
    if not np.isfinite(list(features.values())).all():
        raise DatasetError("Ekstraksi menghasilkan fitur nonfinite.")
    return {name: float(value) for name, value in features.items()}

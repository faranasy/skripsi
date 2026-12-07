"""Pelabelan window deterministik menggunakan anotasi waktu di manifest."""

import re
from dataclasses import dataclass
from decimal import Decimal

from .dataset import LABELS, Recording
from .features import FeatureSettings

EVENT_INTERVAL = re.compile(r"(\d+(?:\.\d{1,3})?)\s*-\s*(\d+(?:\.\d{1,3})?)\s*s(?:\s*\([^()]*\))?")


@dataclass(frozen=True)
class Window:
    start_index: int
    stop_index: int
    overlap_ms: int | None
    exclusion_reason: str | None


def parse_event_interval(value: str, duration_ms: int) -> tuple[int, int] | None:
    """Baca rentang [awal, akhir) dalam ms tanpa menebak dari sinyal."""
    match = EVENT_INTERVAL.fullmatch(value.strip())
    if match is None:
        return None
    start, end = (int(Decimal(token) * 1000) for token in match.groups())
    return (start, end) if 0 <= start < end <= duration_ms else None


def recording_windows(record: Recording, interval_ms: int, settings: FeatureSettings) -> list[Window]:
    n = len(record.sensor)
    is_risky = record.label == LABELS["BERISIKO"]
    event = parse_event_interval(record.candidate.event_time_estimate, n * interval_ms) if is_risky else None
    width = settings.window_samples
    windows = []
    for start in range(0, n - width + 1, settings.window_stride_samples):
        stop = start + width
        overlap = None
        reason = None
        if event is not None:
            overlap = max(0, min(stop * interval_ms, event[1]) - max(start * interval_ms, event[0]))
            if overlap * 100 < width * interval_ms * settings.minimum_event_overlap_percent:
                reason = "OVERLAP_DI_BAWAH_AMBANG"
        elif is_risky:
            reason = "ESTIMASI_WAKTU_TIDAK_VALID"
        windows.append(Window(start, stop, overlap, reason))
    return windows

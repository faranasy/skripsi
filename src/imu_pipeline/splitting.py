"""Pembagian silang bertingkat dengan rekaman sebagai unit sampling."""

from dataclasses import dataclass

import numpy as np
from sklearn.model_selection import LeaveOneGroupOut, StratifiedGroupKFold

from .dataset import DatasetError
from .training_data import FeatureTable

RecordIds = frozenset[str]


@dataclass(frozen=True)
class Fold:
    training_ids: RecordIds
    testing_ids: RecordIds
    validation: tuple[tuple[RecordIds, RecordIds], ...]


def make_folds(
    table: FeatureTable, outer_splits: int, inner_splits: int, seed: int,
) -> tuple[str, list[Fold]]:
    ids = np.array([row["record_id"] for row in table.metadata])
    riders = np.array([row["rider_id"].strip() for row in table.metadata])
    labels = table.labels
    if len(set(ids)) != len(ids):
        raise DatasetError("Pembagian fold memerlukan tepat satu baris referensi per record_id.")
    known_riders = not any(rider.upper() in {"", "UNKNOWN", "N/A"} for rider in riders)
    use_loso = known_riders and len(set(riders)) >= 3
    outer = LeaveOneGroupOut() if use_loso else StratifiedGroupKFold(outer_splits, shuffle=True, random_state=seed)
    outer_groups = riders if use_loso else ids
    folds = []
    for train, test in outer.split(ids, labels, outer_groups):
        if use_loso:
            inner = LeaveOneGroupOut()
        else:
            inner = StratifiedGroupKFold(inner_splits, shuffle=True, random_state=seed)
        validation = tuple(
            (frozenset(ids[train[fit]]), frozenset(ids[train[validate]]))
            for fit, validate in inner.split(ids[train], labels[train], outer_groups[train])
        )
        folds.append(Fold(frozenset(ids[train]), frozenset(ids[test]), validation))
    return ("LeaveOneGroupOut(rider_id)" if use_loso else "StratifiedGroupKFold(record_id)"), folds

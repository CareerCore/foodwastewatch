"""Purchase planning optimization, service level safety buffer, and order sizing."""

import logging
from typing import Any, Dict, List, Sequence, Tuple, Union

import numpy as np
import pandas as pd
from sklearn.base import clone

from foodwastewatch.config import SERVICE_LEVEL

logger = logging.getLogger(__name__)


def calculate_safety_buffer(
    demand_model: Any,
    X_train_demand: pd.DataFrame,
    y_train_demand: pd.Series,
    demand_cv: List[Tuple[np.ndarray, np.ndarray]],
    service_level: float = SERVICE_LEVEL,
) -> float:
    """Calculate empirical safety buffer from out-of-fold validation errors.

    The buffer represents the target percentile of relative forecast errors:
    (actual - forecast) / max(forecast, 1) evaluated strictly across training CV folds.

    Args:
        demand_model: Final fitted demand pipeline.
        X_train_demand: Training demand features.
        y_train_demand: Training demand targets.
        demand_cv: Time-ordered CV fold index tuples.
        service_level: Target quantile (e.g. 0.90 for 90% service level).

    Returns:
        Safety buffer as a positive float fraction (e.g. 0.277 for +27.7%).
    """
    logger.info(
        "Deriving safety buffer across %d validation folds at %.0f%% service level",
        len(demand_cv),
        service_level * 100,
    )
    relative_errors: List[np.ndarray] = []

    for fold_idx, (fold_train, fold_val) in enumerate(demand_cv):
        fold_model = clone(demand_model).fit(
            X_train_demand.iloc[fold_train],
            y_train_demand.iloc[fold_train],
        )
        fold_forecast = np.maximum(
            fold_model.predict(X_train_demand.iloc[fold_val]), 1.0
        )
        fold_actual = y_train_demand.iloc[fold_val].to_numpy()
        fold_errors = (fold_actual - fold_forecast) / fold_forecast
        relative_errors.append(fold_errors)

    concatenated_errors = np.concatenate(relative_errors)
    buffer = max(0.0, float(np.quantile(concatenated_errors, service_level)))

    logger.info("Empirical safety buffer calculated: +%.1f%%", buffer * 100)
    return buffer


def suggest_purchase_quantity(
    forecast: Union[float, np.ndarray, Sequence[float]],
    buffer: float,
) -> Union[int, np.ndarray]:
    """Calculate suggested purchase quantity applying safety buffer and ceiling.

    Rule: ceil(max(forecast, 1) * (1 + buffer))

    Args:
        forecast: Point forecast or array of point forecasts.
        buffer: Safety buffer proportion (e.g. 0.277).

    Returns:
        Integer purchase quantity or integer array of quantities.
    """
    is_scalar = np.isscalar(forecast)
    arr = np.atleast_1d(np.asarray(forecast, dtype=float))
    adjusted_forecast = np.maximum(arr, 1.0)
    suggested = np.ceil(adjusted_forecast * (1.0 + buffer)).astype(int)

    return int(suggested[0]) if is_scalar else suggested


def evaluate_planning_performance(
    suggested_quantity: Union[np.ndarray, Sequence[int]],
    actual_demand: Union[np.ndarray, Sequence[float]],
) -> Dict[str, float]:
    """Evaluate realized service coverage and inventory surplus on holdout data.

    Args:
        suggested_quantity: Order sizes produced by the planning rule.
        actual_demand: Realized customer demand.

    Returns:
        Dictionary with 'coverage' (share suggested >= actual) and 'average_surplus'.
    """
    sugg = np.asarray(suggested_quantity, dtype=float)
    actual = np.asarray(actual_demand, dtype=float)

    coverage = float((sugg >= actual).mean())
    surplus = float(np.maximum(sugg - actual, 0.0).mean())

    return {
        "coverage": round(coverage, 4),
        "average_surplus": round(surplus, 2),
    }

"""Client fine-tuning layer: Residual demand regression, pre-purchase risk, and waste quantity adaptation.

Enforces strict chronological splitting, expanding-window CV inside adaptation-train,
and unbiased evaluation on held-out client records.
"""

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.metrics import accuracy_score, f1_score, mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from foodwastewatch.config import (
    ACTIVE_CLIENT_PATH,
    ADJUST_COOLDOWN_DAYS,
    ADJUST_MAX_PTS,
    ADJUST_MIN_DAYS,
    ADJUST_STEP_PTS,
    ADJUST_TOLERANCE_PTS,
    ADJUST_WINDOW_DAYS,
    ALLOWED_CLIENT_SERVICE_LEVELS,
    CLIENTS_DATA_DIR,
    CLIENTS_MODELS_DIR,
    DAILY_LOGS_PATH,
    DEFAULT_CLIENT_SERVICE_LEVEL,
    DEMAND_FEATURES,
    FOOD_CATEGORIES,
    LABELS,
    LIVE_DATA_DIR,
    MODELS_DIR,
    PRE_PURCHASE_FEATURES,
    RANDOM_STATE,
)
from foodwastewatch.history import (
    HISTORY_FEATURE_COLUMNS,
    compute_history_features,
    get_history_summary,
)

logger = logging.getLogger(__name__)


def slugify_client_name(name: str) -> str:
    """Convert human client name to a safe filesystem slug."""
    slug = re.sub(r"[^\w\s-]", "", name).strip().lower()
    return re.sub(r"[-\s]+", "_", slug)


def get_client_model_dir(client_slug: str) -> Path:
    """Return the client's model storage directory."""
    path = CLIENTS_MODELS_DIR / client_slug
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_client_data_dir(client_slug: str) -> Path:
    """Return the client's data storage directory."""
    path = CLIENTS_DATA_DIR / client_slug
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_base_models() -> Dict[str, Any]:
    """Load base models from models/ directory."""
    demand_path = MODELS_DIR / "demand_forecaster.joblib"
    risk_path = MODELS_DIR / "pre_purchase_risk_classifier.joblib"
    waste_path = MODELS_DIR / "waste_quantity_pre_purchase.joblib"

    if not (demand_path.exists() and risk_path.exists() and waste_path.exists()):
        raise FileNotFoundError(
            f"Base models not found in {MODELS_DIR}. Ensure base models are present or train them."
        )

    return {
        "demand": joblib.load(demand_path),
        "risk": joblib.load(risk_path),
        "waste": joblib.load(waste_path),
    }


def split_client_chronological(df: pd.DataFrame, train_ratio: float = 0.75) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Split client dataset chronologically by date into adaptation-train and held-out test.

    The last ~25% of unique dates form the held-out test set (typically ~2 weeks for an 8-week dataset).
    """
    sorted_df = df.sort_values(["Date", "Food_Category"], kind="stable").reset_index(drop=True)
    unique_dates = np.array(sorted(sorted_df["Date"].dt.date.unique()))
    n_days = len(unique_dates)
    split_idx = int(np.floor(n_days * train_ratio))
    split_date = unique_dates[split_idx]

    train_df = sorted_df[sorted_df["Date"].dt.date < split_date].copy().reset_index(drop=True)
    test_df = sorted_df[sorted_df["Date"].dt.date >= split_date].copy().reset_index(drop=True)

    logger.info(
        "Client chronological split: %d train days (%d rows), %d test days (%d rows). Split date: %s",
        split_idx,
        len(train_df),
        n_days - split_idx,
        len(test_df),
        split_date,
    )
    return train_df, test_df


def _make_adapter_pipeline(
    numeric_cols: List[str],
    cat_cols: List[str],
    is_classifier: bool = False,
    n_estimators: int = 200,
) -> Pipeline:
    """Construct a clean, robust scikit-learn Pipeline for client adaptation."""
    preprocessor = ColumnTransformer(
        transformers=[
            ("num", SimpleImputer(strategy="median"), numeric_cols),
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), cat_cols),
        ],
        remainder="drop",
    )
    estimator = (
        RandomForestClassifier(
            n_estimators=n_estimators,
            min_samples_leaf=3,
            random_state=RANDOM_STATE,
            class_weight="balanced",
        )
        if is_classifier
        else RandomForestRegressor(
            n_estimators=n_estimators,
            min_samples_leaf=3,
            random_state=RANDOM_STATE,
        )
    )
    return Pipeline(steps=[("preprocessor", preprocessor), ("estimator", estimator)])


def _time_ordered_folds(train_df: pd.DataFrame, n_splits: int = 3) -> List[Tuple[np.ndarray, np.ndarray]]:
    """Generate expanding-window time folds inside adaptation-train."""
    unique_dates = np.array(sorted(train_df["Date"].dt.date.unique()))
    n_days = len(unique_dates)
    if n_days < 6:
        n_splits = 2
    step = n_days // (n_splits + 1)
    folds = []
    for i in range(1, n_splits + 1):
        cutoff_train = step * i
        cutoff_val = step * (i + 1) if i < n_splits else n_days
        train_days = set(unique_dates[:cutoff_train])
        val_days = set(unique_dates[cutoff_train:cutoff_val])
        tr_indices = train_df[train_df["Date"].dt.date.isin(train_days)].index.values
        val_indices = train_df[train_df["Date"].dt.date.isin(val_days)].index.values
        if len(tr_indices) > 0 and len(val_indices) > 0:
            folds.append((tr_indices, val_indices))
    return folds


def get_base_buffer_pct() -> float:
    """Read the base safety buffer percentage strictly from models/manifest.json."""
    manifest_path = MODELS_DIR / "manifest.json"
    if not manifest_path.exists():
        raise RuntimeError(f"Base manifest not found at {manifest_path}")
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    if "safety_buffer_pct" not in manifest:
        raise RuntimeError("manifest.json is missing 'safety_buffer_pct'")
    return float(manifest["safety_buffer_pct"])


def compute_reliability_from_heldout(
    heldout_df: pd.DataFrame,
    train_df: pd.DataFrame,
    service_level: float,
    buffer_pct: float,
    full_df: Optional[pd.DataFrame] = None,
) -> Dict[str, Any]:
    """Single-source calculation of all client reliability metrics from heldout_predictions.csv and train_df."""
    actual_d = heldout_df["actual_demand"].to_numpy(dtype=float)
    tuned_d = heldout_df["tuned_forecast"].to_numpy(dtype=float)
    suggested_arr = heldout_df["suggested_order"].to_numpy(dtype=float)
    actual_w = heldout_df["actual_waste_units"].to_numpy(dtype=float)
    pred_w = np.clip(heldout_df["predicted_waste_units"].to_numpy(dtype=float), 0.0, None)
    actual_r = heldout_df["actual_risk_level"].astype(str).to_numpy()
    pred_r = heldout_df["predicted_risk_level"].astype(str).to_numpy()

    # Naive demand baseline = mean Daily_Demand per (Business_Type, Food_Category) in training part
    has_biz = "Business_Type" in train_df.columns and "Business_Type" in heldout_df.columns
    if has_biz:
        naive_means = train_df.groupby(["Business_Type", "Food_Category"])["Daily_Demand"].mean().to_dict()
        overall_mean = float(train_df["Daily_Demand"].mean())
        naive_preds = np.array([
            naive_means.get((b, c), overall_mean)
            for b, c in zip(heldout_df["Business_Type"], heldout_df["Food_Category"])
        ], dtype=float)
    else:
        naive_means = train_df.groupby(["Food_Category"])["Daily_Demand"].mean().to_dict()
        overall_mean = float(train_df["Daily_Demand"].mean())
        naive_preds = np.array([
            naive_means.get(c, overall_mean) for c in heldout_df["Food_Category"]
        ], dtype=float)

    raw_tuned_mae = float(np.mean(np.abs(actual_d - tuned_d)))
    raw_naive_mae = float(np.mean(np.abs(actual_d - naive_preds)))
    raw_avg_d = float(np.mean(actual_d))

    tuned_mae_demand = round(raw_tuned_mae, 2)
    naive_mae = round(raw_naive_mae, 2)
    avg_demand_val = round(raw_avg_d, 1)
    demand_err_pct = round(100.0 * raw_tuned_mae / raw_avg_d, 1) if raw_avg_d > 0 else 0.0
    demand_acc_pct = round(max(0.0, 100.0 - 100.0 * raw_tuned_mae / raw_avg_d), 1) if raw_avg_d > 0 else 0.0

    # Coverage: suggested_order >= actual_demand
    covered_mask = suggested_arr >= actual_d
    coverage_pct = round(float(np.mean(covered_mask) * 100.0), 1)
    extra_when_covered = suggested_arr[covered_mask] - actual_d[covered_mask]
    avg_extra_units = round(float(np.mean(extra_when_covered)), 1) if len(extra_when_covered) > 0 else 0.0
    extra_pct_of_demand = round(float(avg_extra_units / raw_avg_d * 100.0), 1) if raw_avg_d > 0 else 0.0

    # Waste warning (risk classifier)
    mode_risk_level = str(train_df["Waste_Level"].mode()[0]) if len(train_df) > 0 else "Medium"
    mode_acc_pct = round(float(np.mean(actual_r == mode_risk_level) * 100.0), 1)
    tuned_risk_acc = round(float(np.mean(actual_r == pred_r) * 100.0), 1)
    num_actual_high = int(np.sum(actual_r == "High"))
    num_flagged_high = int(np.sum((pred_r == "High") & (actual_r == "High")))
    num_warned_high = int(np.sum(pred_r == "High"))
    high_recall_pct = round(num_flagged_high / num_actual_high * 100.0, 1) if num_actual_high > 0 else 0.0
    high_precision_pct = round(num_flagged_high / num_warned_high * 100.0, 1) if num_warned_high > 0 else 0.0
    too_few_high = num_actual_high < 20

    # Per food category breakdown
    per_category: List[Dict[str, Any]] = []
    cats_arr = heldout_df["Food_Category"].astype(str).to_numpy()
    for _cat in FOOD_CATEGORIES:
        _mask = cats_arr == _cat
        if _mask.sum() == 0:
            continue
        _act_d = actual_d[_mask]
        _pred_d = tuned_d[_mask]
        _act_w = actual_w[_mask]
        _pred_w = pred_w[_mask]
        _raw_avg_d = float(np.mean(_act_d))
        _raw_d_mae = float(np.mean(np.abs(_act_d - _pred_d)))
        _avg_d = round(_raw_avg_d, 1)
        _d_mae = round(_raw_d_mae, 2)
        _acc = round(max(0.0, 100.0 - 100.0 * _raw_d_mae / _raw_avg_d), 1) if _raw_avg_d > 0 else 0.0
        _avg_w = round(float(np.mean(_act_w)), 1)
        _w_mae = round(float(np.mean(np.abs(_act_w - _pred_w))), 2)
        per_category.append({
            "category": _cat,
            "avg_daily_demand": _avg_d,
            "typical_demand_error": _d_mae,
            "demand_accuracy_pct": _acc,
            "avg_waste_units": _avg_w,
            "typical_waste_error": _w_mae,
        })

    # Waste over time: first 4 weeks vs latest 4 weeks from full_df (change from rounded values)
    has_8_weeks = False
    _first4w_rate = None
    _latest4w_rate = None
    _change_pp = None
    if full_df is not None and not full_df.empty:
        _dates_series = pd.to_datetime(full_df["Date"]).dt.date
        _all_dates = sorted(_dates_series.unique())
        if len(_all_dates) >= 56:
            has_8_weeks = True
            _first28 = set(_all_dates[:28])
            _last28 = set(_all_dates[-28:])
            _df_f4 = full_df[_dates_series.isin(_first28)]
            _df_l4 = full_df[_dates_series.isin(_last28)]
            _pf, _wf = float(_df_f4["Purchase_Quantity"].sum()), float(_df_f4["Waste_Quantity"].sum())
            _pl, _wl = float(_df_l4["Purchase_Quantity"].sum()), float(_df_l4["Waste_Quantity"].sum())
            _first4w_rate = round(_wf / _pf * 100.0, 1) if _pf > 0 else None
            _latest4w_rate = round(_wl / _pl * 100.0, 1) if _pl > 0 else None
            if _first4w_rate is not None and _latest4w_rate is not None:
                _change_pp = round(_latest4w_rate - _first4w_rate, 1)

    return {
        "measured_on_date": datetime.now(timezone.utc).isoformat()[:10],
        "held_out_rows": int(len(heldout_df)),
        "held_out_days": int(pd.to_datetime(heldout_df["Date"]).dt.date.nunique()),
        "service_level_pct": int(round(service_level * 100)),
        "buffer_pct": round(float(buffer_pct), 2),
        "demand": {
            "tuned_mae": tuned_mae_demand,
            "naive_mae": naive_mae,
            "avg_actual_demand": avg_demand_val,
            "demand_err_pct": demand_err_pct,
            "demand_accuracy_pct": demand_acc_pct,
        },
        "coverage": {
            "coverage_pct": coverage_pct,
            "avg_extra_units": avg_extra_units,
            "extra_pct_of_demand": extra_pct_of_demand,
        },
        "waste_warning": {
            "too_few_high_cases": too_few_high,
            "num_actual_high": num_actual_high,
            "num_flagged_high": num_flagged_high,
            "num_warned_high": num_warned_high,
            "high_recall_pct": high_recall_pct,
            "risk_accuracy_pct": tuned_risk_acc,
            "mode_level": mode_risk_level,
            "mode_accuracy_pct": mode_acc_pct,
            "high_precision_pct": high_precision_pct,
        },
        "per_category": per_category,
        "waste_over_time": {
            "has_8_weeks": has_8_weeks,
            "first_4w_waste_rate_pct": _first4w_rate,
            "latest_4w_waste_rate_pct": _latest4w_rate,
            "change_pp": _change_pp,
        },
    }


def _cushion_path(client_slug: str) -> Path:
    return CLIENTS_DATA_DIR / client_slug.strip().lower() / "cushion_adjustments.json"


def get_client_cushion_adjustments(client_slug: str) -> Dict[str, Any]:
    """Load per-category cushion adjustments and history for a client."""
    clean_slug = client_slug.strip().lower()
    default_adj = {cat: 0 for cat in FOOD_CATEGORIES}
    path = _cushion_path(clean_slug)
    if not path.exists():
        return {"adjustments": default_adj, "last_changed": {}, "history": []}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        adj = {cat: int(data.get("adjustments", {}).get(cat, 0)) for cat in FOOD_CATEGORIES}
        return {
            "adjustments": adj,
            "last_changed": data.get("last_changed", {}),
            "history": data.get("history", []),
        }
    except Exception:
        return {"adjustments": default_adj, "last_changed": {}, "history": []}


def reset_client_cushion_adjustments(client_slug: str, reason: str) -> Dict[str, Any]:
    """Reset all per-category cushion adjustments to 0 and record in history."""
    clean_slug = client_slug.strip().lower()
    data = get_client_cushion_adjustments(clean_slug)
    old_adj = data["adjustments"]
    history = data["history"]
    today_str = datetime.now(timezone.utc).isoformat()[:10]
    changed_any = False
    for cat, val in old_adj.items():
        if val != 0:
            history.append({
                "date": today_str,
                "category": cat,
                "old": val,
                "new": 0,
                "reason": reason,
            })
            changed_any = True
    if not changed_any:
        history.append({
            "date": today_str,
            "category": "All",
            "old": 0,
            "new": 0,
            "reason": reason,
        })
    new_data = {
        "adjustments": {cat: 0 for cat in FOOD_CATEGORIES},
        "last_changed": data.get("last_changed", {}),
        "history": history,
    }
    path = _cushion_path(clean_slug)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(new_data, f, indent=2)
    return new_data


def tune_and_evaluate_client(
    client_name: str,
    outlet_format: str,
    clean_df: pd.DataFrame,
    validation_summary: Dict[str, Any],
    service_level: Optional[float] = None,
    save_artifacts: bool = True,
) -> Dict[str, Any]:
    """Execute complete fine-tuning pipeline for one client.

    1. Computes strictly lagged history features.
    2. Chronologically splits ~75% train / ~25% held-out test.
    3. Runs expanding-window CV on adaptation-train for Demand, Risk, and Waste Units.
    4. Evaluates whether tuned layer beats base model on CV. Keeps tuned only if better.
    5. Scores Standard vs Tuned once on held-out test set.
    6. Refits chosen layers on all client data.
    7. Saves artifacts to models/clients/<client_slug>/ and data/clients/<client_slug>/.
    """
    client_slug = slugify_client_name(client_name)
    model_dir = get_client_model_dir(client_slug) if save_artifacts else None
    data_dir = get_client_data_dir(client_slug) if save_artifacts else None

    existing_prof = get_client_profile(client_slug) if save_artifacts else None
    if service_level is None:
        service_level = float(existing_prof.get("service_level", DEFAULT_CLIENT_SERVICE_LEVEL)) if existing_prof else DEFAULT_CLIENT_SERVICE_LEVEL
    service_level = round(float(service_level), 2)
    if service_level not in ALLOWED_CLIENT_SERVICE_LEVELS:
        raise ValueError(f"service_level {service_level} not in allowed {ALLOWED_CLIENT_SERVICE_LEVELS}")

    # 1. Compute strictly lagged history features
    df_with_hist = compute_history_features(clean_df)

    # Save cleaned history for runtime inference
    if save_artifacts and data_dir is not None:
        history_save_path = data_dir / "history.csv"
        df_with_hist.to_csv(history_save_path, index=False)

    # 2. Chronological split
    train_df, test_df = split_client_chronological(df_with_hist, train_ratio=0.75)

    base_models = load_base_models()
    demand_base = base_models["demand"]
    risk_base = base_models["risk"]
    waste_base = base_models["waste"]

    # Precompute base predictions on train and test
    train_demand_base = demand_base.predict(train_df[DEMAND_FEATURES])
    test_demand_base = demand_base.predict(test_df[DEMAND_FEATURES])

    train_risk_probs_base = risk_base.predict_proba(train_df[PRE_PURCHASE_FEATURES])
    test_risk_probs_base = risk_base.predict_proba(test_df[PRE_PURCHASE_FEATURES])
    risk_classes = list(risk_base.classes_)

    train_waste_base = waste_base.predict(train_df[PRE_PURCHASE_FEATURES])
    test_waste_base = waste_base.predict(test_df[PRE_PURCHASE_FEATURES])

    # -------------------------------------------------------------
    # 3. Model 1: Demand Residual Adapter
    # -------------------------------------------------------------
    # Scale adapter hyperparameters based on client data volume
    distinct_days = len(clean_df["Date"].dt.date.unique())
    adapter_n_est = 300 if distinct_days >= 84 else 200
    adapter_splits = 4 if distinct_days >= 84 else 3

    has_multi_format = "Business_Type" in clean_df.columns and clean_df["Business_Type"].nunique() > 1
    resolved_outlet_format = "All formats" if has_multi_format else outlet_format
    base_cat_cols = ["Food_Category", "Promotion"] + (["Business_Type"] if has_multi_format else [])

    # Features for demand adapter: history features + calendar + base forecast
    demand_num_cols = HISTORY_FEATURE_COLUMNS + ["Weekday_Number", "Is_Weekend", "base_forecast"]
    demand_cat_cols = base_cat_cols

    def _prep_demand_adapter_df(d_df: pd.DataFrame, base_pred: np.ndarray) -> pd.DataFrame:
        res = d_df.copy()
        res["base_forecast"] = base_pred
        return res

    train_demand_feat = _prep_demand_adapter_df(train_df, train_demand_base)
    test_demand_feat = _prep_demand_adapter_df(test_df, test_demand_base)
    actual_train_demand = train_df["Daily_Demand"].values
    actual_test_demand = test_df["Daily_Demand"].values

    demand_target_train = actual_train_demand - train_demand_base

    # Expanding window CV on adaptation-train
    folds = _time_ordered_folds(train_df, n_splits=adapter_splits)
    base_demand_cv_maes = []
    tuned_demand_cv_maes = []
    oof_rel_errors: List[float] = []

    for tr_idx, val_idx in folds:
        fold_tr_feat = train_demand_feat.iloc[tr_idx]
        fold_tr_target = demand_target_train[tr_idx]
        fold_val_feat = train_demand_feat.iloc[val_idx]
        fold_val_actual = actual_train_demand[val_idx]
        fold_val_base = train_demand_base[val_idx]

        pipe = _make_adapter_pipeline(demand_num_cols, demand_cat_cols, is_classifier=False, n_estimators=adapter_n_est)
        pipe.fit(fold_tr_feat, fold_tr_target)
        pred_res = pipe.predict(fold_val_feat)
        pred_tuned = np.clip(fold_val_base + pred_res, 0.0, None)

        base_mae = mean_absolute_error(fold_val_actual, fold_val_base)
        tuned_mae = mean_absolute_error(fold_val_actual, pred_tuned)
        base_demand_cv_maes.append(base_mae)
        tuned_demand_cv_maes.append(tuned_mae)

        fold_rel = (fold_val_actual - pred_tuned) / np.maximum(pred_tuned, 1.0)
        oof_rel_errors.extend(fold_rel.tolist())

    avg_base_demand_cv = float(np.mean(base_demand_cv_maes)) if base_demand_cv_maes else 999.0
    avg_tuned_demand_cv = float(np.mean(tuned_demand_cv_maes)) if tuned_demand_cv_maes else 999.0

    # Decision: keep tuned only if tuned CV MAE is strictly lower than base CV MAE
    demand_decision = "tuned" if avg_tuned_demand_cv < avg_base_demand_cv else "base_kept"

    # Per-client buffer from out-of-fold validation errors (never held-out rows)
    base_buffer_pct = get_base_buffer_pct()
    if len(oof_rel_errors) < 100:
        client_buffer_pct = round(base_buffer_pct, 2)
        buffer_source = "base buffer kept: too little data"
    elif demand_decision != "tuned":
        client_buffer_pct = round(base_buffer_pct, 2)
        buffer_source = "base buffer kept: base demand model kept"
    else:
        buf_frac = max(0.0, float(np.quantile(oof_rel_errors, service_level)))
        client_buffer_pct = round(buf_frac * 100.0, 2)
        buffer_source = "client validation folds"

    if save_artifacts and data_dir is not None:
        pd.DataFrame({"relative_error": oof_rel_errors}).to_csv(
            data_dir / "validation_relative_errors.csv", index=False
        )

    # Held-out test evaluation
    demand_adapter_pipe = _make_adapter_pipeline(demand_num_cols, demand_cat_cols, is_classifier=False, n_estimators=adapter_n_est)
    demand_adapter_pipe.fit(train_demand_feat, demand_target_train)
    test_pred_res = demand_adapter_pipe.predict(test_demand_feat)
    test_pred_tuned_demand = np.clip(test_demand_base + test_pred_res, 0.0, None)

    demand_standard_metrics = {
        "mae": round(float(mean_absolute_error(actual_test_demand, test_demand_base)), 3),
        "rmse": round(float(np.sqrt(mean_squared_error(actual_test_demand, test_demand_base))), 3),
        "r2": round(float(r2_score(actual_test_demand, test_demand_base)), 3),
    }
    demand_tuned_metrics = {
        "mae": round(float(mean_absolute_error(actual_test_demand, test_pred_tuned_demand)), 3),
        "rmse": round(float(np.sqrt(mean_squared_error(actual_test_demand, test_pred_tuned_demand))), 3),
        "r2": round(float(r2_score(actual_test_demand, test_pred_tuned_demand)), 3),
    }

    # -------------------------------------------------------------
    # 4. Model 2: Pre-Purchase Risk Classifier Adapter
    # -------------------------------------------------------------
    risk_num_cols = (
        [f"base_prob_{c}" for c in risk_classes]
        + ["Purchase_Quantity", "Shelf_Life_Days", "Weekday_Number", "Is_Weekend"]
        + HISTORY_FEATURE_COLUMNS
    )
    risk_cat_cols = base_cat_cols

    def _prep_risk_adapter_df(r_df: pd.DataFrame, base_probs: np.ndarray) -> pd.DataFrame:
        res = r_df.copy()
        for idx, c in enumerate(risk_classes):
            res[f"base_prob_{c}"] = base_probs[:, idx]
        return res

    train_risk_feat = _prep_risk_adapter_df(train_df, train_risk_probs_base)
    test_risk_feat = _prep_risk_adapter_df(test_df, test_risk_probs_base)
    actual_train_risk = train_df["Waste_Level"].values
    actual_test_risk = test_df["Waste_Level"].values

    base_risk_cv_f1s = []
    tuned_risk_cv_f1s = []

    for tr_idx, val_idx in folds:
        fold_tr_feat = train_risk_feat.iloc[tr_idx]
        fold_tr_target = actual_train_risk[tr_idx]
        fold_val_feat = train_risk_feat.iloc[val_idx]
        fold_val_actual = actual_train_risk[val_idx]
        fold_val_base_probs = train_risk_probs_base[val_idx]
        fold_val_base_preds = np.array(risk_classes)[np.argmax(fold_val_base_probs, axis=1)]

        r_pipe = _make_adapter_pipeline(risk_num_cols, risk_cat_cols, is_classifier=True, n_estimators=adapter_n_est)
        r_pipe.fit(fold_tr_feat, fold_tr_target)
        pred_tuned = r_pipe.predict(fold_val_feat)

        base_f1 = f1_score(fold_val_actual, fold_val_base_preds, average="macro", zero_division=0)
        tuned_f1 = f1_score(fold_val_actual, pred_tuned, average="macro", zero_division=0)
        base_risk_cv_f1s.append(base_f1)
        tuned_risk_cv_f1s.append(tuned_f1)

    avg_base_risk_cv = float(np.mean(base_risk_cv_f1s)) if base_risk_cv_f1s else 0.0
    avg_tuned_risk_cv = float(np.mean(tuned_risk_cv_f1s)) if tuned_risk_cv_f1s else 0.0

    risk_decision = "tuned" if avg_tuned_risk_cv > avg_base_risk_cv else "base_kept"

    # Held-out test evaluation
    risk_adapter_pipe = _make_adapter_pipeline(risk_num_cols, risk_cat_cols, is_classifier=True, n_estimators=adapter_n_est)
    risk_adapter_pipe.fit(train_risk_feat, actual_train_risk)
    test_pred_tuned_risk = risk_adapter_pipe.predict(test_risk_feat)
    test_pred_tuned_risk_probs = risk_adapter_pipe.predict_proba(test_risk_feat)
    tuned_risk_classes = list(risk_adapter_pipe.classes_)
    test_pred_base_risk = np.array(risk_classes)[np.argmax(test_risk_probs_base, axis=1)]

    risk_standard_metrics = {
        "accuracy": round(float(accuracy_score(actual_test_risk, test_pred_base_risk)), 3),
        "macro_f1": round(float(f1_score(actual_test_risk, test_pred_base_risk, average="macro", zero_division=0)), 3),
    }
    risk_tuned_metrics = {
        "accuracy": round(float(accuracy_score(actual_test_risk, test_pred_tuned_risk)), 3),
        "macro_f1": round(float(f1_score(actual_test_risk, test_pred_tuned_risk, average="macro", zero_division=0)), 3),
    }

    # -------------------------------------------------------------
    # 5. Model 3: Pre-Purchase Waste Units Adapter
    # -------------------------------------------------------------
    waste_num_cols = (
        ["base_predicted_waste", "Purchase_Quantity", "Shelf_Life_Days", "Weekday_Number", "Is_Weekend"]
        + HISTORY_FEATURE_COLUMNS
    )
    waste_cat_cols = base_cat_cols

    def _prep_waste_adapter_df(w_df: pd.DataFrame, base_pred: np.ndarray) -> pd.DataFrame:
        res = w_df.copy()
        res["base_predicted_waste"] = base_pred
        return res

    train_waste_feat = _prep_waste_adapter_df(train_df, train_waste_base)
    test_waste_feat = _prep_waste_adapter_df(test_df, test_waste_base)
    actual_train_waste = train_df["Waste_Quantity"].values
    actual_test_waste = test_df["Waste_Quantity"].values

    base_waste_cv_maes = []
    tuned_waste_cv_maes = []

    for tr_idx, val_idx in folds:
        fold_tr_feat = train_waste_feat.iloc[tr_idx]
        fold_tr_target = actual_train_waste[tr_idx]
        fold_val_feat = train_waste_feat.iloc[val_idx]
        fold_val_actual = actual_train_waste[val_idx]
        fold_val_base = train_waste_base[val_idx]

        w_pipe = _make_adapter_pipeline(waste_num_cols, waste_cat_cols, is_classifier=False, n_estimators=adapter_n_est)
        w_pipe.fit(fold_tr_feat, fold_tr_target)
        pred_tuned = np.clip(w_pipe.predict(fold_val_feat), 0.0, None)

        base_mae = mean_absolute_error(fold_val_actual, fold_val_base)
        tuned_mae = mean_absolute_error(fold_val_actual, pred_tuned)
        base_waste_cv_maes.append(base_mae)
        tuned_waste_cv_maes.append(tuned_mae)

    avg_base_waste_cv = float(np.mean(base_waste_cv_maes)) if base_waste_cv_maes else 999.0
    avg_tuned_waste_cv = float(np.mean(tuned_waste_cv_maes)) if tuned_waste_cv_maes else 999.0

    waste_decision = "tuned" if avg_tuned_waste_cv < avg_base_waste_cv else "base_kept"

    # Held-out test evaluation
    waste_adapter_pipe = _make_adapter_pipeline(waste_num_cols, waste_cat_cols, is_classifier=False, n_estimators=adapter_n_est)
    waste_adapter_pipe.fit(train_waste_feat, actual_train_waste)
    test_pred_tuned_waste = np.clip(waste_adapter_pipe.predict(test_waste_feat), 0.0, None)

    waste_standard_metrics = {
        "mae": round(float(mean_absolute_error(actual_test_waste, test_waste_base)), 3),
        "rmse": round(float(np.sqrt(mean_squared_error(actual_test_waste, test_waste_base))), 3),
        "r2": round(float(r2_score(actual_test_waste, test_waste_base)), 3),
    }
    waste_tuned_metrics = {
        "mae": round(float(mean_absolute_error(actual_test_waste, test_pred_tuned_waste)), 3),
        "rmse": round(float(np.sqrt(mean_squared_error(actual_test_waste, test_pred_tuned_waste))), 3),
        "r2": round(float(r2_score(actual_test_waste, test_pred_tuned_waste)), 3),
    }

    # -------------------------------------------------------------
    # 6. Refit Chosen Adapters on All Client Data for Production Use
    # -------------------------------------------------------------
    saved_models: List[str] = []
    if save_artifacts and model_dir is not None:
        full_demand_base = demand_base.predict(df_with_hist[DEMAND_FEATURES])
        full_risk_probs_base = risk_base.predict_proba(df_with_hist[PRE_PURCHASE_FEATURES])
        full_waste_base = waste_base.predict(df_with_hist[PRE_PURCHASE_FEATURES])

        if demand_decision == "tuned":
            full_demand_feat = _prep_demand_adapter_df(df_with_hist, full_demand_base)
            full_demand_target = df_with_hist["Daily_Demand"].values - full_demand_base
            final_demand_adapter = _make_adapter_pipeline(demand_num_cols, demand_cat_cols, is_classifier=False, n_estimators=adapter_n_est)
            final_demand_adapter.fit(full_demand_feat, full_demand_target)
            joblib.dump(final_demand_adapter, model_dir / "demand_adapter.joblib", compress=3)
            saved_models.append("demand")
            logger.info("Fitted and saved final demand adapter for client '%s'", client_name)

        if risk_decision == "tuned":
            full_risk_feat = _prep_risk_adapter_df(df_with_hist, full_risk_probs_base)
            full_risk_target = df_with_hist["Waste_Level"].values
            final_risk_adapter = _make_adapter_pipeline(risk_num_cols, risk_cat_cols, is_classifier=True, n_estimators=adapter_n_est)
            final_risk_adapter.fit(full_risk_feat, full_risk_target)
            joblib.dump(final_risk_adapter, model_dir / "risk_adapter.joblib", compress=3)
            saved_models.append("risk")
            logger.info("Fitted and saved final risk adapter for client '%s'", client_name)

        if waste_decision == "tuned":
            full_waste_feat = _prep_waste_adapter_df(df_with_hist, full_waste_base)
            full_waste_target = df_with_hist["Waste_Quantity"].values
            final_waste_adapter = _make_adapter_pipeline(waste_num_cols, waste_cat_cols, is_classifier=False, n_estimators=adapter_n_est)
            final_waste_adapter.fit(full_waste_feat, full_waste_target)
            joblib.dump(final_waste_adapter, model_dir / "waste_adapter.joblib", compress=3)
            saved_models.append("waste")
            logger.info("Fitted and saved final waste quantity adapter for client '%s'", client_name)

    # -------------------------------------------------------------
    # 7. Save heldout_predictions.csv and Compute Reliability Metrics
    # -------------------------------------------------------------
    from foodwastewatch.planning import suggest_purchase_quantity

    chosen_test_demand = test_pred_tuned_demand if demand_decision == "tuned" else test_demand_base
    chosen_test_risk = test_pred_tuned_risk if risk_decision == "tuned" else test_pred_base_risk
    chosen_test_waste = test_pred_tuned_waste if waste_decision == "tuned" else np.clip(test_waste_base, 0.0, None)
    suggested_arr = suggest_purchase_quantity(chosen_test_demand, client_buffer_pct / 100.0)

    heldout_dict: Dict[str, Any] = {
        "Date": pd.to_datetime(test_df["Date"]).dt.strftime("%Y-%m-%d").values,
        "Business_Type": test_df["Business_Type"].values if "Business_Type" in test_df.columns else [resolved_outlet_format] * len(test_df),
        "Food_Category": test_df["Food_Category"].values,
        "actual_demand": test_df["Daily_Demand"].values,
        "base_forecast": np.round(test_demand_base, 4),
        "tuned_forecast": np.round(test_pred_tuned_demand, 4),
        "suggested_order": suggested_arr,
        "actual_waste_units": test_df["Waste_Quantity"].values,
        "predicted_waste_units": np.round(chosen_test_waste, 4),
        "actual_risk_level": test_df["Waste_Level"].values,
        "predicted_risk_level": chosen_test_risk,
    }
    chosen_probs = test_pred_tuned_risk_probs if risk_decision == "tuned" else test_risk_probs_base
    chosen_classes = tuned_risk_classes if risk_decision == "tuned" else risk_classes
    for cls_name in LABELS:
        if cls_name in chosen_classes:
            c_idx = chosen_classes.index(cls_name)
            heldout_dict[f"prob_{cls_name}"] = np.round(chosen_probs[:, c_idx], 4)
        else:
            heldout_dict[f"prob_{cls_name}"] = np.zeros(len(test_df), dtype=float)

    heldout_df = pd.DataFrame(heldout_dict)
    if save_artifacts and data_dir is not None:
        heldout_df.to_csv(data_dir / "heldout_predictions.csv", index=False)

    client_reliability = compute_reliability_from_heldout(
        heldout_df=heldout_df,
        train_df=train_df,
        service_level=service_level,
        buffer_pct=client_buffer_pct,
        full_df=df_with_hist,
    )

    # -------------------------------------------------------------
    # 8. Compile Profile and Metadata
    # -------------------------------------------------------------
    hist_summary = get_history_summary(df_with_hist)
    auto_update = existing_prof.get("auto_update_enabled", False) if existing_prof else False
    upd_history = list(existing_prof.get("update_history", [])) if existing_prof else []

    now_iso = datetime.now(timezone.utc).isoformat()
    if not upd_history:
        upd_history.append({
            "date": now_iso,
            "rows_used": len(df_with_hist),
            "archived_log_rows": 0,
            "demand_accuracy_pct": client_reliability["demand"]["demand_accuracy_pct"],
            "buffer_pct": client_buffer_pct,
            "held_out_metrics": {
                "demand": {"standard": demand_standard_metrics, "tuned": demand_tuned_metrics},
                "risk": {"standard": risk_standard_metrics, "tuned": risk_tuned_metrics},
                "waste": {"standard": waste_standard_metrics, "tuned": waste_tuned_metrics},
            },
        })

    profile = {
        "client_name": client_name,
        "client_slug": client_slug,
        "outlet_format": resolved_outlet_format,
        "adaptation_date": now_iso,
        "auto_update_enabled": auto_update,
        "service_level": service_level,
        "buffer_pct": client_buffer_pct,
        "buffer_source": buffer_source,
        "update_history": upd_history,
        "data_period": {
            "start": hist_summary["earliest_date"],
            "end": hist_summary["latest_date"],
        },
        "total_rows": len(df_with_hist),
        "distinct_days": hist_summary["distinct_days"],
        "held_out_rows": len(test_df),
        "held_out_days": int(test_df["Date"].dt.date.nunique()),
        "derived_labels": validation_summary.get("derived_labels", False),
        "client_reliability": client_reliability,
        "models_adapted": {
            "demand": {
                "decision": demand_decision,
                "reason": "Tuned CV MAE strictly improved over Base" if demand_decision == "tuned" else "Base model kept: tuned did not improve CV",
                "cv_scores": {"base_cv_mae": round(avg_base_demand_cv, 3), "tuned_cv_mae": round(avg_tuned_demand_cv, 3)},
                "held_out_metrics": {"standard": demand_standard_metrics, "tuned": demand_tuned_metrics},
            },
            "risk": {
                "decision": risk_decision,
                "reason": "Tuned CV Macro F1 strictly improved over Base" if risk_decision == "tuned" else "Base model kept: tuned did not improve CV",
                "cv_scores": {"base_cv_macro_f1": round(avg_base_risk_cv, 3), "tuned_cv_macro_f1": round(avg_tuned_risk_cv, 3)},
                "held_out_metrics": {"standard": risk_standard_metrics, "tuned": risk_tuned_metrics},
            },
            "waste": {
                "decision": waste_decision,
                "reason": "Tuned CV MAE strictly improved over Base" if waste_decision == "tuned" else "Base model kept: tuned did not improve CV",
                "cv_scores": {"base_cv_mae": round(avg_base_waste_cv, 3), "tuned_cv_mae": round(avg_tuned_waste_cv, 3)},
                "held_out_metrics": {"standard": waste_standard_metrics, "tuned": waste_tuned_metrics},
            },
        },
    }

    # Save profile
    if save_artifacts and model_dir is not None:
        with open(model_dir / "profile.json", "w", encoding="utf-8") as f:
            json.dump(profile, f, indent=2)
        if not _cushion_path(client_slug).exists():
            reset_client_cushion_adjustments(client_slug, "Initial onboarding")
        logger.info("Completed client onboarding for '%s'. Saved profile and models.", client_name)
    return profile


def get_client_profile(client_slug: str) -> Optional[Dict[str, Any]]:
    """Load a client's profile from disk if it exists."""
    profile_path = CLIENTS_MODELS_DIR / client_slug / "profile.json"
    if not profile_path.exists():
        return None
    with open(profile_path, "r", encoding="utf-8") as f:
        return json.load(f)


def list_onboarded_clients() -> List[Dict[str, Any]]:
    """List all onboarded clients and their summary profiles."""
    if not CLIENTS_MODELS_DIR.exists():
        return []

    clients = []
    for client_dir in CLIENTS_MODELS_DIR.iterdir():
        if client_dir.is_dir():
            profile_path = client_dir / "profile.json"
            if profile_path.exists():
                try:
                    with open(profile_path, "r", encoding="utf-8") as f:
                        prof = json.load(f)
                        slug = prof.get("client_slug", "")
                        new_days, _ = count_new_logged_days(slug)
                        clients.append({
                            "client_name": prof.get("client_name"),
                            "client_slug": slug,
                            "outlet_format": prof.get("outlet_format"),
                            "adaptation_date": prof.get("adaptation_date"),
                            "data_period": prof.get("data_period"),
                            "total_rows": prof.get("total_rows"),
                            "models_tuned": [
                                k for k, v in prof.get("models_adapted", {}).items() if v.get("decision") == "tuned"
                            ],
                            "auto_update_enabled": prof.get("auto_update_enabled", False),
                            "new_logged_days": new_days,
                        })
                except Exception as exc:
                    logger.warning("Failed to read profile at %s: %s", profile_path, exc)
    return sorted(clients, key=lambda c: c.get("client_name", ""))


def get_active_client() -> Optional[Dict[str, Any]]:
    """Return the active client payload {"active_client": slug, "client_name": name} or None."""
    if not ACTIVE_CLIENT_PATH.exists():
        return None
    try:
        with open(ACTIVE_CLIENT_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        slug = data.get("active_client") or data.get("client_slug")
        if not slug:
            return None
        prof = get_client_profile(slug)
        if not prof:
            # Stored active client no longer exists -> treat as none
            return None
        return {
            "active_client": slug,
            "client_slug": slug,
            "client_name": prof.get("client_name", slug),
        }
    except Exception as exc:
        logger.warning("Error reading active client: %s", exc)
        return None


def get_active_client_slug() -> Optional[str]:
    """Retrieve active client slug or None."""
    act = get_active_client()
    return act["active_client"] if act else None


def set_active_client(client_slug: Optional[str]) -> Dict[str, Any]:
    """Set or clear the active client. If client_slug is empty or None, resets to none."""
    ACTIVE_CLIENT_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not client_slug or client_slug.strip().lower() in ("none", "null", "standard", ""):
        payload = {"active_client": None, "client_slug": None, "client_name": None}
        with open(ACTIVE_CLIENT_PATH, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        return payload

    clean_slug = client_slug.strip().lower()
    prof = get_client_profile(clean_slug)
    if not prof:
        raise ValueError(f"Client '{client_slug}' does not exist.")

    payload = {
        "active_client": clean_slug,
        "client_slug": clean_slug,
        "client_name": prof.get("client_name", clean_slug),
    }
    with open(ACTIVE_CLIENT_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    return payload


def delete_client(client_slug: str) -> bool:
    """Delete a client's model artifacts and historical data."""
    import shutil

    clean_slug = client_slug.strip().lower()
    model_dir = CLIENTS_MODELS_DIR / clean_slug
    data_dir = CLIENTS_DATA_DIR / clean_slug

    deleted = False
    if model_dir.exists():
        shutil.rmtree(model_dir)
        deleted = True
    if data_dir.exists():
        shutil.rmtree(data_dir)
        deleted = True

    # If the active client was deleted, clear active client
    active_slug = get_active_client_slug()
    if active_slug == clean_slug:
        set_active_client(None)

    return deleted


def check_client_update_available(client_slug: str) -> Dict[str, Any]:
    """Check monthly refresh criteria: >= 28 days elapsed since last update AND >= 7 new logged days."""
    prof = get_client_profile(client_slug)
    if not prof:
        return {"available": False, "days_elapsed": 0, "new_logged_days": 0}

    adapt_date_str = prof.get("adaptation_date", "")
    days_elapsed = 0
    if adapt_date_str:
        try:
            dt = datetime.fromisoformat(adapt_date_str.replace("Z", "+00:00"))
            days_elapsed = max(0, (datetime.now(timezone.utc) - dt).days)
        except Exception:
            days_elapsed = 0

    new_logged_days, last_date_str = count_new_logged_days(client_slug)
    is_available = (days_elapsed >= 28) and (new_logged_days >= 7)

    return {
        "available": is_available,
        "update_available": is_available,
        "days_elapsed": days_elapsed,
        "new_logged_days": new_logged_days,
        "required_days_elapsed": 28,
        "required_logged_days": 7,
        "last_update_date": adapt_date_str[:10] if adapt_date_str else None,
        "reason": (
            "Monthly refresh criteria met (>=28 days elapsed and >=7 new logged days recorded)."
            if is_available
            else f"Requires >=28 days elapsed (currently {days_elapsed}d) and >=7 new logged days (currently {new_logged_days}d)."
        ),
    }


def count_new_logged_days(client_slug: str) -> Tuple[int, Optional[str]]:
    """Count how many new distinct dates have been logged for this client since last adaptation."""
    prof = get_client_profile(client_slug)
    if not prof:
        return 0, None
    last_date_str = prof.get("data_period", {}).get("end")
    if not last_date_str:
        return 0, None

    if not DAILY_LOGS_PATH.exists():
        return 0, last_date_str

    try:
        logs_df = pd.read_csv(DAILY_LOGS_PATH)
        if logs_df.empty or "Date" not in logs_df.columns:
            return 0, last_date_str
        col = "client_slug" if "client_slug" in logs_df.columns else "Client"
        client_logs = logs_df[logs_df[col].astype(str).str.strip().str.lower() == client_slug.lower()]
        if client_logs.empty:
            return 0, last_date_str

        dates_parsed = pd.to_datetime(client_logs["Date"], errors="coerce")
        last_dt = pd.to_datetime(last_date_str)
        new_dates = dates_parsed[dates_parsed > last_dt].dt.date.dropna().unique()
        return len(new_dates), last_date_str
    except Exception as exc:
        logger.warning("Error counting new logged days for %s: %s", client_slug, exc)
        return 0, last_date_str


def set_client_auto_update(client_slug: str, enabled: bool) -> bool:
    """Toggle the automatic fine-tuning flag for a client."""
    prof = get_client_profile(client_slug)
    if not prof:
        return False
    prof["auto_update_enabled"] = bool(enabled)
    profile_path = CLIENTS_MODELS_DIR / client_slug / "profile.json"
    with open(profile_path, "w", encoding="utf-8") as f:
        json.dump(prof, f, indent=2)
    return True


def update_client_from_logs(client_slug: str) -> Dict[str, Any]:
    """Re-adapt client model layer by incorporating newly logged operational records.

    Merges logged rows into history.csv (deduped by Date, Business_Type, Food_Category; logged rows win),
    archives used logs to data/live/archive/<slug>_<YYYY-MM>.csv, re-adapts with the standard
    validation/CV/feature pipeline, and appends to update_history in profile.json.
    """
    if client_slug == "unassigned":
        raise ValueError("Cannot adapt models for 'unassigned' logs.")

    clean_slug = client_slug.strip().lower()
    prof = get_client_profile(clean_slug)
    if not prof:
        raise ValueError(f"Client '{client_slug}' does not exist.")

    history_path = CLIENTS_DATA_DIR / clean_slug / "history.csv"
    if not history_path.exists():
        raise FileNotFoundError(f"History file not found for client '{clean_slug}'")

    hist_df = pd.read_csv(history_path)
    archived_rows = 0

    # Check for daily logs
    if DAILY_LOGS_PATH.exists():
        logs_df = pd.read_csv(DAILY_LOGS_PATH)
        col = "client_slug" if "client_slug" in logs_df.columns else "Client"
        mask = logs_df[col].astype(str).str.strip().str.lower() == clean_slug
        client_logs = logs_df[mask].copy()

        if not client_logs.empty:
            # Map columns to standard format
            col_map = [
                "Date", "Food_Category", "Purchase_Quantity", "Units_Sold",
                "Waste_Quantity", "Business_Type", "Promotion", "Shelf_Life_Days",
                "Daily_Demand", "Remaining_Stock", "Waste_Reason", "Units_Short",
            ]
            log_standard = client_logs[[c for c in col_map if c in client_logs.columns]].copy()
            combined = pd.concat([hist_df, log_standard], ignore_index=True)
            combined["Date"] = pd.to_datetime(combined["Date"])

            # Deduplicate by Date, Business_Type, Food_Category (logged rows win with keep="last")
            dedup_cols = ["Date", "Food_Category"]
            if "Business_Type" in combined.columns:
                dedup_cols = ["Date", "Business_Type", "Food_Category"]
            combined = combined.drop_duplicates(subset=dedup_cols, keep="last")
            combined = combined.sort_values(dedup_cols).reset_index(drop=True)
            hist_df = combined

            # Archive used logs to data/live/archive/<slug>_<YYYY-MM>.csv
            archive_dir = LIVE_DATA_DIR / "archive"
            archive_dir.mkdir(parents=True, exist_ok=True)
            current_ym = datetime.now(timezone.utc).strftime("%Y-%m")
            archive_path = archive_dir / f"{clean_slug}_{current_ym}.csv"
            if archive_path.exists():
                existing_archive = pd.read_csv(archive_path)
                combined_archive = pd.concat([existing_archive, client_logs], ignore_index=True).drop_duplicates()
                combined_archive.to_csv(archive_path, index=False)
            else:
                client_logs.to_csv(archive_path, index=False)

            # Remove archived rows from daily_logs.csv
            remaining_logs = logs_df[~mask].copy()
            remaining_logs.to_csv(DAILY_LOGS_PATH, index=False)
            archived_rows = len(client_logs)

    from foodwastewatch.onboarding import validate_and_clean_client_data
    clean_df, val_summary = validate_and_clean_client_data(hist_df, default_business_type=prof["outlet_format"])

    new_profile = tune_and_evaluate_client(
        client_name=prof["client_name"],
        outlet_format=prof["outlet_format"],
        clean_df=clean_df,
        validation_summary=val_summary,
        service_level=prof.get("service_level", DEFAULT_CLIENT_SERVICE_LEVEL),
    )

    upd_history = list(prof.get("update_history", []))
    entry = {
        "date": datetime.now(timezone.utc).isoformat(),
        "rows_used": len(clean_df),
        "archived_log_rows": archived_rows,
        "demand_accuracy_pct": new_profile["client_reliability"]["demand"]["demand_accuracy_pct"],
        "buffer_pct": new_profile["buffer_pct"],
        "held_out_metrics": {
            "demand": new_profile["models_adapted"]["demand"]["held_out_metrics"],
            "risk": new_profile["models_adapted"]["risk"]["held_out_metrics"],
            "waste": new_profile["models_adapted"]["waste"]["held_out_metrics"],
        },
    }
    upd_history.append(entry)
    new_profile["update_history"] = upd_history
    new_profile["auto_update_enabled"] = prof.get("auto_update_enabled", False)

    profile_path = CLIENTS_MODELS_DIR / clean_slug / "profile.json"
    with open(profile_path, "w", encoding="utf-8") as f:
        json.dump(new_profile, f, indent=2)

    reset_client_cushion_adjustments(clean_slug, "Monthly refresh recalculated buffer — adjustments reset to 0")

    return new_profile


def compute_client_insights(client_slug: str) -> Dict[str, Any]:
    """Compute client-specific insights strictly from client history and logs (not 2025 baseline).

    Returns:
    - category_waste_rates: list of {category, waste_rate_pct, total_purchased, total_wasted}
    - format_waste_rates: list of {business_type, waste_rate_pct, total_purchased, total_wasted}
    - weekday_demand: list of {weekday, day_number, avg_demand}
    - weekly_trend: list of {week_start, week_label, waste_rate_pct, total_purchased, total_wasted, total_demand}
    - summary: client_name, overall_waste_rate_pct, total_records, distinct_days, date_range
    """
    clean_slug = client_slug.strip().lower()
    prof = get_client_profile(clean_slug)
    if not prof:
        raise ValueError(f"Client '{client_slug}' does not exist.")

    history_path = CLIENTS_DATA_DIR / clean_slug / "history.csv"
    if not history_path.exists():
        raise FileNotFoundError(f"History file not found for client '{clean_slug}'")

    df = pd.read_csv(history_path)
    df["Date"] = pd.to_datetime(df["Date"])

    # Include live daily logs if available
    if DAILY_LOGS_PATH.exists():
        try:
            logs_df = pd.read_csv(DAILY_LOGS_PATH)
            col = "client_slug" if "client_slug" in logs_df.columns else "Client"
            c_logs = logs_df[logs_df[col].astype(str).str.strip().str.lower() == clean_slug].copy()
            if not c_logs.empty:
                c_logs["Date"] = pd.to_datetime(c_logs["Date"])
                df = pd.concat([df, c_logs], ignore_index=True)
                dedup = (
                    ["Date", "Business_Type", "Food_Category"]
                    if "Business_Type" in df.columns
                    else ["Date", "Food_Category"]
                )
                df = df.drop_duplicates(subset=dedup, keep="last")
        except Exception:
            pass

    df["Purchase_Quantity"] = pd.to_numeric(df["Purchase_Quantity"], errors="coerce").fillna(0)
    df["Units_Sold"] = pd.to_numeric(df["Units_Sold"], errors="coerce").fillna(0)
    df["Waste_Quantity"] = pd.to_numeric(df["Waste_Quantity"], errors="coerce").fillna(0)
    demand_col = "Daily_Demand" if "Daily_Demand" in df.columns else "Units_Sold"
    df["Daily_Demand"] = pd.to_numeric(df[demand_col], errors="coerce").fillna(df["Units_Sold"])

    tot_p = float(df["Purchase_Quantity"].sum())
    tot_w = float(df["Waste_Quantity"].sum())
    overall_waste_pct = round((tot_w / tot_p * 100), 1) if tot_p > 0 else 0.0

    # 1. By Food Category
    cat_rates = []
    for cat, grp in df.groupby("Food_Category", sort=True):
        cp = grp["Purchase_Quantity"].sum()
        cw = grp["Waste_Quantity"].sum()
        crate = round((cw / cp * 100), 1) if cp > 0 else 0.0
        cat_rates.append({
            "category": str(cat),
            "waste_rate_pct": crate,
            "total_purchased": int(cp),
            "total_wasted": int(cw),
        })

    # 2. By Outlet Format (Business_Type)
    format_rates = []
    if "Business_Type" in df.columns:
        for b_type, grp in df.groupby("Business_Type", sort=True):
            bp = grp["Purchase_Quantity"].sum()
            bw = grp["Waste_Quantity"].sum()
            brate = round((bw / bp * 100), 1) if bp > 0 else 0.0
            format_rates.append({
                "business_type": str(b_type),
                "waste_rate_pct": brate,
                "total_purchased": int(bp),
                "total_wasted": int(bw),
            })

    # 3. Weekday Demand
    df["_weekday_idx"] = df["Date"].dt.day_of_week
    weekday_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    weekday_demand = []
    for w_idx in range(7):
        w_grp = df[df["_weekday_idx"] == w_idx]
        avg_d = round(float(w_grp["Daily_Demand"].mean()), 1) if not w_grp.empty else 0.0
        weekday_demand.append({
            "weekday": weekday_names[w_idx],
            "day_number": w_idx,
            "avg_demand": avg_d,
        })

    # 4. Weekly Trend (up to 12 weeks)
    weekly_trend = []
    df["_week"] = df["Date"].dt.to_period("W").dt.start_time
    for w_start, grp in df.groupby("_week", sort=True):
        p = grp["Purchase_Quantity"].sum()
        w = grp["Waste_Quantity"].sum()
        rate = round((w / p * 100), 1) if p > 0 else 0.0
        weekly_trend.append({
            "week_start": str(w_start.date()),
            "week_label": f"Wk {w_start.strftime('%b %d')}",
            "waste_rate_pct": rate,
            "total_purchased": int(p),
            "total_wasted": int(w),
            "total_demand": int(grp["Daily_Demand"].sum()),
        })

    unique_dates = df["Date"].dt.date.unique()
    summary_obj = {
        "client_slug": clean_slug,
        "client_name": prof.get("client_name", clean_slug),
        "overall_waste_rate_pct": overall_waste_pct,
        "total_records": len(df),
        "distinct_days": len(unique_dates),
        "date_range": {
            "start": str(unique_dates.min()) if len(unique_dates) else "",
            "end": str(unique_dates.max()) if len(unique_dates) else "",
        },
    }
    return {
        "client_slug": clean_slug,
        "client_name": prof.get("client_name", clean_slug),
        "overall_waste_rate_pct": overall_waste_pct,
        "total_records": len(df),
        "distinct_days": len(unique_dates),
        "date_range": {
            "start": str(unique_dates.min()) if len(unique_dates) else "",
            "end": str(unique_dates.max()) if len(unique_dates) else "",
        },
        "summary": summary_obj,
        "category_waste_rates": cat_rates,
        "format_waste_rates": format_rates,
        "weekday_demand": weekday_demand,
        "weekly_trend": weekly_trend[-12:],
    }

    return new_profile


def compute_client_outlet_summary(client_slug: str) -> Dict[str, Any]:
    """Compute live operational summary facts for a client from stored history + daily logs."""
    prof = get_client_profile(client_slug)
    if not prof:
        raise ValueError(f"Client '{client_slug}' does not exist.")

    history_path = CLIENTS_DATA_DIR / client_slug / "history.csv"
    if not history_path.exists():
        raise FileNotFoundError(f"History file not found for client '{client_slug}'")

    df = pd.read_csv(history_path)
    df["Date"] = pd.to_datetime(df["Date"])

    # Append any logs for this client
    if DAILY_LOGS_PATH.exists():
        logs_df = pd.read_csv(DAILY_LOGS_PATH)
        col = "client_slug" if "client_slug" in logs_df.columns else "Client"
        c_logs = logs_df[logs_df[col].astype(str).str.strip().str.lower() == client_slug.lower()].copy()
        if not c_logs.empty:
            c_logs["Date"] = pd.to_datetime(c_logs["Date"])
            df = pd.concat([df, c_logs], ignore_index=True)
            dedup_cols = ["Date", "Business_Type", "Food_Category"] if "Business_Type" in df.columns else ["Date", "Food_Category"]
            df = df.drop_duplicates(subset=dedup_cols, keep="last")

    df["Purchase_Quantity"] = pd.to_numeric(df["Purchase_Quantity"], errors="coerce").fillna(0)
    df["Units_Sold"] = pd.to_numeric(df["Units_Sold"], errors="coerce").fillna(0)
    df["Waste_Quantity"] = pd.to_numeric(df["Waste_Quantity"], errors="coerce").fillna(0)
    df = df.sort_values("Date").reset_index(drop=True)

    unique_dates = sorted(df["Date"].dt.date.unique())
    total_days = len(unique_dates)
    total_records = len(df)
    earliest_date = str(unique_dates[0]) if unique_dates else None
    latest_date = str(unique_dates[-1]) if unique_dates else None

    tot_purch = df["Purchase_Quantity"].sum()
    tot_sold = df["Units_Sold"].sum()
    tot_waste = df["Waste_Quantity"].sum()

    avg_waste_rate = (tot_waste / tot_purch * 100) if tot_purch > 0 else 0.0
    avg_sell_through = (tot_sold / tot_purch * 100) if tot_purch > 0 else 0.0

    # 14 days comparison
    last_14d_rate = 0.0
    prev_14d_rate = 0.0
    last_14d_sold = 0
    prev_14d_sold = 0

    if total_days >= 14:
        last_14_dates = set(unique_dates[-14:])
        df_last14 = df[df["Date"].dt.date.isin(last_14_dates)]
        p14 = df_last14["Purchase_Quantity"].sum()
        w14 = df_last14["Waste_Quantity"].sum()
        s14 = df_last14["Units_Sold"].sum()
        last_14d_rate = (w14 / p14 * 100) if p14 > 0 else 0.0
        last_14d_sold = int(s14)

        if total_days >= 28:
            prev_14_dates = set(unique_dates[-28:-14])
        else:
            prev_14_dates = set(unique_dates[:-14])

        if prev_14_dates:
            df_prev14 = df[df["Date"].dt.date.isin(prev_14_dates)]
            p_prev = df_prev14["Purchase_Quantity"].sum()
            w_prev = df_prev14["Waste_Quantity"].sum()
            s_prev = df_prev14["Units_Sold"].sum()
            prev_14d_rate = (w_prev / p_prev * 100) if p_prev > 0 else 0.0
            prev_14d_sold = int(s_prev)

    waste_rate_change_pts = round(round(last_14d_rate, 1) - round(prev_14d_rate, 1), 1)
    sold_units_change_pct = (
        round(((last_14d_sold - prev_14d_sold) / prev_14d_sold * 100), 1)
        if prev_14d_sold > 0 else 0.0
    )

    # Top waste category
    cat_waste = df.groupby("Food_Category")["Waste_Quantity"].sum()
    top_cat = str(cat_waste.idxmax()) if not cat_waste.empty else "N/A"

    # Weekly waste rate trend (buckets of 7 days)
    weekly_trend = []
    if total_days > 0:
        df["_week"] = df["Date"].dt.to_period("W").dt.start_time
        for w_start, grp in df.groupby("_week", sort=True):
            p = grp["Purchase_Quantity"].sum()
            w = grp["Waste_Quantity"].sum()
            rate = round((w / p * 100), 1) if p > 0 else 0.0
            weekly_trend.append({
                "week_start": str(w_start.date()),
                "week_label": f"Wk {w_start.strftime('%b %d')}",
                "waste_rate_pct": rate,
                "total_purchased": int(p),
                "total_wasted": int(w),
            })

    new_logged_days, last_update_str = count_new_logged_days(client_slug)

    # Accuracy numbers strictly from profile.json
    held_out_metrics = prof.get("models_adapted", {})
    measured_date = prof.get("adaptation_date", "")[:10]
    held_out_rows = prof.get("held_out_rows", 0)

    return {
        "client_slug": client_slug,
        "client_name": prof.get("client_name", client_slug),
        "outlet_format": prof.get("outlet_format", "Restaurant"),
        "total_days": total_days,
        "total_records": total_records,
        "latest_record_date": latest_date,
        "earliest_record_date": earliest_date,
        "average_waste_rate_pct": round(avg_waste_rate, 1),
        "average_sell_through_pct": round(avg_sell_through, 1),
        "last_14d_waste_rate_pct": round(last_14d_rate, 1),
        "prev_14d_waste_rate_pct": round(prev_14d_rate, 1),
        "last_14d_units_sold": last_14d_sold,
        "prev_14d_units_sold": prev_14d_sold,
        "waste_rate_change_pts": waste_rate_change_pts,
        "sold_units_change_pct": sold_units_change_pct,
        "top_waste_category": top_cat,
        "weekly_waste_trend": weekly_trend[-8:],  # last up to 8 weeks
        "new_logged_days_since_update": new_logged_days,
        "last_updated_date": last_update_str,
        "auto_update_enabled": prof.get("auto_update_enabled", False),
        "held_out_metrics": held_out_metrics,
        "measured_date": measured_date,
        "held_out_rows": held_out_rows,
        "update_history": prof.get("update_history", []),
        "client_reliability": prof.get("client_reliability", {}),
        "service_level": prof.get("service_level", DEFAULT_CLIENT_SERVICE_LEVEL),
        "buffer_pct": prof.get("buffer_pct", get_base_buffer_pct()),
        "buffer_source": prof.get("buffer_source", "client validation folds"),
        "cushion_adjustments": get_client_cushion_adjustments(client_slug),
    }


def apply_client_service_level(client_slug: str, service_level: float) -> Dict[str, Any]:
    """Update a client's service level, recompute buffer from validation_relative_errors.csv,
    re-score coverage in heldout_predictions.csv, update profile.json, and reset cushion adjustments to 0."""
    clean_slug = client_slug.strip().lower()
    sl = round(float(service_level), 2)
    if sl not in ALLOWED_CLIENT_SERVICE_LEVELS:
        raise ValueError(f"Service level {sl} not in allowed {ALLOWED_CLIENT_SERVICE_LEVELS}")

    prof = get_client_profile(clean_slug)
    if not prof:
        raise ValueError(f"Client '{client_slug}' does not exist.")

    data_dir = CLIENTS_DATA_DIR / clean_slug
    val_err_path = data_dir / "validation_relative_errors.csv"
    heldout_path = data_dir / "heldout_predictions.csv"
    history_path = data_dir / "history.csv"
    if not val_err_path.exists() or not heldout_path.exists() or not history_path.exists():
        raise FileNotFoundError(f"Missing validation/heldout/history files for '{clean_slug}'. Re-onboard client first.")

    val_df = pd.read_csv(val_err_path)
    oof_errs = val_df["relative_error"].to_numpy(dtype=float)
    heldout_df = pd.read_csv(heldout_path)
    hist_df = pd.read_csv(history_path)
    hist_df["Date"] = pd.to_datetime(hist_df["Date"])

    demand_decision = prof.get("models_adapted", {}).get("demand", {}).get("decision", "tuned")
    base_buffer_pct = get_base_buffer_pct()
    if len(oof_errs) < 100:
        buffer_pct = round(base_buffer_pct, 2)
        buffer_source = "base buffer kept: too little data"
    elif demand_decision != "tuned":
        buffer_pct = round(base_buffer_pct, 2)
        buffer_source = "base buffer kept: base demand model kept"
    else:
        buffer_pct = round(max(0.0, float(np.quantile(oof_errs, sl))) * 100.0, 2)
        buffer_source = "client validation folds"

    from foodwastewatch.planning import suggest_purchase_quantity

    chosen_forecast = (
        heldout_df["tuned_forecast"].to_numpy(dtype=float)
        if demand_decision == "tuned"
        else heldout_df["base_forecast"].to_numpy(dtype=float)
    )
    heldout_df["suggested_order"] = suggest_purchase_quantity(chosen_forecast, buffer_pct / 100.0)
    heldout_df.to_csv(heldout_path, index=False)

    train_df, _ = split_client_chronological(hist_df, train_ratio=0.75)
    rel = compute_reliability_from_heldout(
        heldout_df=heldout_df,
        train_df=train_df,
        service_level=sl,
        buffer_pct=buffer_pct,
        full_df=hist_df,
    )

    prof["service_level"] = sl
    prof["buffer_pct"] = buffer_pct
    prof["buffer_source"] = buffer_source
    prof["client_reliability"] = rel

    profile_path = CLIENTS_MODELS_DIR / clean_slug / "profile.json"
    with open(profile_path, "w", encoding="utf-8") as f:
        json.dump(prof, f, indent=2)

    reset_client_cushion_adjustments(clean_slug, f"Service level changed to {int(round(sl * 100))}% — adjustments reset to 0")
    return prof


def _load_combined_client_df(client_slug: str) -> pd.DataFrame:
    """Load client history.csv merged with client rows from daily_logs.csv."""
    clean_slug = client_slug.strip().lower()
    history_path = CLIENTS_DATA_DIR / clean_slug / "history.csv"
    if not history_path.exists():
        return pd.DataFrame()
    df = pd.read_csv(history_path)
    df["Date"] = pd.to_datetime(df["Date"])
    if "Units_Short" not in df.columns:
        df["Units_Short"] = 0.0

    if DAILY_LOGS_PATH.exists():
        logs_df = pd.read_csv(DAILY_LOGS_PATH)
        if not logs_df.empty:
            col = "client_slug" if "client_slug" in logs_df.columns else "Client"
            c_logs = logs_df[logs_df[col].astype(str).str.strip().str.lower() == clean_slug].copy()
            if not c_logs.empty:
                c_logs["Date"] = pd.to_datetime(c_logs["Date"])
                if "Units_Short" not in c_logs.columns:
                    c_logs["Units_Short"] = 0.0
                df = pd.concat([df, c_logs], ignore_index=True)
                dedup_cols = ["Date", "Business_Type", "Food_Category"] if "Business_Type" in df.columns else ["Date", "Food_Category"]
                df = df.drop_duplicates(subset=dedup_cols, keep="last")

    df["Purchase_Quantity"] = pd.to_numeric(df["Purchase_Quantity"], errors="coerce").fillna(0.0)
    df["Units_Sold"] = pd.to_numeric(df["Units_Sold"], errors="coerce").fillna(0.0)
    df["Waste_Quantity"] = pd.to_numeric(df["Waste_Quantity"], errors="coerce").fillna(0.0)
    df["Units_Short"] = pd.to_numeric(df["Units_Short"], errors="coerce").fillna(0.0)
    return df.sort_values("Date").reset_index(drop=True)


def evaluate_and_nudge_cushion(client_slug: str) -> List[Dict[str, Any]]:
    """Apply the automatic cushion nudge rule after saving a log day for a client."""
    clean_slug = client_slug.strip().lower()
    if not clean_slug or clean_slug in ("unassigned", "standard", "base", "none"):
        return []
    prof = get_client_profile(clean_slug)
    if not prof:
        return []

    hist_path = CLIENTS_DATA_DIR / clean_slug / "history.csv"
    if not hist_path.exists():
        return []
    base_hist_df = pd.read_csv(hist_path)
    base_hist_df["Purchase_Quantity"] = pd.to_numeric(base_hist_df["Purchase_Quantity"], errors="coerce").fillna(0.0)
    base_hist_df["Waste_Quantity"] = pd.to_numeric(base_hist_df["Waste_Quantity"], errors="coerce").fillna(0.0)

    df = _load_combined_client_df(clean_slug)
    if df.empty:
        return []

    service_level = float(prof.get("service_level", DEFAULT_CLIENT_SERVICE_LEVEL))
    buffer_pct = float(prof.get("buffer_pct", get_base_buffer_pct()))
    target_miss = 1.0 - service_level
    tolerance = ADJUST_TOLERANCE_PTS / 100.0

    anchor_date = df["Date"].max().date()
    win_start = anchor_date - timedelta(days=ADJUST_WINDOW_DAYS - 1)
    win_df = df[df["Date"].dt.date >= win_start].copy()

    cush_data = get_client_cushion_adjustments(clean_slug)
    adjustments = cush_data["adjustments"]
    last_changed = cush_data["last_changed"]
    history = cush_data["history"]
    changes: List[Dict[str, Any]] = []

    for cat in FOOD_CATEGORIES:
        cat_win = win_df[win_df["Food_Category"] == cat]
        if cat_win.empty:
            continue
        by_day = cat_win.groupby(cat_win["Date"].dt.date)["Units_Short"].sum()
        days_logged = int(len(by_day))
        if days_logged < ADJUST_MIN_DAYS:
            continue

        # Cooldown check
        if cat in last_changed and last_changed[cat]:
            try:
                prev_dt = datetime.strptime(str(last_changed[cat])[:10], "%Y-%m-%d").date()
                if (anchor_date - prev_dt).days < ADJUST_COOLDOWN_DAYS:
                    continue
            except Exception:
                pass

        days_short = int((by_day > 0).sum())
        miss_rate = days_short / days_logged
        old_adj = int(adjustments.get(cat, 0))
        new_adj = old_adj
        reason = ""

        if miss_rate > target_miss + tolerance:
            new_adj = min(ADJUST_MAX_PTS, old_adj + ADJUST_STEP_PTS)
            reason = (
                f"Ran short on {days_short} of {days_logged} days "
                f"({miss_rate*100:.1f}% > {target_miss*100:.0f}% + {ADJUST_TOLERANCE_PTS}%)"
            )
        elif miss_rate < target_miss - tolerance:
            win_p = float(cat_win["Purchase_Quantity"].sum())
            win_w = float(cat_win["Waste_Quantity"].sum())
            win_waste_rate = (win_w / win_p) if win_p > 0 else 0.0

            cat_hist = base_hist_df[base_hist_df["Food_Category"] == cat]
            hist_p = float(cat_hist["Purchase_Quantity"].sum())
            hist_w = float(cat_hist["Waste_Quantity"].sum())
            hist_waste_rate = (hist_w / hist_p) if hist_p > 0 else 0.0

            if win_waste_rate > hist_waste_rate:
                min_allowed = max(-ADJUST_MAX_PTS, -int(np.floor(buffer_pct)))
                new_adj = max(min_allowed, old_adj - ADJUST_STEP_PTS)
                reason = (
                    f"Low run-outs ({days_short}/{days_logged} days) and waste rate "
                    f"({win_waste_rate*100:.1f}% > {hist_waste_rate*100:.1f}% baseline)"
                )

        if buffer_pct + new_adj < 0:
            new_adj = -int(np.floor(buffer_pct))

        if new_adj != old_adj:
            adjustments[cat] = new_adj
            last_changed[cat] = str(anchor_date)
            entry = {
                "date": str(anchor_date),
                "category": cat,
                "old": old_adj,
                "new": new_adj,
                "days_short": days_short,
                "days_logged": days_logged,
                "reason": reason,
            }
            history.append(entry)
            changes.append(entry)

    if changes:
        path = _cushion_path(clean_slug)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"adjustments": adjustments, "last_changed": last_changed, "history": history}, f, indent=2)

    return changes


def compute_client_shortfall_report(client_slug: str) -> Dict[str, Any]:
    """Return 14-day per-category shortfall, 28-day summary, and recent cushion adjustments."""
    clean_slug = client_slug.strip().lower()
    prof = get_client_profile(clean_slug)
    if not prof:
        raise ValueError(f"Client '{client_slug}' does not exist.")

    df = _load_combined_client_df(clean_slug)
    buffer_pct = float(prof.get("buffer_pct", get_base_buffer_pct()))
    cush_data = get_client_cushion_adjustments(clean_slug)
    adjustments = cush_data["adjustments"]
    history = cush_data["history"]

    if df.empty:
        return {
            "client_slug": clean_slug,
            "last_14_days": [],
            "last_28_days": {"total_days": 0, "days_ran_short": 0, "units_short": 0, "hide_card": True},
            "recent_adjustments": history[-10:],
        }

    anchor_date = df["Date"].max().date()
    all_days_count = int(df["Date"].dt.date.nunique())

    win14 = df[df["Date"].dt.date >= (anchor_date - timedelta(days=13))]
    win28 = df[df["Date"].dt.date >= (anchor_date - timedelta(days=27))]

    last_14_rows = []
    for cat in FOOD_CATEGORIES:
        cw = win14[win14["Food_Category"] == cat]
        if cw.empty:
            days_logged = 0
            days_short = 0
            u_short = 0
            w_rate = 0.0
        else:
            by_day = cw.groupby(cw["Date"].dt.date)["Units_Short"].sum()
            days_logged = int(len(by_day))
            days_short = int((by_day > 0).sum())
            u_short = int(round(float(cw["Units_Short"].sum())))
            tot_p = float(cw["Purchase_Quantity"].sum())
            tot_w = float(cw["Waste_Quantity"].sum())
            w_rate = round(tot_w / tot_p * 100.0, 1) if tot_p > 0 else 0.0

        adj_pts = int(adjustments.get(cat, 0))
        eff_cushion = round(max(0.0, buffer_pct + adj_pts), 1)
        last_14_rows.append({
            "category": cat,
            "days_logged": days_logged,
            "days_ran_short": days_short,
            "units_short": u_short,
            "waste_rate_pct": w_rate,
            "base_buffer_pct": round(buffer_pct, 1),
            "adjustment_pts": adj_pts,
            "effective_cushion_pct": eff_cushion,
        })

    by_day_28 = win28.groupby(win28["Date"].dt.date)["Units_Short"].sum() if not win28.empty else pd.Series(dtype=float)
    days_short_28 = int((by_day_28 > 0).sum()) if len(by_day_28) > 0 else 0
    units_short_28 = int(round(float(win28["Units_Short"].sum()))) if not win28.empty else 0

    return {
        "client_slug": clean_slug,
        "last_14_days": last_14_rows,
        "last_28_days": {
            "total_days": all_days_count,
            "days_in_window": int(len(by_day_28)),
            "days_ran_short": days_short_28,
            "units_short": units_short_28,
            "hide_card": all_days_count < 7,
        },
        "recent_adjustments": list(reversed(history[-10:])),
    }


def run_history_study(
    csv_path: Path,
    weeks_list: Tuple[int, ...] = (8, 16, 26, 39),
    service_level: float = DEFAULT_CLIENT_SERVICE_LEVEL,
) -> Dict[str, Any]:
    """Dry-run learning curve study: adapt on k most recent weeks before fixed 25% held-out window."""
    from foodwastewatch.onboarding import validate_and_clean_client_data

    raw_df = pd.read_csv(csv_path)
    clean_df, val_summary = validate_and_clean_client_data(raw_df)
    df_with_hist = compute_history_features(clean_df)
    full_train_df, fixed_test_df = split_client_chronological(df_with_hist, train_ratio=0.75)

    train_dates = sorted(full_train_df["Date"].dt.date.unique())
    results = []

    for k in weeks_list:
        n_days = k * 7
        if n_days >= len(train_dates):
            sub_dates = set(train_dates)
        else:
            sub_dates = set(train_dates[-n_days:])
        sub_train_df = full_train_df[full_train_df["Date"].dt.date.isin(sub_dates)].copy().reset_index(drop=True)
        # Re-run adaptation logic on sub_train_df + fixed_test_df without writing artifacts
        sub_combined = pd.concat([sub_train_df, fixed_test_df], ignore_index=True)

        # Temporarily run adaptation on sub_train_df vs fixed_test_df using the exact same pipeline
        base_models = load_base_models()
        demand_base = base_models["demand"]
        risk_base = base_models["risk"]
        waste_base = base_models["waste"]

        tr_d_base = demand_base.predict(sub_train_df[DEMAND_FEATURES])
        te_d_base = demand_base.predict(fixed_test_df[DEMAND_FEATURES])
        tr_r_probs = risk_base.predict_proba(sub_train_df[PRE_PURCHASE_FEATURES])
        te_r_probs = risk_base.predict_proba(fixed_test_df[PRE_PURCHASE_FEATURES])
        r_classes = list(risk_base.classes_)
        tr_w_base = waste_base.predict(sub_train_df[PRE_PURCHASE_FEATURES])
        te_w_base = waste_base.predict(fixed_test_df[PRE_PURCHASE_FEATURES])

        distinct_days = len(sub_train_df["Date"].dt.date.unique()) + len(fixed_test_df["Date"].dt.date.unique())
        n_est = 300 if distinct_days >= 84 else 200
        n_splits = 4 if distinct_days >= 84 else 3
        has_multi = "Business_Type" in sub_combined.columns and sub_combined["Business_Type"].nunique() > 1
        cat_cols = ["Food_Category", "Promotion"] + (["Business_Type"] if has_multi else [])

        # Demand
        d_num = HISTORY_FEATURE_COLUMNS + ["Weekday_Number", "Is_Weekend", "base_forecast"]
        tr_d_feat = sub_train_df.copy(); tr_d_feat["base_forecast"] = tr_d_base
        te_d_feat = fixed_test_df.copy(); te_d_feat["base_forecast"] = te_d_base
        act_tr_d = sub_train_df["Daily_Demand"].values
        d_target = act_tr_d - tr_d_base

        folds = _time_ordered_folds(sub_train_df, n_splits=n_splits)
        b_maes, t_maes, oof_errs = [], [], []
        for tr_i, val_i in folds:
            p = _make_adapter_pipeline(d_num, cat_cols, is_classifier=False, n_estimators=n_est)
            p.fit(tr_d_feat.iloc[tr_i], d_target[tr_i])
            pred_t = np.clip(tr_d_base[val_i] + p.predict(tr_d_feat.iloc[val_i]), 0.0, None)
            b_maes.append(mean_absolute_error(act_tr_d[val_i], tr_d_base[val_i]))
            t_maes.append(mean_absolute_error(act_tr_d[val_i], pred_t))
            oof_errs.extend(((act_tr_d[val_i] - pred_t) / np.maximum(pred_t, 1.0)).tolist())

        d_dec = "tuned" if (t_maes and np.mean(t_maes) < np.mean(b_maes)) else "base_kept"
        d_pipe = _make_adapter_pipeline(d_num, cat_cols, is_classifier=False, n_estimators=n_est)
        d_pipe.fit(tr_d_feat, d_target)
        te_d_tuned = np.clip(te_d_base + d_pipe.predict(te_d_feat), 0.0, None)

        base_buf = get_base_buffer_pct()
        if len(oof_errs) < 100 or d_dec != "tuned":
            buf_pct = round(base_buf, 2)
        else:
            buf_pct = round(max(0.0, float(np.quantile(oof_errs, service_level))) * 100.0, 2)

        # Risk
        r_num = [f"base_prob_{c}" for c in r_classes] + ["Purchase_Quantity", "Shelf_Life_Days", "Weekday_Number", "Is_Weekend"] + HISTORY_FEATURE_COLUMNS
        tr_r_feat = sub_train_df.copy()
        te_r_feat = fixed_test_df.copy()
        for idx_c, c_name in enumerate(r_classes):
            tr_r_feat[f"base_prob_{c_name}"] = tr_r_probs[:, idx_c]
            te_r_feat[f"base_prob_{c_name}"] = te_r_probs[:, idx_c]
        act_tr_r = sub_train_df["Waste_Level"].values
        b_f1s, t_f1s = [], []
        for tr_i, val_i in folds:
            rp = _make_adapter_pipeline(r_num, cat_cols, is_classifier=True, n_estimators=n_est)
            rp.fit(tr_r_feat.iloc[tr_i], act_tr_r[tr_i])
            b_preds = np.array(r_classes)[np.argmax(tr_r_probs[val_i], axis=1)]
            b_f1s.append(f1_score(act_tr_r[val_i], b_preds, average="macro", zero_division=0))
            t_f1s.append(f1_score(act_tr_r[val_i], rp.predict(tr_r_feat.iloc[val_i]), average="macro", zero_division=0))
        r_dec = "tuned" if (t_f1s and np.mean(t_f1s) > np.mean(b_f1s)) else "base_kept"
        r_pipe = _make_adapter_pipeline(r_num, cat_cols, is_classifier=True, n_estimators=n_est)
        r_pipe.fit(tr_r_feat, act_tr_r)
        te_r_tuned = r_pipe.predict(te_r_feat)
        te_r_base = np.array(r_classes)[np.argmax(te_r_probs, axis=1)]

        # Waste
        w_num = ["base_predicted_waste", "Purchase_Quantity", "Shelf_Life_Days", "Weekday_Number", "Is_Weekend"] + HISTORY_FEATURE_COLUMNS
        tr_w_feat = sub_train_df.copy(); tr_w_feat["base_predicted_waste"] = tr_w_base
        te_w_feat = fixed_test_df.copy(); te_w_feat["base_predicted_waste"] = te_w_base
        act_tr_w = sub_train_df["Waste_Quantity"].values
        w_pipe = _make_adapter_pipeline(w_num, cat_cols, is_classifier=False, n_estimators=n_est)
        w_pipe.fit(tr_w_feat, act_tr_w)
        te_w_tuned = np.clip(w_pipe.predict(te_w_feat), 0.0, None)

        from foodwastewatch.planning import suggest_purchase_quantity
        chosen_d = te_d_tuned if d_dec == "tuned" else te_d_base
        chosen_r = te_r_tuned if r_dec == "tuned" else te_r_base
        suggested = suggest_purchase_quantity(chosen_d, buf_pct / 100.0)

        h_df = pd.DataFrame({
            "Date": pd.to_datetime(fixed_test_df["Date"]).dt.strftime("%Y-%m-%d").values,
            "Business_Type": fixed_test_df["Business_Type"].values,
            "Food_Category": fixed_test_df["Food_Category"].values,
            "actual_demand": fixed_test_df["Daily_Demand"].values,
            "base_forecast": te_d_base,
            "tuned_forecast": chosen_d,
            "suggested_order": suggested,
            "actual_waste_units": fixed_test_df["Waste_Quantity"].values,
            "predicted_waste_units": te_w_tuned,
            "actual_risk_level": fixed_test_df["Waste_Level"].values,
            "predicted_risk_level": chosen_r,
        })
        rel = compute_reliability_from_heldout(h_df, sub_train_df, service_level, buf_pct)
        results.append({
            "weeks": k,
            "training_rows": int(len(sub_train_df)),
            "training_days": int(sub_train_df["Date"].dt.date.nunique()),
            "buffer_pct": buf_pct,
            "demand_accuracy_pct": rel["demand"]["demand_accuracy_pct"],
            "typical_demand_error": rel["demand"]["tuned_mae"],
            "naive_error": rel["demand"]["naive_mae"],
            "coverage_pct": rel["coverage"]["coverage_pct"],
            "avg_extra_units": rel["coverage"]["avg_extra_units"],
            "waste_warning_accuracy_pct": rel["waste_warning"]["risk_accuracy_pct"],
            "mode_accuracy_pct": rel["waste_warning"]["mode_accuracy_pct"],
            "high_actual_count": rel["waste_warning"]["num_actual_high"],
            "high_flagged_count": rel["waste_warning"]["num_flagged_high"],
            "high_warned_count": rel["waste_warning"]["num_warned_high"],
            "high_recall_pct": rel["waste_warning"]["high_recall_pct"],
            "high_precision_pct": rel["waste_warning"]["high_precision_pct"],
        })

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_file": str(csv_path.name),
        "service_level_pct": int(round(service_level * 100)),
        "held_out_rows": int(len(fixed_test_df)),
        "held_out_days": int(fixed_test_df["Date"].dt.date.nunique()),
        "results": results,
    }

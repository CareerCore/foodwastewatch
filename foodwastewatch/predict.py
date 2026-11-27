"""Inference service for demand forecasting, purchase planning, and waste analytics."""

import datetime
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import joblib
import numpy as np
import pandas as pd

from foodwastewatch.config import (
    BUSINESS_TYPES,
    CLIENTS_DATA_DIR,
    CLIENTS_MODELS_DIR,
    DEMAND_FEATURES,
    END_OF_DAY_FEATURES,
    FOOD_CATEGORIES,
    LABELS,
    MODELS_DIR,
    PRE_PURCHASE_FEATURES,
    PROMOTION_OPTIONS,
    WEATHER_TYPES,
)
from foodwastewatch.history import (
    HISTORY_FEATURE_COLUMNS,
    get_latest_category_history,
    get_precomputed_history_lookup,
)
from foodwastewatch.planning import suggest_purchase_quantity

logger = logging.getLogger(__name__)


def resolve_client_slug(client: Optional[str]) -> Optional[str]:
    """Resolve client identifier, defaulting to active client if None/empty, or None if standard."""
    if client is None or str(client).strip() == "":
        try:
            from foodwastewatch.adapt import get_active_client_slug
            return get_active_client_slug()
        except Exception:
            return None
    clean = str(client).strip().lower()
    if clean in ("standard", "base", "none"):
        return None
    return clean


def _get_client_buffer_info(
    target_client: Optional[str],
    bundle: Optional[Dict[str, Any]],
) -> Tuple[float, Dict[str, int], Dict[str, str]]:
    """Return (base_client_buffer_pct, {cat: adj_pts}, {cat: cushion_note})."""
    base_manifest_buf = float(registry.manifest["safety_buffer_pct"])
    if not (target_client and bundle and bundle.get("demand_adapter") is not None):
        return base_manifest_buf, {}, {}

    client_buf = float(bundle["profile"].get("buffer_pct", base_manifest_buf))
    from foodwastewatch.adapt import get_client_cushion_adjustments

    cush_data = get_client_cushion_adjustments(target_client)
    adjustments = cush_data.get("adjustments", {})
    notes: Dict[str, str] = {}
    for entry in cush_data.get("history", []):
        c = entry.get("category")
        if c in FOOD_CATEGORIES and adjustments.get(c, 0) != 0:
            adj_val = int(adjustments[c])
            notes[c] = f"Cushion {adj_val:+d} pts: {entry.get('reason', '')}".strip()
    return client_buf, adjustments, notes


class ModelRegistry:
    """Thread-safe lazy-loading model repository with metadata caching."""

    def __init__(self, models_dir: Path = MODELS_DIR):
        self.models_dir = models_dir
        self._manifest: Optional[Dict[str, Any]] = None
        self._eod_classifier: Optional[Any] = None
        self._pre_classifier: Optional[Any] = None
        self._waste_after_reg: Optional[Any] = None
        self._waste_pre_reg: Optional[Any] = None
        self._demand_reg: Optional[Any] = None
        self._client_cache: Dict[str, Dict[str, Any]] = {}

    def is_trained(self) -> bool:
        """Check whether all necessary model files exist."""
        required = [
            self.models_dir / "manifest.json",
            self.models_dir / "end_of_day_classifier.joblib",
            self.models_dir / "pre_purchase_risk_classifier.joblib",
            self.models_dir / "waste_quantity_after_ops.joblib",
            self.models_dir / "waste_quantity_pre_purchase.joblib",
            self.models_dir / "demand_forecaster.joblib",
        ]
        return all(p.exists() for p in required)

    def _ensure_models_loaded(self) -> None:
        if not self.is_trained():
            raise RuntimeError(
                "Trained model artifacts are missing. "
                "Please run 'python main.py train' to generate and save models before running inference."
            )

        if self._manifest is None:
            with open(self.models_dir / "manifest.json", "r", encoding="utf-8") as f:
                self._manifest = json.load(f)

        if self._eod_classifier is None:
            self._eod_classifier = joblib.load(self.models_dir / "end_of_day_classifier.joblib")
        if self._pre_classifier is None:
            self._pre_classifier = joblib.load(self.models_dir / "pre_purchase_risk_classifier.joblib")
        if self._waste_after_reg is None:
            self._waste_after_reg = joblib.load(self.models_dir / "waste_quantity_after_ops.joblib")
        if self._waste_pre_reg is None:
            self._waste_pre_reg = joblib.load(self.models_dir / "waste_quantity_pre_purchase.joblib")
        if self._demand_reg is None:
            self._demand_reg = joblib.load(self.models_dir / "demand_forecaster.joblib")

    @property
    def manifest(self) -> Dict[str, Any]:
        self._ensure_models_loaded()
        assert self._manifest is not None
        return self._manifest

    @property
    def eod_classifier(self) -> Any:
        self._ensure_models_loaded()
        return self._eod_classifier

    @property
    def pre_classifier(self) -> Any:
        self._ensure_models_loaded()
        return self._pre_classifier

    @property
    def waste_after_reg(self) -> Any:
        self._ensure_models_loaded()
        return self._waste_after_reg

    @property
    def waste_pre_reg(self) -> Any:
        self._ensure_models_loaded()
        return self._waste_pre_reg

    @property
    def demand_reg(self) -> Any:
        self._ensure_models_loaded()
        return self._demand_reg

    def get_client_bundle(self, client_slug: str) -> Dict[str, Any]:
        """Load client adapters, profile, and history DataFrame."""
        clean_slug = client_slug.strip().lower()
        if clean_slug in self._client_cache:
            return self._client_cache[clean_slug]

        client_dir = CLIENTS_MODELS_DIR / clean_slug
        profile_path = client_dir / "profile.json"
        if not profile_path.exists():
            raise ValueError(f"Client '{client_slug}' is not onboarded or does not exist.")

        with open(profile_path, "r", encoding="utf-8") as f:
            profile = json.load(f)

        history_path = CLIENTS_DATA_DIR / clean_slug / "history.csv"
        history_df = pd.read_csv(history_path) if history_path.exists() else pd.DataFrame()

        demand_adapter = None
        demand_adapter_path = client_dir / "demand_adapter.joblib"
        if demand_adapter_path.exists():
            demand_adapter = joblib.load(demand_adapter_path)

        risk_adapter = None
        risk_adapter_path = client_dir / "risk_adapter.joblib"
        if risk_adapter_path.exists():
            risk_adapter = joblib.load(risk_adapter_path)

        waste_adapter = None
        waste_adapter_path = client_dir / "waste_adapter.joblib"
        if waste_adapter_path.exists():
            waste_adapter = joblib.load(waste_adapter_path)

        bundle = {
            "profile": profile,
            "history_df": history_df,
            "demand_adapter": demand_adapter,
            "risk_adapter": risk_adapter,
            "waste_adapter": waste_adapter,
        }
        self._client_cache[clean_slug] = bundle
        return bundle

    def clear_client_cache(self, client_slug: Optional[str] = None) -> None:
        """Invalidate cached client bundle."""
        if client_slug:
            self._client_cache.pop(client_slug.strip().lower(), None)
        else:
            self._client_cache.clear()


# Global model registry instance
registry = ModelRegistry()


def _parse_date_components(date_str: str) -> Tuple[int, int]:
    """Parse YYYY-MM-DD string into (Weekday_Number, Is_Weekend)."""
    try:
        dt = datetime.date.fromisoformat(date_str)
    except ValueError as e:
        raise ValueError(f"Invalid date '{date_str}'. Expected format YYYY-MM-DD.") from e
    weekday = dt.weekday()  # Monday = 0
    is_weekend = 1 if weekday >= 5 else 0
    return weekday, is_weekend


def _check_client_staleness(history_df: pd.DataFrame, target_date_str: str) -> Tuple[Optional[str], bool]:
    """Check if target date is > 14 days after latest recorded client history."""
    if history_df.empty or "Date" not in history_df.columns:
        return None, False
    try:
        latest_date = pd.to_datetime(history_df["Date"]).max().date()
        target_date = datetime.date.fromisoformat(target_date_str)
        days_diff = (target_date - latest_date).days
        return str(latest_date), days_diff > 14
    except Exception:
        return None, False


def predict_demand_forecast(
    date: str,
    business_type: str,
    food_category: str,
    promotion: str = "No",
    client: Optional[str] = None,
) -> Dict[str, Any]:
    """Generate single item daily customer demand forecast and suggested purchase order size."""
    weekday, is_weekend = _parse_date_components(date)

    if business_type not in BUSINESS_TYPES:
        raise ValueError(f"Invalid business_type '{business_type}'. Valid options: {BUSINESS_TYPES}")
    if food_category not in FOOD_CATEGORIES:
        raise ValueError(f"Invalid food_category '{food_category}'. Valid options: {FOOD_CATEGORIES}")
    promo_norm = "Yes" if str(promotion).strip().lower() in ("yes", "1", "true") else "No"

    input_df = pd.DataFrame([
        {
            "Business_Type": business_type,
            "Food_Category": food_category,
            "Promotion": promo_norm,
            "Weekday_Number": weekday,
            "Is_Weekend": is_weekend,
        }
    ])[DEMAND_FEATURES]

    raw_forecast = float(registry.demand_reg.predict(input_df)[0])
    base_forecast = max(1.0, raw_forecast)

    forecast = base_forecast
    model_used = "Standard"
    latest_hist_date = None
    stale_warning = False

    target_client = resolve_client_slug(client)
    bundle = None
    hist_feat = None
    if target_client:
        bundle = registry.get_client_bundle(target_client)
        client_name = bundle["profile"].get("client_name", target_client)
        history_df = bundle["history_df"]
        latest_hist_date, stale_warning = _check_client_staleness(history_df, date)

        demand_adapter = bundle["demand_adapter"]
        if demand_adapter is not None:
            # Client has an active tuned demand adapter
            hist_feat = get_latest_category_history(history_df, food_category, target_date=date, business_type=business_type)
            adapter_row = {
                **hist_feat,
                "Weekday_Number": weekday,
                "Is_Weekend": is_weekend,
                "Food_Category": food_category,
                "Business_Type": business_type,
                "Promotion": promo_norm,
                "base_forecast": base_forecast,
            }
            adapter_df = pd.DataFrame([adapter_row])
            predicted_residual = float(demand_adapter.predict(adapter_df)[0])
            forecast = max(1.0, base_forecast + predicted_residual)
            model_used = f"Tuned to {client_name}"
        else:
            model_used = f"Standard (Tuning kept base for {client_name})"

    base_buf_pct, adjustments, notes = _get_client_buffer_info(target_client, bundle)
    adj_pts = int(adjustments.get(food_category, 0))
    eff_buf_pct = max(0.0, base_buf_pct + adj_pts)
    suggested_qty = suggest_purchase_quantity(forecast, eff_buf_pct / 100.0)

    # Pre-purchase waste estimate at suggested_qty
    waste_in = pd.DataFrame([{
        "Business_Type": business_type,
        "Food_Category": food_category,
        "Purchase_Quantity": float(suggested_qty),
        "Shelf_Life_Days": 3.5,
        "Promotion": promo_norm,
        "Weekday_Number": weekday,
        "Is_Weekend": is_weekend,
    }])[PRE_PURCHASE_FEATURES]
    exp_waste = max(0.0, float(registry.waste_pre_reg.predict(waste_in)[0]))
    if bundle and bundle.get("waste_adapter") is not None:
        if hist_feat is None:
            hist_feat = get_latest_category_history(bundle["history_df"], food_category, target_date=date, business_type=business_type)
        w_ad_df = pd.DataFrame([{
            **hist_feat,
            "base_predicted_waste": exp_waste,
            "Purchase_Quantity": float(suggested_qty),
            "Shelf_Life_Days": 3.5,
            "Weekday_Number": weekday,
            "Is_Weekend": is_weekend,
            "Food_Category": food_category,
            "Business_Type": business_type,
            "Promotion": promo_norm,
        }])
        exp_waste = max(0.0, float(bundle["waste_adapter"].predict(w_ad_df)[0]))

    return {
        "date": date,
        "business_type": business_type,
        "food_category": food_category,
        "promotion": promo_norm,
        "forecast": round(forecast, 1),
        "suggested_quantity": int(suggested_qty),
        "expected_waste_units": round(exp_waste, 1),
        "buffer_pct": round(eff_buf_pct, 1),
        "base_buffer_pct": round(base_buf_pct, 1),
        "adjustment_pts": adj_pts,
        "cushion_note": notes.get(food_category),
        "model_used": model_used,
        "latest_history_date": latest_hist_date,
        "history_stale_warning": stale_warning,
    }


def predict_demand_plan(
    date: str,
    business_type: str,
    category_promotions: Optional[Dict[str, str]] = None,
    client: Optional[str] = None,
) -> Dict[str, Any]:
    """Generate comprehensive purchase sheet for all 6 food categories at a specific outlet."""
    promos = category_promotions or {}
    results = []
    total_forecast = 0.0
    total_suggested = 0
    model_used = "Standard"
    latest_hist_date = None
    stale_warning = False

    for cat in FOOD_CATEGORIES:
        p_val = promos.get(cat, "No")
        item_plan = predict_demand_forecast(
            date=date,
            business_type=business_type,
            food_category=cat,
            promotion=p_val,
            client=client,
        )
        results.append(item_plan)
        total_forecast += item_plan["forecast"]
        total_suggested += item_plan["suggested_quantity"]
        model_used = item_plan["model_used"]
        latest_hist_date = item_plan["latest_history_date"]
        stale_warning = item_plan["history_stale_warning"]

    plan_buf = results[0].get("base_buffer_pct", float(registry.manifest["safety_buffer_pct"])) if results else float(registry.manifest["safety_buffer_pct"])
    return {
        "date": date,
        "business_type": business_type,
        "items": results,
        "total_forecast": round(total_forecast, 1),
        "total_suggested_quantity": int(total_suggested),
        "buffer_pct": round(plan_buf, 1),
        "model_used": model_used,
        "latest_history_date": latest_hist_date,
        "history_stale_warning": stale_warning,
    }


def predict_demand_batch(rows: List[Dict[str, Any]], client: Optional[str] = None) -> Dict[str, Any]:
    """Process a batch of purchase planning rows (up to 500) with granular error reporting."""
    if len(rows) > 500:
        raise ValueError(f"Batch size exceeds maximum limit of 500 rows (received {len(rows)} rows).")

    validated_rows = []
    errors = []

    for idx, r in enumerate(rows):
        row_errors = []
        date_str = str(r.get("date", "")).strip()
        try:
            weekday, is_weekend = _parse_date_components(date_str)
        except ValueError as e:
            row_errors.append(str(e))
            weekday, is_weekend = 0, 0

        b_type = str(r.get("business_type", "")).strip()
        if b_type not in BUSINESS_TYPES:
            row_errors.append(f"Invalid business_type '{b_type}'. Allowed: {BUSINESS_TYPES}")

        cat = str(r.get("food_category", "")).strip()
        if cat not in FOOD_CATEGORIES:
            row_errors.append(f"Invalid food_category '{cat}'. Allowed: {FOOD_CATEGORIES}")

        promo_raw = str(r.get("promotion", "No")).strip().lower()
        promo_norm = "Yes" if promo_raw in ("yes", "1", "true") else "No"

        if row_errors:
            errors.append({"row_index": idx, "row_data": r, "errors": row_errors})
        else:
            validated_rows.append({
                "index": idx,
                "Date": date_str,
                "Business_Type": b_type,
                "Food_Category": cat,
                "Promotion": promo_norm,
                "Weekday_Number": weekday,
                "Is_Weekend": is_weekend,
            })

    if errors:
        return {
            "success": False,
            "error_count": len(errors),
            "total_rows": len(rows),
            "errors": errors,
            "results": [],
        }

    # Vectorized execution for base forecast
    batch_df = pd.DataFrame(validated_rows)
    X = batch_df[DEMAND_FEATURES]
    raw_forecasts = registry.demand_reg.predict(X)
    forecasts = np.maximum(raw_forecasts, 1.0)

    # Client adaptation if specified
    model_used = "Standard"
    latest_hist_date = None
    stale_warning = False

    target_client = resolve_client_slug(client)
    bundle = None
    if target_client:
        bundle = registry.get_client_bundle(target_client)
        client_name = bundle["profile"].get("client_name", target_client)
        history_df = bundle["history_df"]
        latest_hist_date, stale_warning = _check_client_staleness(history_df, validated_rows[0]["Date"])
        demand_adapter = bundle["demand_adapter"]
        if demand_adapter is not None:
            model_used = f"Tuned to {client_name}"
            # High-speed vectorized batch execution using precomputed history lookup
            hist_lookup = get_precomputed_history_lookup(history_df)
            ad_rows = []
            for i, row in enumerate(validated_rows):
                lookup_key = (str(row["Business_Type"]), str(row["Food_Category"]), int(row["Weekday_Number"]))
                hist_feat = hist_lookup.get(lookup_key) or hist_lookup.get(("", str(row["Food_Category"]), int(row["Weekday_Number"])))
                if hist_feat is None:
                    hist_feat = get_latest_category_history(
                        history_df, row["Food_Category"], target_date=row["Date"], business_type=row["Business_Type"]
                    )
                ad_rows.append({
                    **hist_feat,
                    "Weekday_Number": row["Weekday_Number"],
                    "Is_Weekend": row["Is_Weekend"],
                    "Food_Category": row["Food_Category"],
                    "Business_Type": row["Business_Type"],
                    "Promotion": row["Promotion"],
                    "base_forecast": float(forecasts[i]),
                })
            adapter_df = pd.DataFrame(ad_rows)
            residuals = demand_adapter.predict(adapter_df)
            forecasts = np.maximum(1.0, forecasts + residuals)
        else:
            model_used = f"Standard (Tuning kept base for {client_name})"

    base_buf_pct, adjustments, notes = _get_client_buffer_info(target_client, bundle)
    row_buffers = np.array([max(0.0, base_buf_pct + int(adjustments.get(r["Food_Category"], 0))) for r in validated_rows], dtype=float)
    suggested_qtys = suggest_purchase_quantity(forecasts, row_buffers / 100.0)

    # Vectorized pre-purchase waste estimate at suggested_qtys
    waste_batch_df = batch_df.copy()
    waste_batch_df["Purchase_Quantity"] = suggested_qtys.astype(float)
    waste_batch_df["Shelf_Life_Days"] = 3.5
    exp_wastes = np.maximum(0.0, registry.waste_pre_reg.predict(waste_batch_df[PRE_PURCHASE_FEATURES]))

    if bundle and bundle.get("waste_adapter") is not None:
        hist_lookup = get_precomputed_history_lookup(bundle["history_df"])
        w_rows = []
        for i, row in enumerate(validated_rows):
            lk = (str(row["Business_Type"]), str(row["Food_Category"]), int(row["Weekday_Number"]))
            hf = hist_lookup.get(lk) or hist_lookup.get(("", str(row["Food_Category"]), int(row["Weekday_Number"])))
            if hf is None:
                hf = get_latest_category_history(bundle["history_df"], row["Food_Category"], target_date=row["Date"], business_type=row["Business_Type"])
            w_rows.append({
                **hf,
                "base_predicted_waste": float(exp_wastes[i]),
                "Purchase_Quantity": float(suggested_qtys[i]),
                "Shelf_Life_Days": 3.5,
                "Weekday_Number": row["Weekday_Number"],
                "Is_Weekend": row["Is_Weekend"],
                "Food_Category": row["Food_Category"],
                "Business_Type": row["Business_Type"],
                "Promotion": row["Promotion"],
            })
        exp_wastes = np.maximum(0.0, bundle["waste_adapter"].predict(pd.DataFrame(w_rows)))

    results = []
    for i, row in enumerate(validated_rows):
        cat = row["Food_Category"]
        adj_pts = int(adjustments.get(cat, 0))
        results.append({
            "row_index": row["index"],
            "date": row["Date"],
            "business_type": row["Business_Type"],
            "food_category": cat,
            "promotion": row["Promotion"],
            "forecast": round(float(forecasts[i]), 1),
            "suggested_quantity": int(suggested_qtys[i]),
            "expected_waste_units": round(float(exp_wastes[i]), 1),
            "buffer_pct": round(float(row_buffers[i]), 1),
            "base_buffer_pct": round(base_buf_pct, 1),
            "adjustment_pts": adj_pts,
            "cushion_note": notes.get(cat),
            "model_used": model_used,
            "latest_history_date": latest_hist_date,
            "history_stale_warning": stale_warning,
        })

    return {
        "success": True,
        "error_count": 0,
        "total_rows": len(rows),
        "errors": [],
        "results": results,
    }


def predict_waste_risk(
    date: str,
    business_type: str,
    food_category: str,
    planned_quantity: int,
    shelf_life_days: Optional[float] = None,
    promotion: str = "No",
    client: Optional[str] = None,
) -> Dict[str, Any]:
    """Pre-purchase risk screening assessing waste severity tier and expected waste units."""
    weekday, is_weekend = _parse_date_components(date)
    if business_type not in BUSINESS_TYPES:
        raise ValueError(f"Invalid business_type '{business_type}'")
    if food_category not in FOOD_CATEGORIES:
        raise ValueError(f"Invalid food_category '{food_category}'")
    if planned_quantity < 0:
        raise ValueError("planned_quantity must be non-negative.")

    promo_norm = "Yes" if str(promotion).strip().lower() in ("yes", "1", "true") else "No"

    input_df = pd.DataFrame([
        {
            "Business_Type": business_type,
            "Food_Category": food_category,
            "Purchase_Quantity": planned_quantity,
            "Shelf_Life_Days": shelf_life_days,
            "Promotion": promo_norm,
            "Weekday_Number": weekday,
            "Is_Weekend": is_weekend,
        }
    ])[PRE_PURCHASE_FEATURES]

    # Predict base risk tier and probabilities
    pred_level = str(registry.pre_classifier.predict(input_df)[0])
    raw_probs = registry.pre_classifier.predict_proba(input_df)[0]
    classes = list(registry.pre_classifier.classes_)
    probabilities = {
        cls_name: round(float(raw_probs[classes.index(cls_name)] * 100), 1)
        for cls_name in LABELS
        if cls_name in classes
    }

    # Predict expected waste units
    expected_waste = float(registry.waste_pre_reg.predict(input_df)[0])
    expected_waste = max(0.0, min(float(planned_quantity), expected_waste))

    model_used = "Standard"
    latest_hist_date = None
    stale_warning = False

    target_client = resolve_client_slug(client)
    if target_client:
        bundle = registry.get_client_bundle(target_client)
        client_name = bundle["profile"].get("client_name", target_client)
        history_df = bundle["history_df"]
        latest_hist_date, stale_warning = _check_client_staleness(history_df, date)

        risk_adapter = bundle["risk_adapter"]
        waste_adapter = bundle["waste_adapter"]
        hist_feat = get_latest_category_history(history_df, food_category, target_date=date, business_type=business_type)

        if risk_adapter is not None:
            # Client tuned risk classifier
            risk_feat_row = {
                **hist_feat,
                "Purchase_Quantity": planned_quantity,
                "Shelf_Life_Days": shelf_life_days,
                "Weekday_Number": weekday,
                "Is_Weekend": is_weekend,
                "Promotion": promo_norm,
                "Food_Category": food_category,
                "Business_Type": business_type,
            }
            for idx, c in enumerate(classes):
                risk_feat_row[f"base_prob_{c}"] = raw_probs[idx]

            risk_df = pd.DataFrame([risk_feat_row])
            pred_level = str(risk_adapter.predict(risk_df)[0])
            if hasattr(risk_adapter, "predict_proba"):
                tuned_raw_probs = risk_adapter.predict_proba(risk_df)[0]
                t_classes = list(risk_adapter.classes_)
                probabilities = {
                    cls_name: round(float(tuned_raw_probs[t_classes.index(cls_name)] * 100), 1)
                    for cls_name in LABELS
                    if cls_name in t_classes
                }
            model_used = f"Tuned to {client_name}"

        if waste_adapter is not None:
            # Client tuned waste units regressor
            waste_feat_row = {
                **hist_feat,
                "base_predicted_waste": expected_waste,
                "Purchase_Quantity": planned_quantity,
                "Shelf_Life_Days": shelf_life_days,
                "Weekday_Number": weekday,
                "Is_Weekend": is_weekend,
                "Promotion": promo_norm,
                "Food_Category": food_category,
                "Business_Type": business_type,
            }
            waste_df = pd.DataFrame([waste_feat_row])
            tuned_waste = float(waste_adapter.predict(waste_df)[0])
            expected_waste = max(0.0, min(float(planned_quantity), tuned_waste))
            model_used = f"Tuned to {client_name}"

        if risk_adapter is None and waste_adapter is None:
            model_used = f"Standard (Tuning kept base for {client_name})"

    reliability_note = (
        "Pre-purchase risk is a directional early warning indicator based on purchase size, "
        "shelf-life, and calendar patterns. Realized waste volume remains subject to store operations."
    )

    return {
        "date": date,
        "business_type": business_type,
        "food_category": food_category,
        "planned_quantity": planned_quantity,
        "shelf_life_days": shelf_life_days,
        "promotion": promo_norm,
        "risk_level": pred_level,
        "class_probabilities": probabilities,
        "expected_waste_units": round(expected_waste, 1),
        "reliability_note": reliability_note,
        "model_used": model_used,
        "latest_history_date": latest_hist_date,
        "history_stale_warning": stale_warning,
    }


def predict_waste_review(
    business_type: str,
    food_category: str,
    purchase_quantity: int,
    units_sold: int,
    remaining_stock: Optional[int] = None,
    shelf_life_days: Optional[float] = None,
    storage_temperature: Optional[float] = None,
    daily_demand: Optional[float] = None,
    promotion: str = "No",
    weather: Optional[str] = None,
    client: Optional[str] = None,
) -> Dict[str, Any]:
    """End-of-day operational review analyzing waste severity and volume at shift close."""
    if business_type not in BUSINESS_TYPES:
        raise ValueError(f"Invalid business_type '{business_type}'")
    if food_category not in FOOD_CATEGORIES:
        raise ValueError(f"Invalid food_category '{food_category}'")
    if units_sold > purchase_quantity:
        raise ValueError(f"units_sold ({units_sold}) cannot exceed purchase_quantity ({purchase_quantity}).")

    rem_stock = (purchase_quantity - units_sold) if remaining_stock is None else remaining_stock
    sell_through = (units_sold / purchase_quantity) if purchase_quantity > 0 else 0.0
    promo_norm = "Yes" if str(promotion).strip().lower() in ("yes", "1", "true") else "No"
    w_norm = weather if weather in WEATHER_TYPES else None

    input_df = pd.DataFrame([
        {
            "Business_Type": business_type,
            "Food_Category": food_category,
            "Purchase_Quantity": purchase_quantity,
            "Units_Sold": units_sold,
            "Remaining_Stock": rem_stock,
            "Shelf_Life_Days": shelf_life_days,
            "Storage_Temperature": storage_temperature,
            "Daily_Demand": daily_demand,
            "Promotion": promo_norm,
            "Weather": w_norm,
            "Sell_Through_Rate": sell_through,
        }
    ])[END_OF_DAY_FEATURES]

    # Predict waste level and probabilities
    pred_level = str(registry.eod_classifier.predict(input_df)[0])
    raw_probs = registry.eod_classifier.predict_proba(input_df)[0]
    classes = list(registry.eod_classifier.classes_)
    probabilities = {
        cls_name: round(float(raw_probs[classes.index(cls_name)] * 100), 1)
        for cls_name in LABELS
        if cls_name in classes
    }

    # Estimate waste units
    estimated_waste = float(registry.waste_after_reg.predict(input_df)[0])
    estimated_waste = max(0.0, min(float(rem_stock), estimated_waste))

    model_used = "Standard"
    if client:
        bundle = registry.get_client_bundle(client)
        client_name = bundle["profile"].get("client_name", client)
        model_used = f"Standard (End-of-Day Review uses base model; active client: {client_name})"

    return {
        "business_type": business_type,
        "food_category": food_category,
        "purchase_quantity": purchase_quantity,
        "units_sold": units_sold,
        "remaining_stock": rem_stock,
        "sell_through_rate_pct": round(sell_through * 100, 1),
        "waste_level": pred_level,
        "class_probabilities": probabilities,
        "estimated_waste_units": round(estimated_waste, 1),
        "model_used": model_used,
    }

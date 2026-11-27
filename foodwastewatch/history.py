"""Historical operational features for client fine-tuning and inference.

Features are computed strictly from earlier calendar dates (lagged by at least 1 day)
to prevent any informational leakage from current or future operational outcomes.
"""

import logging
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

HISTORY_FEATURE_COLUMNS = [
    "hist_demand_14d_mean",
    "hist_waste_ratio_14d_mean",
    "hist_sell_through_14d_mean",
    "hist_purchase_7d_mean",
    "hist_weekday_demand_mean",
]


def compute_history_features(df: pd.DataFrame) -> pd.DataFrame:
    """Compute strictly lagged historical rolling features per food category.

    All features for row at date t use ONLY data from dates strictly earlier than t (< t).
    A row's own values or any subsequent rows never influence its history features.

    Features computed per category:
    1. hist_demand_14d_mean: Rolling 14-day mean demand (Daily_Demand or Units_Sold).
    2. hist_waste_ratio_14d_mean: Rolling 14-day mean waste ratio.
    3. hist_sell_through_14d_mean: Rolling 14-day mean sell-through rate.
    4. hist_purchase_7d_mean: Rolling 7-day mean purchase quantity.
    5. hist_weekday_demand_mean: Historical mean demand for the same day-of-week.

    Args:
        df: DataFrame containing at least Date, Food_Category, Purchase_Quantity, Units_Sold.

    Returns:
        DataFrame with the 5 historical feature columns added.
    """
    out = df.copy()
    out["Date"] = pd.to_datetime(out["Date"])

    # Ensure required base columns exist
    u_sold_num = pd.to_numeric(out["Units_Sold"], errors="coerce").fillna(0.0)
    u_short_num = pd.to_numeric(out["Units_Short"], errors="coerce").fillna(0.0) if "Units_Short" in out.columns else 0.0
    observed_demand = u_sold_num + u_short_num

    if "Daily_Demand" not in out.columns:
        out["Daily_Demand"] = observed_demand
    else:
        out["Daily_Demand"] = pd.to_numeric(out["Daily_Demand"], errors="coerce").fillna(observed_demand)

    if "Waste_Ratio" not in out.columns:
        p_qty = pd.to_numeric(out["Purchase_Quantity"], errors="coerce").fillna(0.0)
        w_qty = pd.to_numeric(out.get("Waste_Quantity", 0.0), errors="coerce").fillna(0.0)
        out["Waste_Ratio"] = np.where(p_qty > 0, w_qty / p_qty, 0.0)

    if "Sell_Through_Rate" not in out.columns:
        p_qty = pd.to_numeric(out["Purchase_Quantity"], errors="coerce").fillna(0.0)
        u_sold = pd.to_numeric(out["Units_Sold"], errors="coerce").fillna(0.0)
        out["Sell_Through_Rate"] = np.where(p_qty > 0, np.clip(u_sold / p_qty, 0.0, 1.0), 0.0)

    # Sort deterministically
    orig_index = out.index
    has_multi_format = "Business_Type" in out.columns and out["Business_Type"].nunique() > 1
    group_cols = ["Business_Type", "Food_Category"] if has_multi_format else ["Food_Category"]
    out = out.sort_values(group_cols + ["Date"], kind="stable")

    # Group by (Business_Type, Food_Category) if multi-format, else Food_Category
    feature_dfs = []
    for _, group in out.groupby(group_cols, sort=False):
        g = group.copy()
        # Strictly shift by 1 row so date t only sees records strictly prior (< t)
        lagged_demand = g["Daily_Demand"].shift(1)
        lagged_waste_ratio = g["Waste_Ratio"].shift(1)
        lagged_sell_through = g["Sell_Through_Rate"].shift(1)
        lagged_purchase = g["Purchase_Quantity"].shift(1)

        # 14-day and 7-day rolling means on strictly lagged observations
        h_demand_14d = lagged_demand.rolling(window=14, min_periods=1).mean()
        h_waste_14d = lagged_waste_ratio.rolling(window=14, min_periods=1).mean()
        h_sell_14d = lagged_sell_through.rolling(window=14, min_periods=1).mean()
        h_purch_7d = lagged_purchase.rolling(window=7, min_periods=1).mean()

        # Same weekday mean strictly prior to current date
        g["_weekday"] = g["Date"].dt.day_of_week
        h_weekday = pd.Series(index=g.index, dtype=float)

        # Compute expanding prior mean for same weekday
        for idx, row in g.iterrows():
            current_date = row["Date"]
            w = row["_weekday"]
            prior_same_weekday = g[(g["Date"] < current_date) & (g["_weekday"] == w)]["Daily_Demand"]
            if len(prior_same_weekday) > 0:
                h_weekday.loc[idx] = prior_same_weekday.mean()
            else:
                # If no prior same weekday, use any strictly prior demand or NaN
                prior_all = g[g["Date"] < current_date]["Daily_Demand"]
                h_weekday.loc[idx] = prior_all.mean() if len(prior_all) > 0 else np.nan

        g["hist_demand_14d_mean"] = h_demand_14d
        g["hist_waste_ratio_14d_mean"] = h_waste_14d
        g["hist_sell_through_14d_mean"] = h_sell_14d
        g["hist_purchase_7d_mean"] = h_purch_7d
        g["hist_weekday_demand_mean"] = h_weekday

        # Impute initial NaNs (e.g. day 1 of the series) with category overall means
        g["hist_demand_14d_mean"] = g["hist_demand_14d_mean"].fillna(g["Daily_Demand"].mean())
        g["hist_waste_ratio_14d_mean"] = g["hist_waste_ratio_14d_mean"].fillna(g["Waste_Ratio"].mean())
        g["hist_sell_through_14d_mean"] = g["hist_sell_through_14d_mean"].fillna(g["Sell_Through_Rate"].mean())
        g["hist_purchase_7d_mean"] = g["hist_purchase_7d_mean"].fillna(g["Purchase_Quantity"].mean())
        g["hist_weekday_demand_mean"] = g["hist_weekday_demand_mean"].fillna(g["Daily_Demand"].mean())

        feature_dfs.append(g.drop(columns=["_weekday"]))

    combined = pd.concat(feature_dfs).loc[orig_index]
    return combined


def get_latest_category_history(
    history_df: pd.DataFrame,
    food_category: str,
    target_date: Optional[Union[str, pd.Timestamp]] = None,
    business_type: Optional[str] = None,
) -> Dict[str, float]:
    """Retrieve the most recent historical rolling feature values for a specific category.

    Used at inference time to furnish history features when forecasting a future date.

    Args:
        history_df: Cleaned client history DataFrame.
        food_category: Target food category.
        target_date: Target prediction date (if provided, only records < target_date are used).
        business_type: Optional outlet format to filter when multiple formats exist.

    Returns:
        Dict of historical feature values.
    """
    df = history_df.copy()
    if business_type and "Business_Type" in df.columns:
        matched = df[(df["Business_Type"] == business_type) & (df["Food_Category"] == food_category)]
        if not matched.empty:
            df = matched
        else:
            df = df[df["Food_Category"] == food_category]
    else:
        df = df[df["Food_Category"] == food_category]

    if df.empty:
        # Fallback to defaults across entire history
        df = history_df.copy()

    df["Date"] = pd.to_datetime(df["Date"])
    if target_date is not None:
        t_date = pd.to_datetime(target_date)
        prior_df = df[df["Date"] < t_date].sort_values("Date")
        if not prior_df.empty:
            df = prior_df

    df = df.sort_values("Date")
    if df.empty:
        return {
            "hist_demand_14d_mean": 25.0,
            "hist_waste_ratio_14d_mean": 0.05,
            "hist_sell_through_14d_mean": 0.85,
            "hist_purchase_7d_mean": 30.0,
            "hist_weekday_demand_mean": 25.0,
        }

    # Extract 14d and 7d slices
    demand_col = "Daily_Demand" if "Daily_Demand" in df.columns else "Units_Sold"
    recent_14 = df.tail(14)
    recent_7 = df.tail(7)

    hist_demand = float(recent_14[demand_col].mean())
    hist_waste = float(recent_14["Waste_Ratio"].mean()) if "Waste_Ratio" in recent_14.columns else 0.05
    hist_sell = float(recent_14["Sell_Through_Rate"].mean()) if "Sell_Through_Rate" in recent_14.columns else 0.85
    hist_purchase = float(recent_7["Purchase_Quantity"].mean())

    # Weekday match
    if target_date is not None:
        target_weekday = pd.to_datetime(target_date).day_of_week
        df["_w"] = df["Date"].dt.day_of_week
        w_df = df[df["_w"] == target_weekday]
        if not w_df.empty:
            hist_weekday = float(w_df[demand_col].mean())
        else:
            hist_weekday = hist_demand
    else:
        hist_weekday = hist_demand

    return {
        "hist_demand_14d_mean": hist_demand,
        "hist_waste_ratio_14d_mean": hist_waste,
        "hist_sell_through_14d_mean": hist_sell,
        "hist_purchase_7d_mean": hist_purchase,
        "hist_weekday_demand_mean": hist_weekday,
    }


def get_history_summary(history_df: pd.DataFrame) -> Dict[str, Any]:
    """Get metadata summary of client history: latest date, date span, category counts."""
    if history_df.empty:
        return {"latest_date": None, "total_records": 0, "categories": []}

    dates = pd.to_datetime(history_df["Date"])
    return {
        "latest_date": str(dates.max().date()),
        "earliest_date": str(dates.min().date()),
        "total_records": len(history_df),
        "distinct_days": int(dates.dt.date.nunique()),
        "categories": sorted(history_df["Food_Category"].unique().tolist()),
    }


def get_precomputed_history_lookup(history_df: pd.DataFrame) -> Dict[Tuple[str, str, int], Dict[str, float]]:
    """Build high-speed lookup cache for historical rolling features across formats, categories, and weekdays.

    Returns a dict mapping (business_type, food_category, weekday_number) -> Dict[str, float].
    """
    from typing import Tuple

    lookup: Dict[Tuple[str, str, int], Dict[str, float]] = {}
    if history_df.empty:
        return lookup

    df = history_df.copy()
    df["Date"] = pd.to_datetime(df["Date"])
    df["_w"] = df["Date"].dt.day_of_week
    demand_col = "Daily_Demand" if "Daily_Demand" in df.columns else "Units_Sold"

    has_biz = "Business_Type" in df.columns
    biz_types = list(df["Business_Type"].dropna().unique()) if has_biz else [""]

    for b_type in biz_types:
        b_df = df[df["Business_Type"] == b_type] if has_biz else df
        for cat in df["Food_Category"].unique():
            c_df = b_df[b_df["Food_Category"] == cat].sort_values("Date")
            if c_df.empty:
                c_df = df[df["Food_Category"] == cat].sort_values("Date")
            if c_df.empty:
                continue

            recent_14 = c_df.tail(14)
            recent_7 = c_df.tail(7)
            h_demand = float(recent_14[demand_col].mean()) if not recent_14.empty else 25.0
            h_waste = (
                float(recent_14["Waste_Ratio"].mean())
                if "Waste_Ratio" in recent_14.columns and not recent_14.empty
                else 0.05
            )
            h_sell = (
                float(recent_14["Sell_Through_Rate"].mean())
                if "Sell_Through_Rate" in recent_14.columns and not recent_14.empty
                else 0.85
            )
            h_purchase = float(recent_7["Purchase_Quantity"].mean()) if not recent_7.empty else 30.0

            for w in range(7):
                w_df = c_df[c_df["_w"] == w]
                h_weekday = float(w_df[demand_col].mean()) if not w_df.empty else h_demand
                feat_dict = {
                    "hist_demand_14d_mean": h_demand,
                    "hist_waste_ratio_14d_mean": h_waste,
                    "hist_sell_through_14d_mean": h_sell,
                    "hist_purchase_7d_mean": h_purchase,
                    "hist_weekday_demand_mean": h_weekday,
                }
                lookup[(str(b_type), str(cat), w)] = feat_dict
                lookup[("", str(cat), w)] = feat_dict

    return lookup

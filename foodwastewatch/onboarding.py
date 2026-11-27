"""Client dataset validation, cleaning, and schema onboarding routines."""

import logging
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import pandas as pd

from foodwastewatch.config import (
    BUSINESS_TYPES,
    FOOD_CATEGORIES,
    LABELS,
)
from foodwastewatch.data import prepare_data

logger = logging.getLogger(__name__)

REQUIRED_ONBOARDING_COLUMNS = [
    "Date",
    "Food_Category",
    "Purchase_Quantity",
    "Units_Sold",
    "Waste_Quantity",
]


def derive_waste_level(waste_ratio: Union[float, np.ndarray, pd.Series]) -> Union[str, np.ndarray]:
    """Derive standard waste level tiers (Low, Medium, High) from waste-to-purchase ratios.

    Cutoffs calibrated empirically on base operational inventory records:
    - Waste_Ratio <= 0.02 (<=2%): Low
    - 0.02 < Waste_Ratio <= 0.09 (2% to 9%): Medium
    - Waste_Ratio > 0.09 (>9%): High
    """
    arr = np.asarray(waste_ratio, dtype=float)
    conditions = [
        arr <= 0.02,
        (arr > 0.02) & (arr <= 0.09),
        arr > 0.09,
    ]
    choices = ["Low", "Medium", "High"]
    result = np.select(conditions, choices, default="Low")
    return str(result) if np.isscalar(waste_ratio) else result


def validate_and_clean_client_data(
    df: pd.DataFrame,
    default_business_type: str = "Restaurant",
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Validate, clean, and enrich client-provided historical operational records.

    Args:
        df: Raw uploaded client DataFrame.
        default_business_type: Default outlet format if missing from the uploaded file.

    Returns:
        (cleaned_df, validation_summary_dict)

    Raises:
        ValueError: If mandatory columns are missing, data constraints are violated,
            or volume requirements are not satisfied.
    """
    if df is None or len(df) == 0:
        raise ValueError("Uploaded client dataset is empty.")

    # 1. Column-level presence checks
    missing_cols = [c for c in REQUIRED_ONBOARDING_COLUMNS if c not in df.columns]
    if missing_cols:
        raise ValueError(
            f"Uploaded client dataset is missing mandatory columns: {missing_cols}. "
            f"Required columns are: {REQUIRED_ONBOARDING_COLUMNS}."
        )

    clean_df = df.copy()

    # Normalize business type
    if "Business_Type" not in clean_df.columns or clean_df["Business_Type"].isna().all():
        clean_df["Business_Type"] = default_business_type
    else:
        clean_df["Business_Type"] = clean_df["Business_Type"].fillna(default_business_type).astype(str).str.strip()

    # Fill optional columns with sensible defaults
    if "Promotion" not in clean_df.columns:
        clean_df["Promotion"] = "No"
    else:
        clean_df["Promotion"] = clean_df["Promotion"].fillna("No").astype(str).str.strip()
        clean_df["Promotion"] = clean_df["Promotion"].apply(lambda p: "Yes" if p.lower() in ("yes", "1", "true") else "No")

    if "Shelf_Life_Days" not in clean_df.columns:
        clean_df["Shelf_Life_Days"] = 5.0
    else:
        clean_df["Shelf_Life_Days"] = pd.to_numeric(clean_df["Shelf_Life_Days"], errors="coerce").fillna(5.0)

    if "Storage_Temperature" not in clean_df.columns:
        clean_df["Storage_Temperature"] = np.nan
    else:
        clean_df["Storage_Temperature"] = pd.to_numeric(clean_df["Storage_Temperature"], errors="coerce")

    # Numeric conversion for mandatory quantities
    clean_df["Purchase_Quantity"] = pd.to_numeric(clean_df["Purchase_Quantity"], errors="coerce")
    clean_df["Units_Sold"] = pd.to_numeric(clean_df["Units_Sold"], errors="coerce")
    clean_df["Waste_Quantity"] = pd.to_numeric(clean_df["Waste_Quantity"], errors="coerce")

    if "Units_Short" in clean_df.columns:
        clean_df["Units_Short"] = pd.to_numeric(clean_df["Units_Short"], errors="coerce").fillna(0.0)
    elif "Daily_Demand" in clean_df.columns:
        d_raw = pd.to_numeric(clean_df["Daily_Demand"], errors="coerce")
        clean_df["Units_Short"] = np.where(
            d_raw.notna() & clean_df["Purchase_Quantity"].notna(),
            np.maximum(0.0, d_raw - clean_df["Purchase_Quantity"]),
            0.0,
        )
    else:
        clean_df["Units_Short"] = 0.0

    observed_demand = clean_df["Units_Sold"].fillna(0.0) + clean_df["Units_Short"].fillna(0.0)
    if "Daily_Demand" not in clean_df.columns:
        clean_df["Daily_Demand"] = observed_demand
    else:
        clean_df["Daily_Demand"] = pd.to_numeric(clean_df["Daily_Demand"], errors="coerce").fillna(observed_demand)

    if "Weather" not in clean_df.columns:
        clean_df["Weather"] = np.nan

    if "Waste_Reason" not in clean_df.columns:
        clean_df["Waste_Reason"] = "No Waste"

    if "Donation_Made" not in clean_df.columns:
        clean_df["Donation_Made"] = "No"

    # 2. Row-level validation
    row_errors: List[Dict[str, Any]] = []

    parsed_dates = pd.to_datetime(clean_df["Date"], errors="coerce")
    clean_df["Date"] = parsed_dates

    derived_labels = False
    if "Waste_Level" not in clean_df.columns or clean_df["Waste_Level"].isna().all():
        derived_labels = True

    for idx, row in clean_df.iterrows():
        reasons = []
        # Date check
        if pd.isna(row["Date"]):
            reasons.append(f"Unparseable date '{df.loc[idx, 'Date']}'")

        # Category check
        cat = str(row["Food_Category"]).strip()
        if cat not in FOOD_CATEGORIES:
            reasons.append(f"Unknown food category '{cat}'. Allowed: {FOOD_CATEGORIES}")

        # Outlet check
        biz = str(row["Business_Type"]).strip()
        if biz not in BUSINESS_TYPES:
            reasons.append(f"Unknown outlet format '{biz}'. Allowed: {BUSINESS_TYPES}")

        # Quantity checks
        p_qty = row["Purchase_Quantity"]
        u_sold = row["Units_Sold"]
        w_qty = row["Waste_Quantity"]
        u_short = row["Units_Short"]

        if pd.isna(p_qty) or p_qty < 0:
            reasons.append(f"Invalid Purchase_Quantity: {p_qty}")
        if pd.isna(u_sold) or u_sold < 0:
            reasons.append(f"Invalid Units_Sold: {u_sold}")
        if pd.isna(w_qty) or w_qty < 0:
            reasons.append(f"Invalid Waste_Quantity: {w_qty}")
        if pd.isna(u_short) or u_short < 0:
            reasons.append(f"Invalid Units_Short: {u_short}")

        if not pd.isna(p_qty) and not pd.isna(u_sold):
            if u_sold > p_qty:
                reasons.append(f"Units_Sold ({u_sold}) exceeds Purchase_Quantity ({p_qty})")
            if not pd.isna(u_short) and u_short > 0 and abs(u_sold - p_qty) > 1e-6:
                reasons.append(f"Units_Short ({u_short}) > 0 requires Units_Sold ({u_sold}) == Purchase_Quantity ({p_qty})")

            rem_stock = p_qty - u_sold
            if not pd.isna(w_qty) and w_qty > rem_stock:
                reasons.append(f"Waste_Quantity ({w_qty}) exceeds Remaining_Stock ({rem_stock})")

        if reasons:
            row_errors.append({
                "row_index": int(idx) + 1,
                "errors": reasons,
            })

    if row_errors:
        sample_errors = row_errors[:5]
        summary_msg = f"Client dataset validation failed with {len(row_errors)} invalid row(s):\n"
        for err in sample_errors:
            summary_msg += f"  Row {err['row_index']}: {'; '.join(err['errors'])}\n"
        if len(row_errors) > 5:
            summary_msg += f"  ... and {len(row_errors) - 5} additional row error(s)."
        raise ValueError(summary_msg)

    # 3. Clean, sort, and derive remaining stock
    clean_df["Remaining_Stock"] = clean_df["Purchase_Quantity"] - clean_df["Units_Sold"]

    # Deduplicate and sort chronologically
    clean_df = clean_df.drop_duplicates(subset=["Date", "Business_Type", "Food_Category"]).copy()
    clean_df = clean_df.sort_values(["Date", "Business_Type", "Food_Category"], kind="stable").reset_index(drop=True)

    # Derive Waste_Level if missing
    clean_df["Waste_Ratio"] = np.where(
        clean_df["Purchase_Quantity"] > 0,
        clean_df["Waste_Quantity"] / clean_df["Purchase_Quantity"],
        0.0,
    )
    if derived_labels or clean_df["Waste_Level"].isna().any():
        clean_df["Waste_Level"] = derive_waste_level(clean_df["Waste_Ratio"])
        derived_labels = True

    # 4. Volume requirements
    unique_dates = clean_df["Date"].dt.date.unique()
    distinct_days = len(unique_dates)
    total_rows = len(clean_df)

    if distinct_days < 28:
        raise ValueError(
            f"Client dataset contains only {distinct_days} distinct days. "
            f"A minimum of 28 distinct operational days (~4 weeks) is strictly required (56 days recommended)."
        )
    if total_rows < 150:
        raise ValueError(
            f"Client dataset contains only {total_rows} rows. "
            f"A minimum of 150 operational records is required for fine-tuning."
        )

    # Add standard calendar & ratio features
    clean_df = prepare_data(clean_df)

    unique_formats = sorted(clean_df["Business_Type"].dropna().unique().tolist())
    format_summary = "All formats" if len(unique_formats) > 1 else (unique_formats[0] if unique_formats else default_business_type)

    validation_summary = {
        "status": "valid",
        "total_rows": total_rows,
        "distinct_days": distinct_days,
        "date_range": {
            "start": str(unique_dates.min()),
            "end": str(unique_dates.max()),
        },
        "outlet_format": format_summary,
        "outlet_formats": unique_formats,
        "derived_labels": derived_labels,
        "recommended_span_met": distinct_days >= 56,
    }

    logger.info(
        "Client dataset successfully validated: %d rows across %d days (%s to %s)",
        total_rows,
        distinct_days,
        validation_summary["date_range"]["start"],
        validation_summary["date_range"]["end"],
    )
    return clean_df, validation_summary

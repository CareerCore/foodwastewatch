"""Data validation and feature preparation routines."""

import logging

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def prepare_data(df: pd.DataFrame) -> pd.DataFrame:
    """Parse dates, extract calendar features, and compute descriptive ratios.

    Args:
        df: Raw inventory DataFrame.

    Returns:
        Enriched DataFrame with calendar attributes and operational ratios.
    """
    df = df.copy()

    # Parse and validate dates
    df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
    initial_len = len(df)
    df = df.dropna(subset=["Date"]).copy()
    dropped_dates = initial_len - len(df)
    if dropped_dates > 0:
        logger.warning("Dropped %d records with unparseable dates", dropped_dates)

    # Calendar features
    df["Day_of_Week"] = df["Date"].dt.day_name()
    df["Weekday_Number"] = df["Date"].dt.day_of_week  # Monday = 0 ... Sunday = 6
    df["Is_Weekend"] = (df["Weekday_Number"] >= 5).astype(int)
    df["Month_Number"] = df["Date"].dt.month

    # Descriptive ratios (never to be used directly as predictive features in restricted scopes)
    df["Waste_Ratio"] = np.where(
        df["Purchase_Quantity"] > 0,
        df["Waste_Quantity"] / df["Purchase_Quantity"],
        np.nan,
    )
    df["Sell_Through_Rate"] = np.where(
        df["Purchase_Quantity"] > 0,
        df["Units_Sold"] / df["Purchase_Quantity"],
        0.0,
    )

    logger.info(
        "Data prepared: %d records from %s to %s",
        len(df),
        df["Date"].min().date(),
        df["Date"].max().date(),
    )
    return df

"""Centralized configuration, paths, seeds, feature schemas, and hyperparameters."""

# Unit label for all quantity text in the client view.
# Change to "kg" here to update every display in one place.
UNIT_LABEL = "units"

import os

# Prevent OpenBLAS/OpenMP threading deadlocks on Windows sandbox environments
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("VECLIB_MAXIMUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")

from pathlib import Path
from typing import Any, Dict, List

# Base filesystem paths
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
RAW_DATA_PATH = DATA_DIR / "raw" / "outlet_inventory_2025.csv"
DATA_DICTIONARY_PATH = DATA_DIR / "raw" / "data_dictionary.csv"
SAMPLES_DIR = DATA_DIR / "samples"
SAMPLE_PLAN_PATH = SAMPLES_DIR / "upcoming_week_plan.csv"
SAMPLE_CLIENT_HISTORY_PATH = SAMPLES_DIR / "saffron_cedar_kitchens_8weeks.csv"
SAMPLE_CLIENT_HISTORY_52W_PATH = SAMPLES_DIR / "saffron_cedar_kitchens_52weeks.csv"

LIVE_DATA_DIR = DATA_DIR / "live"
DAILY_LOGS_PATH = LIVE_DATA_DIR / "daily_logs.csv"
CLIENTS_DATA_DIR = DATA_DIR / "clients"
ACTIVE_CLIENT_PATH = CLIENTS_DATA_DIR / "active.json"

MODELS_DIR = BASE_DIR / "models"
CLIENTS_MODELS_DIR = MODELS_DIR / "clients"
REPORTS_DIR = BASE_DIR / "reports"
FIGURES_DIR = REPORTS_DIR / "figures"
DOCS_DIR = BASE_DIR / "docs"
WEB_DIR = BASE_DIR / "web"

# Random state & reproducibility
RANDOM_STATE = 42

# Operational parameters
SERVICE_LEVEL = 0.90
DEFAULT_CLIENT_SERVICE_LEVEL = 0.80
ALLOWED_CLIENT_SERVICE_LEVELS: List[float] = [0.70, 0.75, 0.80, 0.85, 0.90, 0.95]
TEST_SIZE = 0.20

# Automatic cushion nudge parameters
ADJUST_WINDOW_DAYS = 14
ADJUST_MIN_DAYS = 7
ADJUST_STEP_PTS = 2
ADJUST_MAX_PTS = 10
ADJUST_TOLERANCE_PTS = 10
ADJUST_COOLDOWN_DAYS = 7

# Categorical options & domains
BUSINESS_TYPES: List[str] = ["Restaurant", "Cafeteria", "Cloud Kitchen", "Supermarket"]
FOOD_CATEGORIES: List[str] = [
    "Bakery",
    "Dairy",
    "Fruits",
    "Meat",
    "Prepared Food",
    "Vegetables",
]
WEATHER_TYPES: List[str] = ["Sunny", "Rainy", "Cloudy", "Hot"]
PROMOTION_OPTIONS: List[str] = ["No", "Yes"]
LABELS: List[str] = ["Low", "Medium", "High"]
DAY_ORDER: List[str] = [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
]

# Run modes & tuning budgets
SETTINGS: Dict[str, Dict[str, Any]] = {
    "QUICK": {
        "trees": 100,
        "search_iterations": 6,
        "cv_folds": 3,
        "tree_options": [100, 200],
    },
    "EXTENSIVE": {
        "trees": 300,
        "search_iterations": 20,
        "cv_folds": 4,
        "tree_options": [200, 300, 400],
    },
}

# Required columns in raw dataset
REQUIRED_COLUMNS: List[str] = [
    "Inventory_ID",
    "Date",
    "Business_Type",
    "Food_Category",
    "Purchase_Quantity",
    "Units_Sold",
    "Remaining_Stock",
    "Shelf_Life_Days",
    "Storage_Temperature",
    "Daily_Demand",
    "Promotion",
    "Weather",
    "Waste_Quantity",
    "Waste_Reason",
    "Donation_Made",
    "Waste_Level",
]

# Feature schema specifications
END_OF_DAY_FEATURES: List[str] = [
    "Business_Type",
    "Food_Category",
    "Purchase_Quantity",
    "Units_Sold",
    "Remaining_Stock",
    "Shelf_Life_Days",
    "Storage_Temperature",
    "Daily_Demand",
    "Promotion",
    "Weather",
    "Sell_Through_Rate",
]

PRE_PURCHASE_FEATURES: List[str] = [
    "Business_Type",
    "Food_Category",
    "Purchase_Quantity",
    "Shelf_Life_Days",
    "Promotion",
    "Weekday_Number",
    "Is_Weekend",
]

DEMAND_FEATURES: List[str] = [
    "Business_Type",
    "Food_Category",
    "Promotion",
    "Weekday_Number",
    "Is_Weekend",
]

# Leakage guard definitions
TARGET_DERIVED: List[str] = [
    "Waste_Quantity",
    "Waste_Ratio",
    "Waste_Reason",
    "Donation_Made",
    "Waste_Level",
]

AFTER_OPS_ONLY: List[str] = [
    "Units_Sold",
    "Remaining_Stock",
    "Daily_Demand",
    "Weather",
    "Storage_Temperature",
    "Sell_Through_Rate",
]

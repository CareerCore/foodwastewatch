# FoodWasteWatch — Technical Documentation

---

## 1. Purpose and Scope

This document describes the architecture, data schema, feature engineering, Random Forest models, client adaptation pipeline, verification tooling, and API/CLI interfaces of **FoodWasteWatch** for instructors and developers.

> **Distribution boundary:** The raw 2025 demonstration records (`data/raw/outlet_inventory_2025.csv`) and base-training source modules (`train.py`, `modeling.py`, `evaluation.py`, `splits.py`, `features.py`, `insights.py`, `report.py`, `tests/`, `scripts/`) are kept private and excluded from the shipped repository. Pre-trained base models (`models/*.joblib`, `models/manifest.json`) and the delivered client artifacts (`saffron_cedar_kitchens`) are shipped.

---

## 2. Architecture

- **Runtime Components:**
  - `main.py` — CLI entry point (`serve`, `onboard`, `refresh`, `update-from-logs`, `verify`, `history-study`, `evaluate`).
  - `foodwastewatch/api/app.py` & `schemas.py` — FastAPI application, Pydantic validation, static web serving.
  - `foodwastewatch/predict.py` — `ModelRegistry` loading base `.joblib` models at startup and client adapters on demand.
  - `foodwastewatch/planning.py` — Suggested order calculation (`forecast * (1 + effective_cushion)`).
  - `foodwastewatch/onboarding.py`, `adapt.py`, `history.py`, `data.py` — Client validation, strictly lagged history features, adapter tuning, cushion nudging, and monthly refresh.
  - `web/` — Single-page HTML/CSS/JS frontend with Chart.js.
- **Request-to-Answer Flow:** Browser/CLI sends JSON or CSV → FastAPI validates via Pydantic → `predict.py` checks `active.json` / `client` parameter → if client adapters exist and `decision == "tuned"`, routes through client adapter (`base_pred + lagged_history`), else uses base model → applies `buffer_pct + adjustment_pts` → returns JSON response.
- **View Switch:** Client vs Admin mode is a client-side UI switch (`App.setViewMode`) toggling `.client-only` and `.admin-only` CSS classes, not an authentication boundary.

---

## 3. Base Data

- **Size & Period:** `8,000` daily generated demonstration records spanning `2025-01-01` to `2025-12-31`, `16` columns (`data/raw/data_dictionary.csv`):

| Column | Type | Description | Approx Missing |
|---|---|---|---|
| `Inventory_ID` | string | Unique record ID (`INV000001`) | None |
| `Date` | string (`YYYY-MM-DD`) | Calendar date (`2025-01-01` to `2025-12-31`) | None |
| `Business_Type` | categorical | `Restaurant`, `Supermarket`, `Cafeteria`, `Cloud Kitchen` | None |
| `Food_Category` | categorical | `Fruits`, `Vegetables`, `Dairy`, `Bakery`, `Meat`, `Prepared Food` | None |
| `Purchase_Quantity` | integer | Units stocked for the day | None |
| `Units_Sold` | integer | Units sold (`<= Purchase_Quantity`) | None |
| `Remaining_Stock` | integer | `Purchase_Quantity - Units_Sold` | None |
| `Shelf_Life_Days` | float | Days before batch expiry | `~2.9%` |
| `Storage_Temperature` | float | Cold-storage temperature (°C) | `~2.3%` |
| `Daily_Demand` | float | Realized customer demand | `~2.6%` |
| `Promotion` | binary (`Yes`/`No`) | Active promotion flag | None |
| `Weather` | categorical | `Sunny`, `Rainy`, `Cloudy`, `Hot` | `~2.5%` |
| `Waste_Quantity` | integer | Units discarded (`<= Remaining_Stock`) | None |
| `Waste_Reason` | categorical | `Expired`, `Overproduction`, `Low Demand`, `Storage Issue`, `No Waste` | None |
| `Donation_Made` | binary (`Yes`/`No`) | Safe surplus donated flag | `~2.9%` |
| `Waste_Level` | categorical | Target tier: `Low`, `Medium`, `High` | None |

- **Derived Columns (`foodwastewatch/data.py`):** `Day_of_Week`, `Weekday_Number` (`0` = Monday … `6` = Sunday), `Is_Weekend` (`Weekday_Number >= 5`), `Month_Number`, `Waste_Ratio = Waste_Quantity / Purchase_Quantity`, `Sell_Through_Rate = Units_Sold / Purchase_Quantity`.
- **Fixed Waste-Level Thresholds (`foodwastewatch/onboarding.py`):** `Low` (`Waste_Ratio <= 0.02`), `Medium` (`0.02 < Waste_Ratio <= 0.09`), `High` (`Waste_Ratio > 0.09`).

---

## 4. Feature Groups and Leakage Control (`foodwastewatch/config.py`)

| Group | Exact Feature List |
|---|---|
| `DEMAND_FEATURES` | `Business_Type`, `Food_Category`, `Promotion`, `Weekday_Number`, `Is_Weekend` |
| `PRE_PURCHASE_FEATURES` | `Business_Type`, `Food_Category`, `Purchase_Quantity`, `Shelf_Life_Days`, `Promotion`, `Weekday_Number`, `Is_Weekend` |
| `END_OF_DAY_FEATURES` | `Business_Type`, `Food_Category`, `Purchase_Quantity`, `Units_Sold`, `Remaining_Stock`, `Shelf_Life_Days`, `Storage_Temperature`, `Daily_Demand`, `Promotion`, `Weather`, `Sell_Through_Rate` |

- **Forbidden Columns & Guard:** `TARGET_DERIVED` (`Waste_Quantity`, `Waste_Ratio`, `Waste_Reason`, `Donation_Made`, `Waste_Level`) is blocked from all models; `AFTER_OPS_ONLY` (`Units_Sold`, `Remaining_Stock`, `Storage_Temperature`, `Daily_Demand`, `Weather`, `Sell_Through_Rate`) is blocked from pre-purchase models; `Month_Number` is excluded from base demand/pre-purchase models to avoid overfitting single-year seasonality.

---

## 5. Splits (`reports/metrics.json`)

- **Chronological Split (`cutoff = 2025-10-20`):**
  - Train (`2025-01-01` to `2025-10-19`): `6,446` total rows (`6,276` demand rows).
  - Test (`2025-10-20` to `2025-12-31`): `1,554` total rows (`1,514` demand rows).
  - Used for Demand Forecaster, Pre-Purchase Risk Classifier, Pre-Purchase Waste Regressor, and End-of-Day Waste Regressor.
- **Stratified Split (`80/20`, `random_state = 42`):** `6,400` train / `1,600` test rows for End-of-Day Classifier (supplemented by chronological accuracy check `0.87`).

---

## 6. Preprocessing Pipeline

A scikit-learn `ColumnTransformer` fitted strictly on training folds:
- **Numeric columns:** `SimpleImputer(strategy="median")`.
- **Categorical columns:** `SimpleImputer(strategy="most_frequent")` followed by `OneHotEncoder(handle_unknown="ignore", sparse_output=False)`.

---

## 7. Base Models

All five base models use scikit-learn **Random Forest** estimators (`random_state = 42`). In `EXTENSIVE` mode: `RandomizedSearchCV` with `20` iterations, `4` CV folds, `tree_options = [200, 300, 400]`, `max_depth = [None, 8, 12, 16]`, `min_samples_leaf = [1, 2, 3, 5]`, `max_features = ["sqrt", 0.5, 1.0]`, and `class_weight = [None, "balanced_subsample"]` for classifiers. A tuned model replaces the untuned baseline **only if** its CV score strictly improves (`neg_mean_absolute_error` for regressors, `f1_macro` for classifiers).

| Model | Task | Features | Final Hyperparameters |
|---|---|---|---|
| `demand_forecaster.joblib` | Regression (`Daily_Demand`) | `DEMAND_FEATURES` | `n_estimators=400, max_depth=8, min_samples_leaf=3, max_features=0.5` |
| `pre_purchase_risk_classifier.joblib` | Classification (`Waste_Level`) | `PRE_PURCHASE_FEATURES` | `n_estimators=200, max_depth=12, min_samples_leaf=5, max_features=0.5, class_weight=balanced_subsample` |
| `waste_quantity_pre_purchase.joblib` | Regression (`Waste_Quantity`) | `PRE_PURCHASE_FEATURES` | Random Forest Regressor (CV-tuned) |
| `end_of_day_classifier.joblib` | Classification (`Waste_Level`) | `END_OF_DAY_FEATURES` | `n_estimators=200, max_depth=16, min_samples_leaf=2, max_features=1.0, class_weight=balanced_subsample` |
| `waste_quantity_after_ops.joblib` | Regression (`Waste_Quantity`) | `END_OF_DAY_FEATURES` | Random Forest Regressor (CV-tuned) |

---

## 8. Base Results (`reports/metrics.json`)

- **Demand Forecaster:** Test `MAE = 18.10`, `RMSE = 24.15`, `R² = 0.719` (`+50.52%` MAE improvement vs overall mean baseline `MAE = 36.59`, `R² = -0.001`; group mean baseline `MAE = 20.96`, `R² = 0.619`).
- **Pre-Purchase Risk Classifier:** Test `Accuracy = 0.589`, `Macro F1 = 0.534` (vs majority baseline `Accuracy = 0.539`, `Macro F1 = 0.233`). Per-class F1: `Low = 0.73`, `Medium = 0.44`, `High = 0.44`.
- **Pre-Purchase Waste Regressor:** Test `MAE = 4.13`, `RMSE = 7.80`, `R² = 0.692` (vs mean baseline `MAE = 6.56`, `R² = 0.000`).
- **End-of-Day Classifier:** Test `Accuracy = 0.900`, `Macro F1 = 0.876` (vs baseline `Accuracy = 0.541`, `Macro F1 = 0.234`; time-ordered check `0.870`).
- **End-of-Day Waste Regressor:** Test `MAE = 1.06`, `RMSE = 3.79`, `R² = 0.927`.

---

## 9. Safety Buffer Maths

- **Relative Error:** For each out-of-fold validation row, `e = (actual_demand - forecast) / max(forecast, 1.0)`.
- **Buffer:** `buffer_fraction = max(0.0, percentile(e, service_level * 100))`, `buffer_pct = buffer_fraction * 100`.
- **Suggested Quantity:** `round(max(0, forecast * (1 + buffer_fraction + adjustment_pts / 100)))`.
- **Base Buffer (`models/manifest.json`):** At `service_level = 0.90`, `safety_buffer_pct = 27.66%` (`0.2766`), achieving `91.08%` test coverage and `31.16` average surplus units.

---

## 10. Client Layer (`onboarding.py`, `adapt.py`, `history.py`)

- **Validation Rules:** Requires `Date`, `Food_Category`, `Purchase_Quantity`, `Units_Sold`, `Waste_Quantity`; non-negative integers/floats; `Units_Sold <= Purchase_Quantity`; `Units_Short > 0` requires `Units_Sold == Purchase_Quantity`; `Daily_Demand = Units_Sold + Units_Short` when blank; minimum `28` distinct days (`56` recommended). Multi-format files set `outlet_format = "All formats"`.
- **Strictly Lagged History Features (`history.py`):** Computed per `(Business_Type, Food_Category)` (or `Food_Category`) using only rows with calendar date `< t`:
  - `hist_demand_14d_mean` — 14-day rolling mean of lagged `Daily_Demand`
  - `hist_waste_ratio_14d_mean` — 14-day rolling mean of lagged `Waste_Ratio`
  - `hist_sell_through_14d_mean` — 14-day rolling mean of lagged `Sell_Through_Rate`
  - `hist_purchase_7d_mean` — 7-day rolling mean of lagged `Purchase_Quantity`
  - `hist_weekday_demand_mean` — expanding prior mean of `Daily_Demand` on the same `Weekday_Number`
- **Held-Out Split:** Time-ordered `75%` train / `25%` held-out (`6,552` train / `2,184` held-out rows across `364` days for `saffron_cedar_kitchens`).
- **Three Adapted Layers & CV Gate:**
  1. `demand_adapter.joblib` — residual RF predicting `(Daily_Demand - base_forecast)` from `DEMAND_FEATURES + base_forecast + HISTORY_FEATURE_COLUMNS`. Kept if CV MAE improves (`10.872` vs `16.476`; held-out MAE `10.681`, `R² = 0.872`, `89.9%` accuracy).
  2. `risk_adapter.joblib` — RF classifier on `PRE_PURCHASE_FEATURES + [base_prob_Low, base_prob_Medium, base_prob_High] + HISTORY_FEATURE_COLUMNS`. Kept if CV Macro F1 improves (`0.400` vs `0.282`; held-out accuracy `67.2%`, Macro F1 `0.403`).
  3. `waste_adapter.joblib` — RF regressor on `PRE_PURCHASE_FEATURES + base_predicted_waste + HISTORY_FEATURE_COLUMNS`. Kept if CV MAE improves (`1.227` vs `3.604`; held-out MAE `1.207`, `R² = 0.655`).
- **Per-Client Service Level & Buffer:** Default `0.80` (`[0.70, 0.75, 0.80, 0.85, 0.90, 0.95]`). Computed from out-of-fold validation errors inside the training split and saved to `validation_relative_errors.csv` (keeps base buffer if `< 100` validation rows). At `0.80`, `saffron_cedar_kitchens` has `buffer_pct = 10.76%` and `81.6%` held-out coverage.
- **Saved Per-Client Files:**
  - `models/clients/<slug>/profile.json`, `demand_adapter.joblib`, `risk_adapter.joblib`, `waste_adapter.joblib`
  - `data/clients/<slug>/history.csv` (cleaned operational columns)
  - `data/clients/<slug>/validation_relative_errors.csv` (`Date, Business_Type, Food_Category, actual_demand, oof_forecast, rel_error`)
  - `data/clients/<slug>/heldout_predictions.csv` (`Date, Business_Type, Food_Category, actual_demand, base_forecast, tuned_forecast, suggested_order, actual_waste_units, predicted_waste_units, actual_risk_level, predicted_risk_level, prob_Low, prob_Medium, prob_High`)
  - `data/clients/<slug>/cushion_adjustments.json` (`adjustments, last_changed, history`)

---

## 11. Verification & Learning Curve (`main.py verify`, `history-study`)

- **`python main.py verify --client saffron_cedar_kitchens`:** Independently recomputes all `44` reliability metrics from `heldout_predictions.csv` and `validation_relative_errors.csv` (buffer %, demand MAE, naive MAE, demand accuracy %, coverage %, avg extra units, risk accuracy %, mode accuracy %, high counts, and all 6×5 per-category metrics) and asserts exact match with `profile.json` (`44/44 PASS`).
- **`history-study` (`reports/learning_curve.json`):** Evaluates `8`, `16`, `26`, and `39` trailing weeks against the identical `91`-day (`2,184`-row) held-out period at `80%` service level:

| Weeks | Training Rows | Buffer % | Demand Acc % | Tuned MAE | Naive MAE | Coverage % | Extra Units | Risk Acc % | Mode Acc % |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `8` | `1,344` | `11.7%` | `89.6%` | `11.02` | `16.07` | `83.7%` | `17.7` | `67.7%` | `81.4%` |
| `16` | `2,688` | `11.32%` | `89.8%` | `10.87` | `16.02` | `82.6%` | `17.4` | `67.6%` | `81.4%` |
| `26` | `4,368` | `10.55%` | `89.9%` | `10.74` | `16.01` | `81.5%` | `16.8` | `66.2%` | `81.4%` |
| `39` | `6,552` | `10.77%` | `89.9%` | `10.68` | `16.00` | `81.5%` | `16.8` | `67.2%` | `81.4%` |

---

## 12. Run-Out Tracking and the Cushion Rule

- **Log Storage (`data/live/daily_logs.csv`):** Single CSV with columns `entry_id, client_slug, outlet_name, Date, Business_Type, Food_Category, Purchase_Quantity, Units_Sold, Remaining_Stock, Waste_Quantity, Units_Short, Waste_Reason, Promotion, Daily_Demand, Shelf_Life_Days, saved_at`.
- **Constants (`config.py`):** `ADJUST_WINDOW_DAYS = 14`, `ADJUST_MIN_DAYS = 7`, `ADJUST_STEP_PTS = 2`, `ADJUST_MAX_PTS = 10`, `ADJUST_TOLERANCE_PTS = 10`, `ADJUST_COOLDOWN_DAYS = 7`.
- **Rule (`evaluate_and_nudge_cushion`):** Per category over the trailing 14 days (if `>= 7` logged days and not within 7-day cooldown):
  - If `miss_rate > (1 - service_level) + 0.10`: `new_adj = min(10, old_adj + 2)`.
  - Else if `miss_rate < (1 - service_level) - 0.10` AND window waste rate `> historical category waste rate`: `new_adj = max(-10, -floor(buffer_pct), old_adj - 2)`.
  - Effective cushion floor: `buffer_pct + new_adj >= 0`. Reset to `0` on service-level change or monthly refresh.

---

## 13. Monthly Refresh

- **Eligibility (`check_client_update_available`):** `days_elapsed >= 28` since `adaptation_date` **AND** `new_logged_days >= 7` after `data_period.end`. Enforced in `/update-check`, Admin banner, auto-update on daily log save, and `python main.py refresh --all`.
- **Steps:** Merges client rows from `daily_logs.csv` into `history.csv` (deduped on `(Date, Business_Type, Food_Category)`, logged rows win), archives used rows to `data/live/archive/<slug>_<YYYY-MM>.csv`, removes them from `daily_logs.csv`, re-runs adaptation, appends to `update_history` in `profile.json`, and resets cushion adjustments.

---

## 14. Views and the Active Client

`data/clients/active.json` stores `active_client`, `client_slug`, and `client_name`. Client view reads the active client automatically and hides `.admin-only` elements; Admin view exposes Client Setup, service-level controls, refresh controls, and base-model diagnostics. Switching views is UI-only and provides no authentication.

---

## 15. API Reference (`foodwastewatch/api/app.py`)

| Method | Path | Purpose | Main Request Fields | Main Response Fields |
|---|---|---|---|---|
| `GET` | `/api/health` | Service health check | — | `status`, `models_loaded`, `service_level` |
| `GET` | `/api/meta` | Metadata and manifest | — | `business_types`, `food_categories`, `weather_types`, `labels`, `manifest` |
| `POST` | `/api/demand/forecast` | Single-row demand & order | `date`, `business_type`, `food_category`, `promotion`, `client` | `predicted_demand`, `suggested_quantity`, `expected_waste_units`, `buffer_pct`, `model_used` |
| `POST` | `/api/demand/plan` | Full-category daily plan | `date`, `business_type`, `category_promotions`, `client` | `items`, `total_forecast`, `total_suggested_quantity`, `buffer_pct` |
| `GET` | `/api/demand/plan` | Query-param daily plan | `date`, `business_type`, `promotions`, `client` | `items`, `total_forecast`, `total_suggested_quantity`, `buffer_pct` |
| `POST` | `/api/demand/batch` | Weekly batch planning (<=500) | `items` (`date`, `business_type`, `food_category`, `promotion`), `client` | `success`, `total_rows`, `error_count`, `errors`, `results` |
| `POST` | `/api/waste/risk` | Pre-purchase risk check | `date`, `business_type`, `food_category`, `planned_quantity`, `shelf_life_days`, `promotion`, `client` | `risk_level`, `class_probabilities`, `expected_waste_units`, `reliability_note` |
| `POST` | `/api/waste/review` | End-of-day waste review | `business_type`, `food_category`, `purchase_quantity`, `units_sold`, `remaining_stock`, `shelf_life_days`, `storage_temperature`, `daily_demand`, `promotion`, `weather` | `waste_level`, `class_probabilities`, `expected_waste_units`, `sell_through_rate` |
| `POST` | `/api/log/daily` | Save daily shift log | `date`, `client`, `business_type`, `rows` (`purchase_quantity`, `units_sold`, `waste_quantity`, `units_short`, `waste_reason`, `promotion`), `replace` | `success`, `total_logged`, `entry_id`, `conflict`, `auto_updated`, `cushion_changes` |
| `GET` | `/api/log/recent` | Recent logged rows | `limit` (query) | `total_records`, `entries` |
| `DELETE` | `/api/log/day/{entry_id}` | Delete logged day | `entry_id` (path) | `success`, `deleted_rows` |
| `GET` | `/api/log/yesterday-purchases` | Prefill prior purchases | `date`, `business_type`, `client` | `found`, `quantities` |
| `POST` | `/api/client/onboard` | Onboard client CSV | `client_name`, `outlet_format`, `file` (multipart) | `success`, `validation`, `profile` |
| `GET` | `/api/active-client` | Get active client | — | `active_client`, `client_slug`, `client_name` |
| `PUT` | `/api/active-client` | Set active client | `client_slug` | `active_client`, `client_slug`, `client_name` |
| `GET` | `/api/clients` | List configured clients | — | `clients` |
| `GET` | `/api/client/{slug}` | Client profile | `slug` (path) | `profile` |
| `GET` | `/api/client/{slug}/summary` | Overview reliability & trends | `slug` (path) | `client_reliability`, `live_facts`, `weekly_waste_trend`, `accuracy_over_time` |
| `GET` | `/api/client/{slug}/insights` | Client chart data | `slug` (path) | `waste_by_outlet`, `waste_by_category`, `weekday_demand`, `weekly_trend` |
| `GET` | `/api/client/{slug}/update-check` | Monthly refresh check | `slug` (path) | `update_available`, `days_elapsed`, `new_logged_days`, `reason` |
| `GET` | `/api/client/{slug}/shortfall` | 14d/28d shortfall & nudges | `slug` (path) | `last_14_days`, `last_28_days`, `recent_adjustments` |
| `PUT` | `/api/client/{slug}/service-level` | Apply service level | `service_level` (`0.70–0.95`) | `success`, `profile`, `message` |
| `POST` | `/api/client/{slug}/update-from-logs` | Refresh from logs | `slug` (path) | `success`, `profile`, `message` |
| `POST` | `/api/client/{slug}/auto-update-toggle` | Toggle auto-update | `enabled` (bool) | `success`, `auto_update_enabled` |
| `POST` | `/api/client/{slug}/refresh` | Trigger monthly refresh | `slug` (path) | `success`, `profile`, `message` |
| `DELETE` | `/api/client/{slug}` | Delete client | `slug` (path) | `success`, `message` |
| `GET` | `/api/insights` | Base insights JSON | — | `reports/insights.json` contents |
| `GET` | `/api/report` | Base metrics JSON | — | `reports/metrics.json` contents |
| `GET` | `/api/learning-curve` | Learning curve JSON | — | `reports/learning_curve.json` contents |
| `GET` | `/api/dictionary` | Data dictionary rows | — | List of column specs |
| `GET` | `/`, `/index.html` | Serve web UI | — | HTML page |

---

## 16. CLI Reference (`main.py`)

| Command | Arguments | Purpose |
|---|---|---|
| `serve` | `--port` (8000), `--host` (127.0.0.1) | Launch FastAPI server |
| `onboard` | `--client`, `--format` (Restaurant), `--file` | Onboard client CSV and tune adapters |
| `refresh` | `--client` or `--all` | Refresh eligible clients (`>=28d` & `>=7` new days for `--all`) |
| `update-from-logs` | `--client` | Alias for `refresh --client` |
| `verify` | `--client` | Recompute and verify 44 reliability checks vs `profile.json` |
| `history-study` | `--file` (optional 52w CSV) | Run 8/16/26/39-week learning curve study |
| `evaluate` | — | Print base metrics from `reports/metrics.json` |
| `train`, `report` | `--mode` (train only) | Print `"Base model training is not part of this distribution."` when training modules are absent |

---

## 17. Data and Model Folders

- **Tracked:** `models/*.joblib` & `manifest.json` (base models), `models/clients/saffron_cedar_kitchens/` (client adapters & `profile.json`), `data/clients/active.json` & `data/clients/saffron_cedar_kitchens/` (`history.csv`, `heldout_predictions.csv`, `validation_relative_errors.csv`, `cushion_adjustments.json`), `data/raw/data_dictionary.csv`, `data/samples/`, `reports/*.json`, `web/`.
- **Local-only (gitignored):** `data/raw/outlet_inventory_2025.csv`, `data/live/` (`daily_logs.csv`, `archive/`), other `data/clients/*` and `models/clients/*`, base-training modules, `scripts/`, `tests/`, `requirements-dev.txt`, `reports/figures/`.

---

## 18. Reproducibility

- Fixed seed `RANDOM_STATE = 42`.
- Pinned runtime dependencies in `requirements.txt`: `fastapi==0.165.0`, `uvicorn==0.54.0`, `pydantic==2.14.4`, `python-multipart==0.0.34`, `pandas==3.1.1`, `numpy==2.5.5`, `scikit-learn==1.9.1`, `joblib==1.6.0`.
- Saved `.joblib` models were serialized under `scikit-learn==1.9.1` and `Python 3.12.10`.

---

## 19. Testing and Quality Controls (Local Only)

Local `tests/` (excluded from the shipped repo) cover data validation, chronological/stratified splits, feature leakage guards, planning/buffer maths, history lag isolation, client onboarding, daily logging, cushion nudging, and API endpoints (`48 passed` locally), alongside `python main.py verify --client saffron_cedar_kitchens` (`44/44 PASS`).

---

## 20. Limitations

- Evaluated on generated demonstration records rather than live POS feeds.
- No seasonality or holiday features in demand models.
- Early waste warning has only `4` actual `High` cases in the 91-day held-out set (`too_few_high_cases = true`).
- Client/Admin toggle has no authentication or per-outlet access control.

---

## 21. Roadmap

1. **Seasonality from real records:** Add month/holiday features once multi-year live client histories are available.
2. **Per-client login & RBAC:** Replace the UI view switch with authenticated user accounts and outlet-level permissions.

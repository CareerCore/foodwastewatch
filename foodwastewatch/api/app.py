"""FastAPI application providing operational prediction services and dashboard assets."""

import csv
import datetime
import io
import json
import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import pandas as pd
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from foodwastewatch.adapt import (
    apply_client_service_level,
    check_client_update_available,
    compute_client_insights,
    compute_client_outlet_summary,
    compute_client_shortfall_report,
    count_new_logged_days,
    delete_client,
    evaluate_and_nudge_cushion,
    get_active_client,
    get_client_profile,
    list_onboarded_clients,
    set_active_client,
    set_client_auto_update,
    slugify_client_name,
    tune_and_evaluate_client,
    update_client_from_logs,
)
from foodwastewatch.api.schemas import (
    ActiveClientRequest,
    ActiveClientResponse,
    AutoUpdateToggleRequest,
    BatchPlanningItem,
    BatchPlanningRequest,
    BatchPlanningResponse,
    ClientActionResponse,
    ClientDetailResponse,
    ClientListResponse,
    ClientOutletSummaryResponse,
    ClientSummary,
    DailyLogCreate,
    DailyLogDayRequest,
    DailyLogEntryGroup,
    DailyLogResponse,
    DemandForecastRequest,
    DemandForecastResponse,
    DemandPlanRequest,
    DemandPlanResponse,
    HealthResponse,
    MetaResponse,
    RecentLogsResponse,
    ServiceLevelRequest,
    WasteReviewRequest,
    WasteReviewResponse,
    WasteRiskRequest,
    WasteRiskResponse,
)
from foodwastewatch.config import (
    BUSINESS_TYPES,
    DAILY_LOGS_PATH,
    DATA_DICTIONARY_PATH,
    DEFAULT_CLIENT_SERVICE_LEVEL,
    FOOD_CATEGORIES,
    LABELS,
    LIVE_DATA_DIR,
    REPORTS_DIR,
    SAMPLES_DIR,
    WEATHER_TYPES,
    WEB_DIR,
)
from foodwastewatch.onboarding import validate_and_clean_client_data
from foodwastewatch.predict import (
    predict_demand_batch,
    predict_demand_forecast,
    predict_demand_plan,
    predict_waste_review,
    predict_waste_risk,
    registry,
)

logger = logging.getLogger(__name__)

DAILY_LOGS_COLUMNS = [
    "entry_id",
    "client_slug",
    "outlet_name",
    "Date",
    "Business_Type",
    "Food_Category",
    "Purchase_Quantity",
    "Units_Sold",
    "Remaining_Stock",
    "Waste_Quantity",
    "Units_Short",
    "Waste_Reason",
    "Promotion",
    "Daily_Demand",
    "Shelf_Life_Days",
    "saved_at",
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Pre-warm model registry on startup if model files are present."""
    logger.info("Initializing FoodWasteWatch application...")
    if registry.is_trained():
        try:
            _ = registry.manifest
            logger.info("Model artifacts verified and cached in memory.")
        except Exception as e:
            logger.warning("Error pre-warming models: %s", e)
    else:
        logger.warning(
            "Trained models not detected. Run 'python main.py train' to build model artifacts."
        )
    yield
    logger.info("Shutting down FoodWasteWatch application.")


app = FastAPI(
    title="FoodWasteWatch — Perishable Demand & Waste Planning API",
    description="Operational decision support API prepared for Saffron & Cedar Kitchens.",
    version="1.0.0",
    lifespan=lifespan,
)

# Enable CORS for local testing and web access
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RuntimeError)
async def runtime_exception_handler(request: Request, exc: RuntimeError):
    """Handle missing model artifact errors gracefully."""
    logger.error("Runtime error handling request: %s", exc)
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": str(exc), "code": "MODELS_NOT_READY"},
    )


@app.exception_handler(ValueError)
async def value_error_handler(request: Request, exc: ValueError):
    """Handle data validation and boundary errors."""
    logger.warning("Validation error: %s", exc)
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": str(exc), "code": "VALIDATION_ERROR"},
    )


# ---------------------------------------------------------
# API Endpoints
# ---------------------------------------------------------


@app.get("/api/health", response_model=HealthResponse)
def get_health() -> HealthResponse:
    """System health check and model loading readiness probe."""
    return HealthResponse(
        status="healthy",
        models_loaded=registry.is_trained(),
        version="1.0.0",
        timestamp=datetime.datetime.now(datetime.timezone.utc).isoformat(),
    )


@app.get("/api/meta", response_model=MetaResponse)
def get_metadata() -> MetaResponse:
    """Client metadata, categorical options, and operational parameters."""
    buffer_pct = 27.7
    run_mode = "EXTENSIVE"
    date_range = {"start": "2025-01-01", "end": "2025-12-31"}

    if registry.is_trained():
        m = registry.manifest
        buffer_pct = m.get("safety_buffer_pct", buffer_pct)
        run_mode = m.get("run_mode", run_mode)
        date_range = m.get("date_range", date_range)

    return MetaResponse(
        display_name="FoodWasteWatch — Perishable Demand & Waste Planning",
        client="Saffron & Cedar Kitchens",
        business_types=BUSINESS_TYPES,
        food_categories=FOOD_CATEGORIES,
        weather_types=WEATHER_TYPES,
        labels=LABELS,
        safety_buffer_pct=buffer_pct,
        run_mode=run_mode,
        date_range=date_range,
    )


@app.post("/api/demand/forecast", response_model=DemandForecastResponse)
def post_demand_forecast(payload: DemandForecastRequest) -> DemandForecastResponse:
    """Daily customer demand forecast and suggested purchase quantity."""
    res = predict_demand_forecast(
        date=payload.date,
        business_type=payload.business_type,
        food_category=payload.food_category,
        promotion=payload.promotion,
        client=payload.client,
    )
    return DemandForecastResponse(**res)


@app.post("/api/demand/plan", response_model=DemandPlanResponse)
def post_demand_plan(payload: DemandPlanRequest) -> DemandPlanResponse:
    """Full outlet purchase plan covering all 6 perishable food categories."""
    res = predict_demand_plan(
        date=payload.date,
        business_type=payload.business_type,
        category_promotions=payload.category_promotions,
        client=payload.client,
    )
    return DemandPlanResponse(**res)


@app.get("/api/demand/plan", response_model=DemandPlanResponse)
def get_demand_plan(
    date: str = Query(..., description="Target date (YYYY-MM-DD)"),
    business_type: str = Query("Restaurant", description="Outlet format"),
    client: Optional[str] = Query(None, description="Client slug"),
) -> DemandPlanResponse:
    """Convenience GET endpoint for full outlet purchase planning."""
    res = predict_demand_plan(
        date=date,
        business_type=business_type,
        category_promotions=None,
        client=client,
    )
    return DemandPlanResponse(**res)


@app.post("/api/demand/batch", response_model=BatchPlanningResponse)
def post_demand_batch(payload: BatchPlanningRequest) -> BatchPlanningResponse:
    """Process up to 500 planning records with comprehensive row validation."""
    raw_dicts = [item.model_dump() for item in payload.items]
    res = predict_demand_batch(raw_dicts, client=payload.client)
    return BatchPlanningResponse(**res)


@app.post("/api/waste/risk", response_model=WasteRiskResponse)
def post_waste_risk(payload: WasteRiskRequest) -> WasteRiskResponse:
    """Pre-purchase risk classification and expected waste unit estimation."""
    res = predict_waste_risk(
        date=payload.date,
        business_type=payload.business_type,
        food_category=payload.food_category,
        planned_quantity=payload.planned_quantity,
        shelf_life_days=payload.shelf_life_days,
        promotion=payload.promotion,
        client=payload.client,
    )
    return WasteRiskResponse(**res)


@app.post("/api/waste/review", response_model=WasteReviewResponse)
def post_waste_review(payload: WasteReviewRequest) -> WasteReviewResponse:
    """End-of-Day operational review assessing waste level and loss volume."""
    res = predict_waste_review(
        business_type=payload.business_type,
        food_category=payload.food_category,
        purchase_quantity=payload.purchase_quantity,
        units_sold=payload.units_sold,
        remaining_stock=payload.remaining_stock,
        shelf_life_days=payload.shelf_life_days,
        storage_temperature=payload.storage_temperature,
        daily_demand=payload.daily_demand,
        promotion=payload.promotion,
        weather=payload.weather,
        client=payload.client,
    )
    return WasteReviewResponse(**res)


# ---------------------------------------------------------
# Daily Waste Log Endpoints (Single-Day & Full Day-Level)
# ---------------------------------------------------------


@app.post("/api/log/daily", response_model=DailyLogResponse)
def post_daily_log(payload: Dict[str, Any]) -> DailyLogResponse:
    """Log shift waste figures into live store audit record.
    Supports either full-day payload (rows: [...]) or single-row payload.
    """
    LIVE_DATA_DIR.mkdir(parents=True, exist_ok=True)
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    entry_id = f"entry_{uuid.uuid4().hex[:8]}"

    # Check if payload is a multi-row day request or single row
    if "rows" in payload and isinstance(payload["rows"], list):
        date_str = str(payload.get("date", "")).strip()
        client_slug = (
            str(payload.get("client_slug") or payload.get("client") or "unassigned")
            .strip()
            .lower()
            or "unassigned"
        )
        outlet_name = str(payload.get("outlet_name", "")).strip()
        business_type = str(payload.get("business_type", "Restaurant")).strip()
        replace = bool(payload.get("replace", False))
        input_rows = payload.get("rows", [])

        # Validate date
        try:
            _ = datetime.date.fromisoformat(date_str)
        except ValueError:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "success": False,
                    "message": f"Invalid date format '{date_str}'. Expected YYYY-MM-DD.",
                    "total_logged": 0,
                    "conflict": False,
                    "existing_categories": [],
                    "errors": [{"row": 0, "error": f"Invalid date format '{date_str}'"}],
                },
            )

        valid_records: List[Dict[str, Any]] = []
        row_errors: List[Dict[str, Any]] = []

        for idx, r in enumerate(input_rows):
            cat = str(r.get("food_category", "")).strip()
            p_val = r.get("purchase_quantity")
            s_val = r.get("units_sold")
            w_val = r.get("waste_quantity")
            us_val = r.get("units_short", 0)

            # Check if row is completely empty -> skip
            if p_val in (None, "", 0) and s_val in (None, "", 0) and w_val in (None, "", 0) and us_val in (None, "", 0):
                continue

            try:
                p_qty = int(p_val) if p_val is not None and p_val != "" else 0
                s_qty = int(s_val) if s_val is not None and s_val != "" else 0
                w_qty = int(w_val) if w_val is not None and w_val != "" else 0
                u_short = float(us_val) if us_val is not None and us_val != "" else 0.0
            except (ValueError, TypeError):
                row_errors.append({"category": cat, "error": "Quantities must be valid non-negative numbers."})
                continue

            if p_qty < 0 or s_qty < 0 or w_qty < 0 or u_short < 0:
                row_errors.append({"category": cat, "error": "Quantities cannot be negative."})
                continue

            if s_qty > p_qty:
                row_errors.append({"category": cat, "error": f"Units sold ({s_qty}) exceeds purchased units ({p_qty})."})
                continue

            if u_short > 0 and s_qty != p_qty:
                row_errors.append({"category": cat, "error": f"Units short ({u_short}) > 0 requires units sold ({s_qty}) to equal purchased ({p_qty})."})
                continue

            rem_stock = p_qty - s_qty
            if w_qty > rem_stock:
                row_errors.append({"category": cat, "error": f"Waste units ({w_qty}) exceeds remaining stock ({rem_stock})."})
                continue

            promo = "Yes" if str(r.get("promotion", "No")).strip().lower() in ("yes", "1", "true") else "No"
            d_dem = float(r["daily_demand"]) if r.get("daily_demand") not in (None, "") else (s_qty + u_short)
            s_life = float(r["shelf_life_days"]) if r.get("shelf_life_days") not in (None, "") else None
            reason = str(r.get("waste_reason", "No Waste")).strip() or "No Waste"

            valid_records.append({
                "entry_id": entry_id,
                "client_slug": client_slug,
                "outlet_name": outlet_name,
                "Date": date_str,
                "Business_Type": business_type,
                "Food_Category": cat,
                "Purchase_Quantity": p_qty,
                "Units_Sold": s_qty,
                "Remaining_Stock": rem_stock,
                "Waste_Quantity": w_qty,
                "Units_Short": u_short,
                "Waste_Reason": reason,
                "Promotion": promo,
                "Daily_Demand": d_dem,
                "Shelf_Life_Days": s_life if s_life is not None else "",
                "saved_at": now_iso,
            })

        if row_errors:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "success": False,
                    "message": "Validation failed on one or more category rows.",
                    "total_logged": 0,
                    "conflict": False,
                    "existing_categories": [],
                    "errors": row_errors,
                },
            )

        if not valid_records:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "success": False,
                    "message": "At least one category row must be filled.",
                    "total_logged": 0,
                    "conflict": False,
                    "existing_categories": [],
                    "errors": [{"error": "No category data filled"}],
                },
            )

        # Check duplicate records if not replacing
        new_cats = set(r["Food_Category"] for r in valid_records)
        existing_rows: List[Dict[str, Any]] = []
        conflicting_cats: List[str] = []

        if DAILY_LOGS_PATH.exists():
            with open(DAILY_LOGS_PATH, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    existing_rows.append(row)
                    row_client = row.get("client_slug") or row.get("Client", "")
                    if (
                        str(row.get("Date", "")).strip() == date_str
                        and row_client.strip().lower() == client_slug
                        and row.get("Food_Category", "") in new_cats
                    ):
                        conflicting_cats.append(row["Food_Category"])

        if conflicting_cats and not replace:
            return DailyLogResponse(
                success=False,
                conflict=True,
                existing_categories=conflicting_cats,
                message=f"A record for {date_str} already exists for {', '.join(conflicting_cats)}. Replace them?",
                total_logged=len(existing_rows),
            )

        # Write or replace
        final_rows = []
        if replace and existing_rows:
            for row in existing_rows:
                row_client = row.get("client_slug") or row.get("Client", "")
                is_replaced = (
                    str(row.get("Date", "")).strip() == date_str
                    and row_client.strip().lower() == client_slug
                    and row.get("Food_Category", "") in new_cats
                )
                if not is_replaced:
                    final_rows.append(row)
        else:
            final_rows = list(existing_rows)

        final_rows.extend(valid_records)

        with open(DAILY_LOGS_PATH, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=DAILY_LOGS_COLUMNS)
            writer.writeheader()
            for r in final_rows:
                writer.writerow({col: r.get(col, "") for col in DAILY_LOGS_COLUMNS})

        # Check learning trigger & automatic cushion nudge
        auto_updated = False
        cushion_changes: List[Dict[str, Any]] = []
        if client_slug != "unassigned":
            cushion_changes = evaluate_and_nudge_cushion(client_slug)
            prof = get_client_profile(client_slug)
            upd_check = check_client_update_available(client_slug)
            if prof and prof.get("auto_update_enabled", False) and upd_check.get("update_available", False):
                try:
                    update_client_from_logs(client_slug)
                    registry.clear_client_cache(client_slug)
                    auto_updated = True
                    logger.info(
                        "Automatically updated models for client '%s' (%dd elapsed, %d new logged days)",
                        client_slug,
                        upd_check.get("days_elapsed", 0),
                        upd_check.get("new_logged_days", 0),
                    )
                except Exception as exc:
                    logger.warning("Auto-update failed for %s: %s", client_slug, exc)

        return DailyLogResponse(
            success=True,
            message="Daily shift waste sheet recorded successfully. Entries are stored to keep your tuned estimates current.",
            total_logged=len(final_rows),
            entry_id=entry_id,
            auto_updated=auto_updated,
            cushion_changes=cushion_changes,
        )

    else:
        # Backward-compatible single-row flow
        entry = DailyLogCreate(**payload)
        if entry.units_sold > entry.purchase_quantity:
            raise ValueError(
                f"units_sold ({entry.units_sold}) cannot exceed purchase_quantity ({entry.purchase_quantity})."
            )
        u_short = float(entry.units_short or 0.0)
        if u_short < 0:
            raise ValueError("units_short cannot be negative.")
        if u_short > 0 and entry.units_sold != entry.purchase_quantity:
            raise ValueError("units_short > 0 requires units_sold to equal purchase_quantity.")

        rem_stock = entry.purchase_quantity - entry.units_sold
        if entry.waste_quantity > rem_stock:
            raise ValueError(
                f"waste_quantity ({entry.waste_quantity}) cannot exceed remaining_stock ({rem_stock})."
            )

        client_slug = (entry.client or "unassigned").strip().lower()
        record = {
            "entry_id": entry_id,
            "client_slug": client_slug,
            "outlet_name": entry.outlet_name or entry.client or "",
            "Date": entry.date,
            "Business_Type": entry.business_type,
            "Food_Category": entry.food_category,
            "Purchase_Quantity": entry.purchase_quantity,
            "Units_Sold": entry.units_sold,
            "Remaining_Stock": rem_stock,
            "Waste_Quantity": entry.waste_quantity,
            "Units_Short": u_short,
            "Waste_Reason": entry.waste_reason or "No Waste",
            "Promotion": "No",
            "Daily_Demand": entry.units_sold + u_short,
            "Shelf_Life_Days": "",
            "saved_at": now_iso,
        }

        file_exists = DAILY_LOGS_PATH.exists()
        with open(DAILY_LOGS_PATH, "a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=DAILY_LOGS_COLUMNS)
            if not file_exists:
                writer.writeheader()
            writer.writerow(record)

        cushion_changes = evaluate_and_nudge_cushion(client_slug) if client_slug != "unassigned" else []
        total_count = sum(1 for _ in open(DAILY_LOGS_PATH, "r", encoding="utf-8")) - 1

        return DailyLogResponse(
            success=True,
            message="Daily waste log recorded successfully.",
            total_logged=total_count,
            entry_id=entry_id,
            entry=record,
            cushion_changes=cushion_changes,
        )


@app.get("/api/log/recent", response_model=RecentLogsResponse)
def get_recent_logs(limit: int = 50) -> RecentLogsResponse:
    """Retrieve recent operational shift logs grouped by entry_id and date."""
    if not DAILY_LOGS_PATH.exists():
        return RecentLogsResponse(entries=[], logs=[], total_days=0, total=0)

    rows: List[Dict[str, Any]] = []
    with open(DAILY_LOGS_PATH, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for r in reader:
            rows.append(r)

    # Group by entry_id (or Date + client if entry_id is missing)
    entries_map: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        eid = r.get("entry_id") or f"day_{r.get('Date')}_{r.get('client_slug') or r.get('Client', '')}"
        if eid not in entries_map:
            entries_map[eid] = {
                "entry_id": eid,
                "date": r.get("Date", ""),
                "client_slug": r.get("client_slug") or r.get("Client", "unassigned"),
                "outlet_name": r.get("outlet_name", ""),
                "business_type": r.get("Business_Type", "Restaurant"),
                "saved_at": r.get("saved_at") or r.get("Logged_At", ""),
                "total_purchased": 0,
                "total_sold": 0,
                "total_wasted": 0,
                "rows": [],
            }
        p = int(r.get("Purchase_Quantity", 0) or 0)
        s = int(r.get("Units_Sold", 0) or 0)
        w = int(r.get("Waste_Quantity", 0) or 0)
        entries_map[eid]["total_purchased"] += p
        entries_map[eid]["total_sold"] += s
        entries_map[eid]["total_wasted"] += w
        entries_map[eid]["rows"].append(r)

    grouped_list = list(entries_map.values())
    for item in grouped_list:
        purch = item["total_purchased"]
        item["waste_rate_pct"] = round((item["total_wasted"] / purch * 100), 1) if purch > 0 else 0.0

    # Reverse to show newest first
    grouped_list.reverse()
    rows_reversed = list(reversed(rows))

    typed_entries = [DailyLogEntryGroup(**item) for item in grouped_list[:limit]]

    return RecentLogsResponse(
        entries=typed_entries,
        logs=rows_reversed[:limit],
        total_days=len(grouped_list),
        total=len(rows),
    )


@app.delete("/api/log/day/{entry_id}")
def delete_log_entry(entry_id: str) -> Dict[str, Any]:
    """Delete all logged rows belonging to a specific day entry."""
    if not DAILY_LOGS_PATH.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No log records found.")

    rows = []
    found = False
    with open(DAILY_LOGS_PATH, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for r in reader:
            if r.get("entry_id") == entry_id:
                found = True
            else:
                rows.append(r)

    if not found:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Entry '{entry_id}' not found.")

    with open(DAILY_LOGS_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=DAILY_LOGS_COLUMNS)
        writer.writeheader()
        for r in rows:
            writer.writerow({col: r.get(col, "") for col in DAILY_LOGS_COLUMNS})

    return {"success": True, "message": f"Log entry '{entry_id}' deleted successfully.", "remaining_records": len(rows)}


@app.get("/api/log/yesterday-purchases")
def get_yesterday_purchases(
    client_slug: str = Query("unassigned"),
    date: str = Query(...),
) -> Dict[str, Any]:
    """Retrieve purchased quantities from the previous logged day for this client."""
    if not DAILY_LOGS_PATH.exists():
        return {"found": False, "purchases": {}}

    rows = []
    with open(DAILY_LOGS_PATH, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for r in reader:
            c = (r.get("client_slug") or r.get("Client", "")).strip().lower()
            if c == client_slug.strip().lower() and str(r.get("Date", "")) < date:
                rows.append(r)

    if not rows:
        return {"found": False, "purchases": {}}

    # Find the latest date among earlier dates
    latest_prior_date = max(r["Date"] for r in rows)
    purchases = {
        r["Food_Category"]: int(r.get("Purchase_Quantity", 0) or 0)
        for r in rows
        if r["Date"] == latest_prior_date
    }
    return {"found": True, "date": latest_prior_date, "purchases": purchases}


# ---------------------------------------------------------
# Client Onboarding, Adaptation & Summary Endpoints
# ---------------------------------------------------------


@app.post("/api/client/onboard")
async def post_client_onboard(
    client_name: str = Form(..., description="Client or brand display name"),
    outlet_format: str = Form("Restaurant", description="Primary outlet format"),
    service_level: float = Form(DEFAULT_CLIENT_SERVICE_LEVEL, description="Target service level (0.70-0.95)"),
    file: UploadFile = File(..., description="Client history CSV file"),
) -> Dict[str, Any]:
    """Validate client dataset, train fine-tuning layers, and store client models."""
    if outlet_format not in BUSINESS_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid outlet_format '{outlet_format}'. Allowed: {BUSINESS_TYPES}",
        )

    try:
        content = await file.read()
        df = pd.read_csv(io.BytesIO(content))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unable to parse uploaded CSV file: {exc}",
        )

    try:
        clean_df, val_summary = validate_and_clean_client_data(df, default_business_type=outlet_format)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )

    try:
        profile = tune_and_evaluate_client(
            client_name=client_name.strip(),
            outlet_format=outlet_format,
            clean_df=clean_df,
            validation_summary=val_summary,
            service_level=service_level,
        )
        registry.clear_client_cache(profile["client_slug"])
    except Exception as exc:
        logger.exception("Fine-tuning failed for client '%s'", client_name)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Client fine-tuning failed: {exc}",
        )

    return {
        "status": "success",
        "message": f"Successfully fine-tuned models to {client_name}.",
        "validation": val_summary,
        "profile": profile,
    }


@app.get("/api/active-client", response_model=ActiveClientResponse)
def get_current_active_client() -> ActiveClientResponse:
    """Retrieve the currently designated active client for client view."""
    act = get_active_client()
    if act:
        return ActiveClientResponse(
            active_client=act["active_client"],
            client_slug=act["client_slug"],
            active_client_slug=act["client_slug"],
            client_name=act["client_name"],
            active_client_name=act["client_name"],
        )
    return ActiveClientResponse(active_client=None, client_slug=None, active_client_slug=None, client_name=None, active_client_name=None)


@app.put("/api/active-client", response_model=ActiveClientResponse)
def put_current_active_client(payload: Optional[ActiveClientRequest] = None) -> ActiveClientResponse:
    """Set or clear the active client for client view."""
    slug = payload.client_slug if payload else None
    res = set_active_client(slug)
    return ActiveClientResponse(
        active_client=res.get("active_client"),
        client_slug=res.get("client_slug"),
        active_client_slug=res.get("client_slug"),
        client_name=res.get("client_name"),
        active_client_name=res.get("client_name"),
    )


@app.get("/api/clients", response_model=ClientListResponse)
def get_clients() -> ClientListResponse:
    """List all onboarded clients and their summary profiles."""
    clients = list_onboarded_clients()
    summaries = [ClientSummary(**c) for c in clients]
    return ClientListResponse(clients=summaries, total=len(summaries))


@app.get("/api/client/{slug}", response_model=ClientDetailResponse)
def get_client(slug: str) -> ClientDetailResponse:
    """Retrieve full adaptation profile and held-out validation metrics for a client."""
    prof = get_client_profile(slug)
    if prof is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Client '{slug}' not found.",
        )
    return ClientDetailResponse(profile=prof)


@app.get("/api/client/{slug}/summary", response_model=ClientOutletSummaryResponse)
def get_client_outlet_summary(slug: str) -> ClientOutletSummaryResponse:
    """Live outlet facts computed from stored history plus logged rows, plus held-out model accuracy."""
    try:
        data = compute_client_outlet_summary(slug)
        return ClientOutletSummaryResponse(**data)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@app.get("/api/client/{slug}/insights")
def get_client_insights_route(slug: str) -> Dict[str, Any]:
    """Client-specific insights calculated strictly from client history and logs."""
    try:
        return compute_client_insights(slug)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@app.get("/api/client/{slug}/update-check")
def get_client_update_check(slug: str) -> Dict[str, Any]:
    """Check whether monthly refresh conditions (>=28 days elapsed & >=7 logged days) are met."""
    return check_client_update_available(slug)


@app.get("/api/client/{slug}/shortfall")
def get_client_shortfall_route(slug: str) -> Dict[str, Any]:
    """Retrieve 14-day per-category shortfall, 28-day summary, and recent cushion adjustments."""
    try:
        return compute_client_shortfall_report(slug)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@app.put("/api/client/{slug}/service-level", response_model=ClientActionResponse)
def put_client_service_level(slug: str, payload: ServiceLevelRequest) -> ClientActionResponse:
    """Update per-client service level, recompute buffer & coverage, and reset cushion adjustments."""
    try:
        new_prof = apply_client_service_level(slug, payload.service_level)
        registry.clear_client_cache(slug)
        return ClientActionResponse(
            success=True,
            client_slug=slug,
            message=f"Service level updated to {int(round(new_prof['service_level']*100))}% (buffer {new_prof['buffer_pct']}%).",
            profile=new_prof,
        )
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@app.post("/api/client/{slug}/update-from-logs", response_model=ClientActionResponse)
def post_client_update_from_logs(slug: str) -> ClientActionResponse:
    """Re-adapt client model layer by incorporating new logged rows."""
    try:
        new_prof = update_client_from_logs(slug)
        registry.clear_client_cache(slug)
        return ClientActionResponse(
            success=True,
            client_slug=slug,
            message=f"Model successfully updated with new operating data for '{new_prof['client_name']}'.",
            profile=new_prof,
        )
    except Exception as exc:
        logger.exception("Failed to update client %s from logs: %s", slug, exc)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@app.post("/api/client/{slug}/auto-update-toggle")
def post_auto_update_toggle(slug: str, payload: AutoUpdateToggleRequest) -> Dict[str, Any]:
    """Toggle the auto-update flag for a client."""
    ok = set_client_auto_update(slug, payload.enabled)
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Client '{slug}' not found.")
    return {"success": True, "client_slug": slug, "auto_update_enabled": payload.enabled}


@app.post("/api/client/{slug}/refresh", response_model=ClientActionResponse)
def refresh_client(slug: str) -> ClientActionResponse:
    """Re-run fine-tuning on the client's historical data."""
    try:
        new_prof = update_client_from_logs(slug)
        registry.clear_client_cache(slug)
        return ClientActionResponse(
            success=True,
            client_slug=slug,
            message=f"Fine-tuning refreshed successfully for '{new_prof['client_name']}'.",
            profile=new_prof,
        )
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@app.delete("/api/client/{slug}", response_model=ClientActionResponse)
def remove_client(slug: str) -> ClientActionResponse:
    """Delete a client's fine-tuning models and historical data."""
    prof = get_client_profile(slug)
    name = prof.get("client_name", slug) if prof else slug

    deleted = delete_client(slug)
    registry.clear_client_cache(slug)

    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Client '{slug}' not found.",
        )

    return ClientActionResponse(
        success=True,
        client_slug=slug,
        message=f"Client '{name}' successfully deleted.",
    )


# ---------------------------------------------------------
# Operational Analytics & Data Endpoints
# ---------------------------------------------------------


@app.get("/api/insights")
def get_insights() -> Dict[str, Any]:
    """Retrieve operational dataset analytics and dimensional aggregations."""
    insights_path = REPORTS_DIR / "insights.json"
    if not insights_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Insights data not found. Please run training first.",
        )
    with open(insights_path, "r", encoding="utf-8") as f:
        return json.load(f)


@app.get("/api/report")
def get_report() -> Dict[str, Any]:
    """Retrieve full measured model metrics and evaluation baselines."""
    metrics_path = REPORTS_DIR / "metrics.json"
    if not metrics_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Metrics report not found. Please run training first.",
        )
    with open(metrics_path, "r", encoding="utf-8") as f:
        return json.load(f)


@app.get("/api/learning-curve")
def get_learning_curve() -> Dict[str, Any]:
    """Retrieve history-study learning curve results if generated."""
    lc_path = REPORTS_DIR / "learning_curve.json"
    if not lc_path.exists():
        return {"results": []}
    with open(lc_path, "r", encoding="utf-8") as f:
        return json.load(f)


@app.get("/api/dictionary")
def get_data_dictionary() -> List[Dict[str, str]]:
    """Retrieve data dictionary documentation."""
    if not DATA_DICTIONARY_PATH.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Data dictionary file not found.",
        )
    records = []
    with open(DATA_DICTIONARY_PATH, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            records.append(row)
    return records


# ---------------------------------------------------------
# Static File Mounts
# ---------------------------------------------------------

if SAMPLES_DIR.exists():
    app.mount("/samples", StaticFiles(directory=str(SAMPLES_DIR)), name="samples")

if WEB_DIR.exists():
    app.mount("/css", StaticFiles(directory=str(WEB_DIR / "css")), name="css")
    app.mount("/js", StaticFiles(directory=str(WEB_DIR / "js")), name="js")
    if (WEB_DIR / "vendor").exists():
        app.mount("/vendor", StaticFiles(directory=str(WEB_DIR / "vendor")), name="vendor")

    @app.get("/")
    @app.get("/index.html")
    def serve_frontend_root():
        index_file = WEB_DIR / "index.html"
        if index_file.exists():
            return FileResponse(index_file)
        return JSONResponse({"message": "FoodWasteWatch API is running. UI index.html not yet installed."})

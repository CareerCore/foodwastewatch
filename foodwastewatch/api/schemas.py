"""Pydantic schemas and validation contracts for FoodWasteWatch API."""

from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str = "healthy"
    models_loaded: bool
    version: str
    timestamp: str


class MetaResponse(BaseModel):
    display_name: str
    client: str
    business_types: List[str]
    food_categories: List[str]
    weather_types: List[str]
    labels: List[str]
    safety_buffer_pct: float
    run_mode: Optional[str] = None
    date_range: Dict[str, str]


class DemandForecastRequest(BaseModel):
    date: str = Field(..., description="Target calendar date (YYYY-MM-DD)", examples=["2026-01-05"])
    business_type: str = Field(..., description="Outlet format", examples=["Restaurant"])
    food_category: str = Field(..., description="Perishable category", examples=["Bakery"])
    promotion: str = Field("No", description="Promotion status ('Yes' or 'No')", examples=["No"])
    client: Optional[str] = Field(None, description="Optional onboarded client slug for tuned inference")


class DemandForecastResponse(BaseModel):
    date: str
    business_type: str
    food_category: str
    promotion: str
    forecast: float
    suggested_quantity: int
    expected_waste_units: Optional[float] = None
    buffer_pct: float
    base_buffer_pct: Optional[float] = None
    adjustment_pts: Optional[int] = 0
    cushion_note: Optional[str] = None
    model_used: Optional[str] = "Standard"
    latest_history_date: Optional[str] = None
    history_stale_warning: Optional[bool] = False


class DemandPlanRequest(BaseModel):
    date: str = Field(..., description="Target calendar date (YYYY-MM-DD)", examples=["2026-01-05"])
    business_type: str = Field(..., description="Outlet format", examples=["Cafeteria"])
    category_promotions: Optional[Dict[str, str]] = Field(
        default_factory=dict,
        description="Dictionary mapping food category names to 'Yes'/'No' promotion flags",
    )
    client: Optional[str] = Field(None, description="Optional onboarded client slug for tuned inference")


class DemandPlanResponse(BaseModel):
    date: str
    business_type: str
    items: List[DemandForecastResponse]
    total_forecast: float
    total_suggested_quantity: int
    buffer_pct: float
    model_used: Optional[str] = "Standard"
    latest_history_date: Optional[str] = None
    history_stale_warning: Optional[bool] = False


class BatchPlanningItem(BaseModel):
    date: str
    business_type: str
    food_category: str
    promotion: str = "No"


class BatchPlanningRequest(BaseModel):
    items: List[BatchPlanningItem] = Field(..., max_length=500)
    client: Optional[str] = Field(None, description="Optional onboarded client slug for tuned inference")


class BatchPlanningResponse(BaseModel):
    success: bool
    total_rows: int
    error_count: int
    errors: List[Dict[str, Any]] = Field(default_factory=list)
    results: List[Dict[str, Any]] = Field(default_factory=list)


class WasteRiskRequest(BaseModel):
    date: str = Field(..., description="Target purchase date (YYYY-MM-DD)", examples=["2026-01-05"])
    business_type: str = Field(..., examples=["Supermarket"])
    food_category: str = Field(..., examples=["Fruits"])
    planned_quantity: int = Field(..., ge=0, examples=[150])
    shelf_life_days: Optional[float] = Field(None, ge=0.0, examples=[4.0])
    promotion: str = Field("No", examples=["No"])
    client: Optional[str] = Field(None, description="Optional onboarded client slug for tuned inference")


class WasteRiskResponse(BaseModel):
    date: str
    business_type: str
    food_category: str
    planned_quantity: int
    shelf_life_days: Optional[float] = None
    promotion: str
    risk_level: str
    class_probabilities: Dict[str, float]
    expected_waste_units: float
    reliability_note: str
    model_used: Optional[str] = "Standard"
    latest_history_date: Optional[str] = None
    history_stale_warning: Optional[bool] = False


class WasteReviewRequest(BaseModel):
    business_type: str = Field(..., examples=["Restaurant"])
    food_category: str = Field(..., examples=["Meat"])
    purchase_quantity: int = Field(..., ge=0, examples=[100])
    units_sold: int = Field(..., ge=0, examples=[85])
    remaining_stock: Optional[int] = Field(None, ge=0)
    shelf_life_days: Optional[float] = Field(None, ge=0.0)
    storage_temperature: Optional[float] = None
    daily_demand: Optional[float] = Field(None, ge=0.0)
    promotion: str = Field("No")
    weather: Optional[str] = None
    client: Optional[str] = Field(None, description="Optional active client context")


class WasteReviewResponse(BaseModel):
    business_type: str
    food_category: str
    purchase_quantity: int
    units_sold: int
    remaining_stock: int
    sell_through_rate_pct: float
    waste_level: str
    class_probabilities: Dict[str, float]
    estimated_waste_units: float
    model_used: Optional[str] = "Standard"


# -------------------------------------------------------------
# Daily Waste Log Schemas (Single-row & Full-Day)
# -------------------------------------------------------------


class DailyLogRowInput(BaseModel):
    food_category: str
    purchase_quantity: Optional[int] = None
    units_sold: Optional[int] = None
    remaining_stock: Optional[int] = None
    waste_quantity: Optional[int] = None
    waste_reason: Optional[str] = "No Waste"
    promotion: Optional[str] = "No"
    daily_demand: Optional[float] = None
    shelf_life_days: Optional[float] = None
    units_short: Optional[float] = 0.0


class DailyLogDayRequest(BaseModel):
    date: str = Field(..., description="Log date (YYYY-MM-DD)")
    client_slug: Optional[str] = "unassigned"
    outlet_name: Optional[str] = ""
    business_type: str = "Restaurant"
    rows: List[DailyLogRowInput]
    replace: bool = False


class DailyLogCreate(BaseModel):
    """Backward-compatible single row log payload."""
    date: str = Field(..., description="Log date (YYYY-MM-DD)", examples=["2026-01-05"])
    business_type: str = Field("Restaurant", examples=["Restaurant"])
    food_category: str = Field(..., examples=["Bakery"])
    purchase_quantity: int = Field(..., ge=0)
    units_sold: int = Field(..., ge=0)
    waste_quantity: int = Field(..., ge=0)
    units_short: Optional[float] = Field(0.0, ge=0.0)
    waste_reason: Optional[str] = "No Waste"
    donation_made: Optional[str] = "No"
    client: Optional[str] = None
    outlet_name: Optional[str] = None
    notes: Optional[str] = None


class DailyLogResponse(BaseModel):
    success: bool
    message: str
    total_logged: int
    entry_id: Optional[str] = None
    entry: Optional[Dict[str, Any]] = None
    conflict: bool = False
    existing_categories: List[str] = Field(default_factory=list)
    errors: List[Dict[str, Any]] = Field(default_factory=list)
    auto_updated: bool = False
    cushion_changes: List[Dict[str, Any]] = Field(default_factory=list)


class DailyLogEntryGroup(BaseModel):
    entry_id: str
    date: str
    client_slug: str
    outlet_name: str
    business_type: str
    saved_at: str
    total_purchased: int
    total_sold: int
    total_wasted: int
    waste_rate_pct: float
    rows: List[Dict[str, Any]]


class RecentLogsResponse(BaseModel):
    entries: List[DailyLogEntryGroup] = Field(default_factory=list)
    logs: List[Dict[str, Any]] = Field(default_factory=list)  # flat list for backward compatibility
    total_days: int = 0
    total: int = 0


# -------------------------------------------------------------
# Client Management & Summary Schemas
# -------------------------------------------------------------


class ClientSummary(BaseModel):
    client_name: str
    client_slug: str
    outlet_format: str
    adaptation_date: Optional[str] = None
    data_period: Optional[Dict[str, str]] = None
    total_rows: Optional[int] = None
    models_tuned: List[str] = Field(default_factory=list)
    auto_update_enabled: bool = False
    new_logged_days: int = 0


class ClientListResponse(BaseModel):
    clients: List[ClientSummary]
    total: int


class ClientDetailResponse(BaseModel):
    profile: Dict[str, Any]


class ClientActionResponse(BaseModel):
    success: bool
    client_slug: str
    message: str
    profile: Optional[Dict[str, Any]] = None


class ClientOutletSummaryResponse(BaseModel):
    client_slug: str
    client_name: str
    outlet_format: str
    total_days: int
    total_records: int
    latest_record_date: Optional[str] = None
    earliest_record_date: Optional[str] = None
    average_waste_rate_pct: float
    average_sell_through_pct: float
    last_14d_waste_rate_pct: float
    prev_14d_waste_rate_pct: float
    last_14d_units_sold: int
    prev_14d_units_sold: int
    waste_rate_change_pts: float
    sold_units_change_pct: float
    top_waste_category: str
    weekly_waste_trend: List[Dict[str, Any]]
    new_logged_days_since_update: int
    last_updated_date: Optional[str] = None
    auto_update_enabled: bool = False
    held_out_metrics: Optional[Dict[str, Any]] = None
    measured_date: Optional[str] = None
    held_out_rows: Optional[int] = None
    update_history: List[Dict[str, Any]] = Field(default_factory=list)
    client_reliability: Optional[Dict[str, Any]] = None
    service_level: Optional[float] = 0.80
    buffer_pct: Optional[float] = None
    buffer_source: Optional[str] = None
    cushion_adjustments: Optional[Dict[str, Any]] = None


class ServiceLevelRequest(BaseModel):
    service_level: float


class AutoUpdateToggleRequest(BaseModel):
    enabled: bool


class ActiveClientRequest(BaseModel):
    client_slug: Optional[str] = None


class ActiveClientResponse(BaseModel):
    active_client: Optional[str] = None
    client_slug: Optional[str] = None
    active_client_slug: Optional[str] = None
    client_name: Optional[str] = None
    active_client_name: Optional[str] = None

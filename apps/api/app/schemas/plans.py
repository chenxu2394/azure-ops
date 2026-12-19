from typing import Literal

from pydantic import BaseModel, Field

WebAppState = Literal["Running", "Stopped", "Unknown"]
PlanSku = Literal["F1", "B1", "B2", "B3"]

SKU_PROFILES: dict[PlanSku, tuple[str, str, bool]] = {
    "F1": ("Free", "F", False),
    "B1": ("Basic", "B", True),
    "B2": ("Basic", "B", True),
    "B3": ("Basic", "B", True),
}


class ResourceGroupSummary(BaseModel):
    name: str
    location: str | None = None


class WebAppSummary(BaseModel):
    name: str
    environment: str
    state: WebAppState
    always_on: bool | None = None
    hostname: str | None = None


class AppServicePlanSummary(BaseModel):
    id: str
    name: str
    resource_group: str
    location: str
    sku_name: str
    sku_tier: str
    number_of_workers: int
    always_on_eligible: bool
    web_apps: list[WebAppSummary] = Field(default_factory=list)


class ScalePreviewRequest(BaseModel):
    target_sku: PlanSku


class ScalePreview(BaseModel):
    resource_group: str
    plan_name: str
    current_sku: str
    target_sku: str
    will_change: bool
    warning: str | None = None
    mode: Literal["preview"] = "preview"


class ScaleRequest(BaseModel):
    target_sku: PlanSku
    expected_current_sku: PlanSku | None = None
    confirm: bool = False


class AlwaysOnRequest(BaseModel):
    enabled: bool
    expected_current: bool | None = None
    confirm: bool = False

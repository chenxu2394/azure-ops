from typing import Protocol

from app.schemas.plans import AppServicePlanSummary, PlanSku, ResourceGroupSummary


class InvalidResourceOperation(ValueError):
    """The requested Azure operation is not valid for the resource state."""


class ResourceProvider(Protocol):
    def list_resource_groups(self) -> list[ResourceGroupSummary]: ...

    def list_plans(self) -> list[AppServicePlanSummary]: ...

    def get_plan(self, resource_group: str, plan_name: str) -> AppServicePlanSummary: ...

    def update_plan_sku(
        self, resource_group: str, plan_name: str, target_sku: PlanSku
    ) -> AppServicePlanSummary: ...

    def update_web_app_always_on(
        self, resource_group: str, plan_name: str, app_name: str, enabled: bool
    ) -> AppServicePlanSummary: ...

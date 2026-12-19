from app.schemas.plans import (
    SKU_PROFILES,
    AppServicePlanSummary,
    PlanSku,
    ResourceGroupSummary,
    WebAppSummary,
)
from app.services.azure.base import InvalidResourceOperation


class FakeResourceProvider:
    """Safe local provider used until the Azure connection is configured."""

    def __init__(self) -> None:
        self.resource_groups = [ResourceGroupSummary(name="ExampleGroup", location="East US 2")]
        self.plan = AppServicePlanSummary(
            id="/subscriptions/demo/resourceGroups/ExampleGroup/providers/Microsoft.Web/serverfarms/ExampleGroup-plan",
            name="ExampleGroup-plan",
            resource_group="ExampleGroup",
            location="East US 2",
            sku_name="F1",
            sku_tier="Free",
            number_of_workers=1,
            always_on_eligible=False,
            web_apps=[
                WebAppSummary(
                    name="example-app",
                    environment="Production",
                    state="Running",
                    always_on=False,
                    hostname="example-app.azurewebsites.net",
                ),
                WebAppSummary(
                    name="example-app-test",
                    environment="Test",
                    state="Stopped",
                    always_on=False,
                    hostname="example-app-test.azurewebsites.net",
                ),
            ],
        )

    def list_resource_groups(self) -> list[ResourceGroupSummary]:
        return self.resource_groups

    def list_plans(self) -> list[AppServicePlanSummary]:
        return [self.plan]

    def get_plan(self, resource_group: str, plan_name: str) -> AppServicePlanSummary:
        if resource_group != self.plan.resource_group or plan_name != self.plan.name:
            raise KeyError(f"{resource_group}/{plan_name}")
        return self.plan

    def update_plan_sku(
        self, resource_group: str, plan_name: str, target_sku: PlanSku
    ) -> AppServicePlanSummary:
        plan = self.get_plan(resource_group, plan_name)
        if target_sku == "F1" and any(app.always_on for app in plan.web_apps):
            raise InvalidResourceOperation("Disable Always On before downgrading the plan to F1")

        tier, _, always_on_eligible = SKU_PROFILES[target_sku]
        plan.sku_name = target_sku
        plan.sku_tier = tier
        plan.always_on_eligible = always_on_eligible
        return plan

    def update_web_app_always_on(
        self, resource_group: str, plan_name: str, app_name: str, enabled: bool
    ) -> AppServicePlanSummary:
        plan = self.get_plan(resource_group, plan_name)
        if enabled and not plan.always_on_eligible:
            raise InvalidResourceOperation("Always On requires an App Service Plan tier of Basic or higher")

        app = next((web_app for web_app in plan.web_apps if web_app.name == app_name), None)
        if app is None:
            raise KeyError(app_name)
        app.always_on = enabled
        return plan

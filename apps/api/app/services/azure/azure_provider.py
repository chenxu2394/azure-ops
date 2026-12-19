from typing import cast

from app.schemas.plans import (
    SKU_PROFILES,
    AppServicePlanSummary,
    PlanSku,
    ResourceGroupSummary,
    WebAppState,
    WebAppSummary,
)
from app.services.azure.base import InvalidResourceOperation
from app.settings import Settings


class AzureResourceProvider:
    """ARM adapter for resource-group or subscription-wide App Service management."""

    def __init__(self, settings: Settings) -> None:
        subscription_id = settings.subscription_id
        if not subscription_id:
            raise ValueError("AZUREOPS_SUBSCRIPTION_ID is required")
        if settings.management_scope == "resourceGroup" and not settings.resource_group:
            raise ValueError("AZUREOPS_RESOURCE_GROUP is required in resourceGroup management mode")

        from azure.identity import ClientSecretCredential, DefaultAzureCredential
        from azure.mgmt.resource import ResourceManagementClient
        from azure.mgmt.web import WebSiteManagementClient

        self.settings = settings
        self.resource_group = settings.resource_group
        credential = (
            ClientSecretCredential(
                tenant_id=settings.azure_tenant_id,
                client_id=settings.azure_client_id,
                client_secret=settings.azure_client_secret.get_secret_value(),
            )
            if settings.azure_tenant_id and settings.azure_client_id and settings.azure_client_secret
            else DefaultAzureCredential()
        )
        self.client = WebSiteManagementClient(credential, subscription_id)
        self.resource_client = ResourceManagementClient(credential, subscription_id)

    def list_resource_groups(self) -> list[ResourceGroupSummary]:
        if self.settings.management_scope == "resourceGroup":
            resource_group = self._required_resource_group()
            group = self.resource_client.resource_groups.get(resource_group)
            return [self._to_resource_group_summary(group, resource_group)]

        groups = [
            self._to_resource_group_summary(group, group.name)
            for group in self.resource_client.resource_groups.list()
            if group.name
        ]
        return sorted(groups, key=lambda group: group.name.lower())

    def list_plans(self) -> list[AppServicePlanSummary]:
        if self.settings.management_scope == "resourceGroup":
            resource_group = self._required_resource_group()
            if self.settings.plan_name:
                return [self.get_plan(resource_group, self.settings.plan_name)]
            return self._list_plans_in_resource_group(resource_group)

        plans: list[AppServicePlanSummary] = []
        for resource_group in self.resource_client.resource_groups.list():
            if resource_group.name:
                plans.extend(self._list_plans_in_resource_group(resource_group.name))
        return sorted(plans, key=lambda plan: (plan.resource_group.lower(), plan.name.lower()))

    def get_plan(self, resource_group: str, plan_name: str) -> AppServicePlanSummary:
        plan = self.client.app_service_plans.get(resource_group, plan_name)
        return self._to_summary(plan, resource_group)

    def update_plan_sku(
        self, resource_group: str, plan_name: str, target_sku: PlanSku
    ) -> AppServicePlanSummary:
        from azure.mgmt.web.models import SkuDescription

        plan = self.client.app_service_plans.get(resource_group, plan_name)
        current_sku = getattr(plan, "sku", None)
        current_name = (getattr(current_sku, "name", None) or "").upper()
        if current_name == target_sku:
            return self._to_summary(plan, resource_group)

        if target_sku == "F1":
            current = self._to_summary(plan, resource_group)
            enabled_apps = [app.name for app in current.web_apps if app.always_on is True]
            if enabled_apps:
                names = ", ".join(enabled_apps)
                raise InvalidResourceOperation(
                    f"Disable Always On for {names} before downgrading the plan to F1"
                )

        tier, family, _ = SKU_PROFILES[target_sku]
        plan.sku = SkuDescription(
            name=target_sku,
            tier=tier,
            size=target_sku,
            family=family,
            capacity=getattr(current_sku, "capacity", None) or 1,
        )
        self.client.app_service_plans.begin_create_or_update(
            resource_group,
            plan_name,
            plan,
        ).result()
        return self.get_plan(resource_group, plan_name)

    def update_web_app_always_on(
        self, resource_group: str, plan_name: str, app_name: str, enabled: bool
    ) -> AppServicePlanSummary:
        plan = self.get_plan(resource_group, plan_name)
        app = next((web_app for web_app in plan.web_apps if web_app.name == app_name), None)
        if app is None:
            raise KeyError(app_name)
        if enabled and not plan.always_on_eligible:
            raise InvalidResourceOperation("Always On requires an App Service Plan tier of Basic or higher")

        configuration = self.client.web_apps.get_configuration(resource_group, app_name)
        configuration.always_on = enabled
        self.client.web_apps.update_configuration(resource_group, app_name, configuration)
        return self.get_plan(resource_group, plan_name)

    def _required_resource_group(self) -> str:
        if not self.resource_group:
            raise ValueError("AZUREOPS_RESOURCE_GROUP is required in resourceGroup management mode")
        return self.resource_group

    @staticmethod
    def _to_resource_group_summary(group, fallback_name: str) -> ResourceGroupSummary:
        return ResourceGroupSummary(
            name=getattr(group, "name", None) or fallback_name,
            location=getattr(group, "location", None),
        )

    def _list_plans_in_resource_group(self, resource_group: str) -> list[AppServicePlanSummary]:
        plans = self.client.app_service_plans.list_by_resource_group(resource_group)
        return [self._to_summary(plan, resource_group) for plan in plans]

    def _to_summary(self, plan, resource_group: str) -> AppServicePlanSummary:
        apps = self.client.web_apps.list_by_resource_group(resource_group)
        plan_id = plan.id or ""
        web_apps = [
            self._to_web_app_summary(app, resource_group)
            for app in apps
            if plan_id and (getattr(app, "server_farm_id", None) or "").casefold() == plan_id.casefold()
        ]
        sku = getattr(plan, "sku", None)
        tier = getattr(sku, "tier", None) or "Unknown"

        return AppServicePlanSummary(
            id=plan_id,
            name=plan.name,
            resource_group=resource_group,
            location=plan.location,
            sku_name=getattr(sku, "name", None) or "Unknown",
            sku_tier=tier,
            number_of_workers=getattr(plan, "number_of_workers", None) or 0,
            always_on_eligible=tier not in {"Free", "Shared"},
            web_apps=web_apps,
        )

    def _to_web_app_summary(self, app, resource_group: str) -> WebAppSummary:
        from azure.core.exceptions import HttpResponseError

        app_name = app.name or "Unknown"
        environment = "Test" if app_name.endswith("-test") else "Production"
        state = getattr(app, "state", None)
        if state not in {"Running", "Stopped"}:
            state = "Unknown"
        state = cast(WebAppState, state)
        site_config = getattr(app, "site_config", None)
        always_on = getattr(site_config, "always_on", None) if site_config else None
        if always_on is None and app_name != "Unknown":
            try:
                configuration = self.client.web_apps.get_configuration(resource_group, app_name)
                always_on = getattr(configuration, "always_on", None)
            except HttpResponseError:
                pass
        return WebAppSummary(
            name=app_name,
            environment=environment,
            state=state,
            always_on=always_on,
            hostname=getattr(app, "default_host_name", None),
        )

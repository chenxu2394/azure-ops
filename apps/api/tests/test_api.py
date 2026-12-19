import base64
import json
import os
from copy import deepcopy

import pytest
from azure.core.exceptions import ResourceNotFoundError
from fastapi.testclient import TestClient

os.environ["AZUREOPS_USE_MOCK"] = "true"
os.environ["AZUREOPS_ENVIRONMENT"] = "development"

from app.main import app
from app.schemas.plans import ResourceGroupSummary
from app.services.azure.fake import FakeResourceProvider
from app.services.provider import get_resource_provider
from app.settings import Settings, get_settings

OWNER_ID = "11111111-1111-4111-8111-111111111111"
PARTNER_ID = "22222222-2222-4222-8222-222222222222"
OTHER_ID = "33333333-3333-4333-8333-333333333333"
TENANT_ID = "44444444-4444-4444-8444-444444444444"
SECOND_PARTNER_ID = "55555555-5555-4555-8555-555555555555"
EMPTY_PARTNER_ID = "66666666-6666-4666-8666-666666666666"

client = TestClient(app)


def setup_function() -> None:
    get_settings.cache_clear()
    get_resource_provider.cache_clear()
    app.dependency_overrides.clear()


def principal_headers(object_id: str, tenant_id: str = TENANT_ID) -> dict[str, str]:
    principal = {
        "claims": [
            {"typ": "http://schemas.microsoft.com/identity/claims/objectidentifier", "val": object_id},
            {"typ": "http://schemas.microsoft.com/identity/claims/tenantid", "val": tenant_id},
        ]
    }
    return {
        "X-MS-CLIENT-PRINCIPAL-IDP": "aad",
        "X-MS-CLIENT-PRINCIPAL": base64.b64encode(json.dumps(principal).encode()).decode(),
    }


def production_settings() -> Settings:
    return Settings.model_validate(
        {
            "AZUREOPS_ENVIRONMENT": "prod",
            "AZUREOPS_AUTH_TENANT_ID": TENANT_ID,
            "AZUREOPS_OWNER_OBJECT_ID": OWNER_ID,
            "AZUREOPS_PARTNERS": [
                {"objectId": PARTNER_ID, "resourceGroups": ["ExampleGroup"]},
                {"objectId": SECOND_PARTNER_ID, "resourceGroups": ["ExampleGroup", "OtherGroup"]},
                {"objectId": EMPTY_PARTNER_ID, "resourceGroups": []},
            ],
        }
    )


class TwoGroupProvider(FakeResourceProvider):
    def __init__(self) -> None:
        super().__init__()
        self.other_group = ResourceGroupSummary(name="OtherGroup", location="East US 2")
        self.other_plan = deepcopy(self.plan)
        self.other_plan.name = "Other-plan"
        self.other_plan.resource_group = "OtherGroup"

    def list_resource_groups(self):
        return [*super().list_resource_groups(), self.other_group]

    def list_plans(self):
        return [*super().list_plans(), self.other_plan]

    def get_plan(self, resource_group: str, plan_name: str):
        if resource_group == "OtherGroup" and plan_name == "Other-plan":
            return self.other_plan
        return super().get_plan(resource_group, plan_name)


def test_production_settings_require_access_policy() -> None:
    with pytest.raises(ValueError, match="auth_tenant_id is required"):
        Settings.model_validate({"AZUREOPS_ENVIRONMENT": "prod"})


def test_owner_only_production_access(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AZUREOPS_ENVIRONMENT", "prod")
    monkeypatch.setenv("AZUREOPS_AUTH_TENANT_ID", TENANT_ID)
    monkeypatch.setenv("AZUREOPS_OWNER_OBJECT_ID", OWNER_ID)
    monkeypatch.delenv("AZUREOPS_PARTNERS", raising=False)
    with pytest.raises(ValueError, match="AZUREOPS_PARTNERS is required"):
        Settings()

    monkeypatch.setenv("AZUREOPS_PARTNERS", "[]")
    settings = Settings()
    monkeypatch.setattr("app.main.settings", settings)
    monkeypatch.setattr("app.auth.get_settings", lambda: settings)
    app.dependency_overrides[get_resource_provider] = TwoGroupProvider
    response = client.get("/api/v1/resource-groups", headers=principal_headers(OWNER_ID))
    assert response.status_code == 200
    assert len(response.json()) == 2
    assert client.get("/", headers=principal_headers(PARTNER_ID)).status_code == 403
    assert client.get("/api/v1/plans", headers=principal_headers(PARTNER_ID)).status_code == 403


def test_missing_azure_plan_returns_404() -> None:
    class MissingPlanProvider(FakeResourceProvider):
        def get_plan(self, resource_group: str, plan_name: str):
            raise ResourceNotFoundError("Plan not found")

    app.dependency_overrides[get_resource_provider] = MissingPlanProvider
    response = client.get("/api/v1/plans/ExampleGroup/missing")
    assert response.status_code == 404
    assert response.json()["detail"] == "Plan not found"


def test_unknown_api_route_returns_404() -> None:
    response = client.get("/api/v1/no-such-route")
    assert response.status_code == 404


def test_owner_can_list_all_groups_and_plans(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.auth.get_settings", production_settings)
    app.dependency_overrides[get_resource_provider] = TwoGroupProvider
    assert len(client.get("/api/v1/resource-groups", headers=principal_headers(OWNER_ID)).json()) == 2
    assert len(client.get("/api/v1/plans", headers=principal_headers(OWNER_ID)).json()) == 2
    assert (
        client.get("/api/v1/plans/OtherGroup/Other-plan", headers=principal_headers(OWNER_ID)).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/plans/OtherGroup/Other-plan/scale",
            json={"target_sku": "B1", "expected_current_sku": "F1", "confirm": True},
            headers=principal_headers(OWNER_ID),
        ).status_code
        == 200
    )


def test_partner_can_only_access_configured_resource_group(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.auth.get_settings", production_settings)
    app.dependency_overrides[get_resource_provider] = TwoGroupProvider
    headers = principal_headers(PARTNER_ID)
    assert [group["name"] for group in client.get("/api/v1/resource-groups", headers=headers).json()] == [
        "ExampleGroup"
    ]
    assert [plan["resource_group"] for plan in client.get("/api/v1/plans", headers=headers).json()] == [
        "ExampleGroup"
    ]
    assert client.get("/api/v1/plans/ExampleGroup/ExampleGroup-plan", headers=headers).status_code == 200
    assert (
        client.post(
            "/api/v1/plans/ExampleGroup/ExampleGroup-plan/scale",
            json={"target_sku": "B1", "expected_current_sku": "F1", "confirm": True},
            headers=headers,
        ).status_code
        == 200
    )

    blocked = [
        client.get("/api/v1/plans/OtherGroup/Other-plan", headers=headers),
        client.post(
            "/api/v1/plans/OtherGroup/Other-plan/scale/preview", json={"target_sku": "B1"}, headers=headers
        ),
        client.post(
            "/api/v1/plans/OtherGroup/Other-plan/scale",
            json={"target_sku": "B1", "confirm": True},
            headers=headers,
        ),
        client.patch(
            "/api/v1/plans/OtherGroup/Other-plan/web-apps/other/always-on",
            json={"enabled": True, "confirm": True},
            headers=headers,
        ),
    ]
    assert [response.status_code for response in blocked] == [403] * len(blocked)


def test_partners_can_have_multiple_or_zero_groups(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.auth.get_settings", production_settings)
    app.dependency_overrides[get_resource_provider] = TwoGroupProvider
    many = principal_headers(SECOND_PARTNER_ID)
    none = principal_headers(EMPTY_PARTNER_ID)
    assert len(client.get("/api/v1/resource-groups", headers=many).json()) == 2
    assert len(client.get("/api/v1/plans", headers=many).json()) == 2
    assert client.get("/api/v1/resource-groups", headers=none).json() == []
    assert client.get("/api/v1/plans", headers=none).json() == []
    assert client.get("/api/v1/plans/ExampleGroup/ExampleGroup-plan", headers=none).status_code == 403


def test_production_rejects_missing_or_unapproved_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.auth.get_settings", production_settings)
    assert client.get("/api/v1/plans").status_code == 401
    assert client.get("/api/v1/plans", headers=principal_headers(OTHER_ID)).status_code == 403
    assert client.get("/api/v1/plans", headers=principal_headers(OWNER_ID, OTHER_ID)).status_code == 403


def test_production_site_pages_require_approved_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = production_settings()
    monkeypatch.setattr("app.main.settings", settings)
    monkeypatch.setattr("app.auth.get_settings", lambda: settings)
    assert client.get("/").status_code == 401
    assert client.get("/", headers=principal_headers(OTHER_ID)).status_code == 403
    assert client.get("/", headers=principal_headers(OWNER_ID)).status_code == 200
    assert client.get("/", headers=principal_headers(EMPTY_PARTNER_ID)).status_code == 200


def test_production_health_is_public_without_opening_other_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = production_settings()
    monkeypatch.setattr("app.main.settings", settings)
    monkeypatch.setattr("app.auth.get_settings", lambda: settings)

    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert client.get("/api/v1/health/").status_code == 401
    assert client.get("/api/v1/plans").status_code == 401


def test_health() -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_list_plans_uses_safe_demo_provider_by_default() -> None:
    response = client.get("/api/v1/plans")

    assert response.status_code == 200
    assert response.json()[0]["name"] == "ExampleGroup-plan"


def test_list_resource_groups_uses_safe_demo_provider_by_default() -> None:
    response = client.get("/api/v1/resource-groups")

    assert response.status_code == 200
    assert response.json() == [{"name": "ExampleGroup", "location": "East US 2"}]


@pytest.mark.parametrize("target_sku", ["B1", "B2", "B3"])
def test_scale_preview_does_not_mutate_the_plan(target_sku: str) -> None:
    response = client.post(
        "/api/v1/plans/ExampleGroup/ExampleGroup-plan/scale/preview",
        json={"target_sku": target_sku},
    )

    assert response.status_code == 200
    assert response.json() == {
        "resource_group": "ExampleGroup",
        "plan_name": "ExampleGroup-plan",
        "current_sku": "F1",
        "target_sku": target_sku,
        "will_change": True,
        "warning": None,
        "mode": "preview",
    }
    assert client.get("/api/v1/plans/ExampleGroup/ExampleGroup-plan").json()["sku_name"] == "F1"


@pytest.mark.parametrize("target_sku", ["B1", "B2", "B3"])
def test_scale_apply_updates_the_mock_plan(target_sku: str) -> None:
    response = client.post(
        "/api/v1/plans/ExampleGroup/ExampleGroup-plan/scale",
        json={"target_sku": target_sku, "expected_current_sku": "F1", "confirm": True},
    )

    assert response.status_code == 200
    assert response.json()["sku_name"] == target_sku
    assert response.json()["sku_tier"] == "Basic"
    assert response.json()["always_on_eligible"] is True


def test_always_on_requires_a_supported_plan_tier() -> None:
    response = client.patch(
        "/api/v1/plans/ExampleGroup/ExampleGroup-plan/web-apps/example-app/always-on",
        json={"enabled": True, "expected_current": False, "confirm": True},
    )

    assert response.status_code == 409


def test_always_on_apply_updates_the_mock_web_app() -> None:
    scale_response = client.post(
        "/api/v1/plans/ExampleGroup/ExampleGroup-plan/scale",
        json={"target_sku": "B1", "expected_current_sku": "F1", "confirm": True},
    )
    assert scale_response.status_code == 200

    response = client.patch(
        "/api/v1/plans/ExampleGroup/ExampleGroup-plan/web-apps/example-app/always-on",
        json={"enabled": True, "expected_current": False, "confirm": True},
    )

    assert response.status_code == 200
    app = next(item for item in response.json()["web_apps"] if item["name"] == "example-app")
    assert app["always_on"] is True


def test_downgrade_is_rejected_when_always_on_is_enabled() -> None:
    scale_response = client.post(
        "/api/v1/plans/ExampleGroup/ExampleGroup-plan/scale",
        json={"target_sku": "B1", "expected_current_sku": "F1", "confirm": True},
    )
    assert scale_response.status_code == 200

    always_on_response = client.patch(
        "/api/v1/plans/ExampleGroup/ExampleGroup-plan/web-apps/example-app/always-on",
        json={"enabled": True, "expected_current": False, "confirm": True},
    )
    assert always_on_response.status_code == 200

    response = client.post(
        "/api/v1/plans/ExampleGroup/ExampleGroup-plan/scale",
        json={"target_sku": "F1", "expected_current_sku": "B1", "confirm": True},
    )

    assert response.status_code == 409

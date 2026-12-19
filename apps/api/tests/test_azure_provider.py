from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.services.azure.azure_provider import AzureResourceProvider
from app.settings import Settings


@pytest.mark.parametrize("local_credentials", [False, True])
def test_credentials_from_settings_reach_both_azure_clients(
    monkeypatch: pytest.MonkeyPatch, local_credentials: bool
) -> None:
    for key in ("AZURE_TENANT_ID", "AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET"):
        monkeypatch.delenv(key, raising=False)
    secret_factory = Mock()
    default_factory = Mock()
    web_client = Mock()
    resource_client = Mock()
    monkeypatch.setattr("azure.identity.ClientSecretCredential", secret_factory)
    monkeypatch.setattr("azure.identity.DefaultAzureCredential", default_factory)
    monkeypatch.setattr("azure.mgmt.web.WebSiteManagementClient", web_client)
    monkeypatch.setattr("azure.mgmt.resource.ResourceManagementClient", resource_client)
    values: dict[str, object] = {"AZUREOPS_SUBSCRIPTION_ID": "subscription"}
    if local_credentials:
        values.update(AZURE_TENANT_ID="tenant", AZURE_CLIENT_ID="client", AZURE_CLIENT_SECRET="secret")
    else:
        values.update(
            AZUREOPS_ENVIRONMENT="production",
            AZUREOPS_AUTH_TENANT_ID="11111111-1111-4111-8111-111111111111",
            AZUREOPS_OWNER_OBJECT_ID="22222222-2222-4222-8222-222222222222",
            AZUREOPS_PARTNERS=[],
        )
    AzureResourceProvider(Settings.model_validate(values))
    if local_credentials:
        secret_factory.assert_called_once_with(tenant_id="tenant", client_id="client", client_secret="secret")
        default_factory.assert_not_called()
        credential = secret_factory.return_value
    else:
        default_factory.assert_called_once_with()
        secret_factory.assert_not_called()
        credential = default_factory.return_value
    web_client.assert_called_once_with(credential, "subscription")
    resource_client.assert_called_once_with(credential, "subscription")


def test_plan_summary_matches_web_app_id_case_insensitively() -> None:
    provider = object.__new__(AzureResourceProvider)
    app = SimpleNamespace(
        name="example-app",
        server_farm_id="/subscriptions/EXAMPLE/resourceGroups/GROUP/providers/Microsoft.Web/serverfarms/PLAN",
        site_config=SimpleNamespace(always_on=True),
        state="Running",
        default_host_name="example-app.azurewebsites.net",
    )
    client = Mock()
    client.web_apps.list_by_resource_group.return_value = [app]
    provider.client = client
    plan = SimpleNamespace(
        id="/subscriptions/example/resourcegroups/group/providers/microsoft.web/serverfarms/plan",
        name="plan",
        location="eastus2",
        sku=SimpleNamespace(name="B1", tier="Basic"),
        number_of_workers=1,
    )

    summary = provider._to_summary(plan, "GROUP")

    assert [web_app.name for web_app in summary.web_apps] == ["example-app"]
    assert summary.web_apps[0].always_on is True

import importlib.util
import os
from pathlib import Path

import pytest

from app import settings as settings_module
from app.settings import Settings

SUB = "11111111-1111-4111-8111-111111111111"
TENANT = "22222222-2222-4222-8222-222222222222"
CLIENT = "33333333-3333-4333-8333-333333333333"
OTHER = "44444444-4444-4444-8444-444444444444"


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    aliases = {
        "ENVIRONMENT",
        "USE_MOCK",
        "MANAGEMENT_SCOPE",
        "RESOURCE_GROUP",
        "PLAN_NAME",
        "ALLOWED_ORIGINS",
    }
    for key in list(os.environ):
        if key.startswith(("AZURE_", "AZUREOPS_")) or key in aliases:
            monkeypatch.delenv(key)
    monkeypatch.setitem(Settings.model_config, "env_file", None)


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "checkout"
    backend = root / "apps/api"
    backend.mkdir(parents=True)
    (root / "pnpm-workspace.yaml").write_text("packages: []\n")
    monkeypatch.setattr(settings_module, "__file__", str(backend / "app/settings.py"))
    monkeypatch.setitem(Settings.model_config, "env_file", settings_module.repository_env_file())
    return root


def write_credentials(path: Path, *, subscription: str = SUB, secret: str = "saved-secret") -> None:
    path.write_text(
        f"AZUREOPS_USE_MOCK=false\nAZUREOPS_SUBSCRIPTION_ID={subscription}\n"
        f"AZURE_TENANT_ID={TENANT}\nAZURE_CLIENT_ID={CLIENT}\nAZURE_CLIENT_SECRET={secret}\n"
    )


@pytest.mark.parametrize("working_directory", ["backend", "root", "elsewhere"])
def test_root_env_supplies_settings_and_credentials_without_legacy_fallback(
    checkout: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, working_directory: str
) -> None:
    write_credentials(checkout / ".env")
    (checkout / "apps/api/.env").write_text(
        f"AZUREOPS_USE_MOCK=true\nAZUREOPS_SUBSCRIPTION_ID={OTHER}\n"
        "AZUREOPS_RESOURCE_GROUP=legacy-value-must-not-leak\n"
    )
    elsewhere = tmp_path / "unrelated"
    elsewhere.mkdir()
    cwd = {"backend": checkout / "apps/api", "root": checkout, "elsewhere": elsewhere}[working_directory]
    monkeypatch.chdir(cwd)
    settings = Settings()
    assert settings.use_mock is False
    assert settings.subscription_id == SUB
    assert settings.resource_group is None
    assert settings.azure_tenant_id == TENANT
    assert settings.azure_client_id == CLIENT
    assert settings.azure_client_secret
    assert settings.azure_client_secret.get_secret_value() == "saved-secret"
    assert "saved-secret" not in repr(settings)
    assert "saved-secret" not in settings.model_dump_json()
    assert "AZURE_CLIENT_SECRET" not in os.environ


def test_missing_root_env_does_not_read_backend_env(checkout: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (checkout / "apps/api/.env").write_text("AZUREOPS_USE_MOCK=false\nAZURE_CLIENT_SECRET=legacy-secret\n")
    monkeypatch.chdir(checkout / "apps/api")
    settings = Settings()
    assert settings.use_mock is True
    assert settings.azure_client_secret is None


def test_explicit_settings_env_file_replaces_root_file(checkout: Path) -> None:
    write_credentials(checkout / ".env")
    with (checkout / ".env").open("a") as stream:
        stream.write("AZUREOPS_RESOURCE_GROUP=root-only\n")
    alternate = checkout / "apps/api/.env"
    write_credentials(alternate, subscription=OTHER, secret="alternate-secret")
    settings = Settings(_env_file=alternate)  # type: ignore[call-arg]  # Supported BaseSettings runtime option.
    assert settings.subscription_id == OTHER
    assert settings.resource_group is None
    assert settings.azure_client_secret
    assert settings.azure_client_secret.get_secret_value() == "alternate-secret"


def test_process_environment_overrides_root_settings_and_credentials(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_credentials(checkout / ".env")
    monkeypatch.setenv("AZUREOPS_SUBSCRIPTION_ID", OTHER)
    monkeypatch.setenv("AZUREOPS_USE_MOCK", "true")
    monkeypatch.setenv("AZURE_CLIENT_SECRET", "exported-secret")
    settings = Settings()
    assert settings.subscription_id == OTHER
    assert settings.use_mock is True
    assert settings.azure_client_secret
    assert settings.azure_client_secret.get_secret_value() == "exported-secret"


@pytest.mark.parametrize(
    "secret",
    ["generated~secret", r"""literal $VALUE ${SECRET} $(never-execute) # 'quote' "double" \\ backslash"""],
)
def test_launcher_generated_secret_loads_literally_in_backend(checkout: Path, secret: str) -> None:
    actual_root = Path(__file__).resolve().parents[3]
    spec = importlib.util.spec_from_file_location(
        "local_azure_for_settings", actual_root / "scripts/run_local_azure.py"
    )
    assert spec and spec.loader
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    launcher.save_env(checkout / ".env", SUB, TENANT, CLIENT, secret)
    settings = Settings()
    assert settings.azure_client_secret
    assert settings.azure_client_secret.get_secret_value() == secret


def test_container_layout_has_no_automatic_env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings_module, "__file__", str(tmp_path / "container/app/settings.py"))
    assert settings_module.repository_env_file() is None

"""Exercise local Azure setup without contacting Azure or the Docker daemon."""

import importlib.util
import io
import json
import stat
import urllib.error
import urllib.parse
from email.message import Message
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("run_local_azure", ROOT / "scripts/run_local_azure.py")
assert SPEC and SPEC.loader
local = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(local)
SUB = "11111111-1111-4111-8111-111111111111"
TENANT = "22222222-2222-4222-8222-222222222222"
CLIENT = "33333333-3333-4333-8333-333333333333"
OTHER = "44444444-4444-4444-8444-444444444444"
PRINCIPAL = "55555555-5555-4555-8555-555555555555"
SCOPE = f"/subscriptions/{SUB}"
GROUP = f"{SCOPE}/resourceGroups/rg-one"


class Services:
    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.principals: list[dict] = []
        self.app: dict | None = None
        self.grants: list[dict] = []
        self.secret = "saved=secret$(never-execute)"
        self.expired = False
        self.network_failure = False
        self.current_subscription = SUB
        self.container: dict | None = None
        self.build_failure = False
        self.container_environment: dict[str, str] = {}

    def identity(self) -> dict:
        return {
            "id": PRINCIPAL,
            "appId": CLIENT,
            "displayName": "azureops-local",
            "servicePrincipalType": "Application",
        }

    def existing_identity(self) -> None:
        self.app = {"appId": CLIENT, "displayName": "azureops-local"}
        self.principals = [self.identity()]

    def grant(self, role: str, scope: str) -> None:
        self.grants.append({"roleDefinitionId": role, "scope": scope, "condition": None})

    def count(self, *prefix: str) -> int:
        return sum(call[: len(prefix)] == prefix for call in self.calls)

    def command(self, *args: str, visible: bool = False, environment: dict[str, str] | None = None) -> str:
        self.calls.append(args)
        if args[:2] == ("az", "account"):
            if args[2] == "set":
                self.current_subscription = args[args.index("--subscription") + 1]
                return ""
            if args[2] == "get-access-token":
                return "2099-01-01"
            selected = (
                args[args.index("--subscription") + 1]
                if "--subscription" in args
                else self.current_subscription
            )
            return json.dumps({"id": selected, "tenantId": TENANT, "name": "Test subscription"})
        if args[:3] == ("az", "group", "show"):
            return "{}"
        if args[:2] == ("az", "ad"):
            assert self.current_subscription == SUB
            assert "--subscription" not in args
            if args[2:4] == ("sp", "list"):
                return json.dumps(self.principals)
            if args[2:4] == ("app", "list"):
                return json.dumps([self.app] if self.app else [])
            if args[2:4] == ("app", "show"):
                assert self.app
                return json.dumps(self.app)
            if args[2:4] == ("app", "create"):
                assert not self.app
                self.app = {"appId": CLIENT, "displayName": "azureops-local"}
                return json.dumps(self.app)
            if args[2:4] == ("sp", "create"):
                assert self.app
                self.principals = [self.identity()]
                return json.dumps(self.principals[0])
            if args[2:5] == ("app", "credential", "reset"):
                assert "--append" in args
                self.secret = "new-local-secret"
                self.expired = False
                return json.dumps({"password": self.secret})
        if args[:3] == ("az", "role", "assignment"):
            scope = args[args.index("--scope") + 1]
            if args[3] == "list":
                assert "--include-inherited" in args
                return json.dumps(
                    [
                        grant
                        for grant in self.grants
                        if scope.lower() == grant["scope"].lower()
                        or scope.lower().startswith(grant["scope"].lower() + "/")
                    ]
                )
            assert args[3] == "create"
            assert args[args.index("--assignee-object-id") + 1] == PRINCIPAL
            self.grant(args[args.index("--role") + 1], scope)
            return "{}"
        if args[:2] == ("docker", "info"):
            return "version"
        if args[:3] == ("docker", "container", "ls"):
            return "container-id" if self.container else ""
        if args[:3] == ("docker", "container", "inspect"):
            assert self.container
            return json.dumps(self.container)
        if args[:2] == ("docker", "build"):
            if self.build_failure:
                raise local.SetupError("Docker build failed.")
            return ""
        if args[:3] == ("docker", "container", "rm"):
            self.container = None
            return ""
        if args[:2] == ("docker", "run"):
            assert not self.container
            assert environment
            assert environment["AZURE_CLIENT_SECRET"] == self.secret
            self.container_environment = environment
            assert self.secret not in args
            assert "AZURE_CLIENT_SECRET" in args
            assert args[args.index("--publish") + 1] == "127.0.0.1:8000:8000"
            key, value = args[args.index("--label") + 1].split("=", 1)
            self.container = {key: value}
            return "container-id"
        raise AssertionError(f"Unexpected command {args}")

    def urlopen(self, request, timeout: int):
        if isinstance(request, str):
            assert request == "http://127.0.0.1:8000/api/v1/health"
            return io.BytesIO(b'{"status":"ok"}')
        if self.network_failure:
            raise urllib.error.URLError("offline")
        assert request.full_url == f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/token"
        form = urllib.parse.parse_qs(request.data.decode())
        assert form["client_id"] == [CLIENT]
        assert form["client_secret"] == [self.secret]
        if self.expired:
            raise urllib.error.HTTPError(request.full_url, 401, self.secret, Message(), None)
        return io.BytesIO(b'{"access_token":"token-must-stay-private"}')


@pytest.fixture
def services(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Services:
    service = Services()
    monkeypatch.setattr(local, "ROOT", tmp_path)
    monkeypatch.setattr(local.Path, "home", classmethod(lambda cls: tmp_path / "unused-home"))
    monkeypatch.setattr(local, "command", service.command)
    monkeypatch.setattr(local.shutil, "which", lambda tool: f"/bin/{tool}")
    monkeypatch.setattr(local.urllib.request, "urlopen", service.urlopen)
    monkeypatch.setattr(local.time, "sleep", lambda delay: None)
    monkeypatch.setattr(local.sys.stdin, "isatty", lambda: False)
    return service


def paths(tmp_path: Path) -> list[str]:
    return ["--state-dir", str(tmp_path / "state")]


def save_credentials(tmp_path: Path, service: Services) -> Path:
    service.existing_identity()
    path = tmp_path / ".env"
    local.save_env(path, SUB, TENANT, CLIENT, service.secret)
    return path


def test_first_run_and_repeat_reuse_identity_secret_grants_and_subscription(
    services: Services, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        local.main([*paths(tmp_path), "--subscription", SUB, "--resource-group", "rg-one", "--rotate-secret"])
        == 0
    )
    before = (tmp_path / ".env").read_bytes()
    assert services.count("az", "ad", "app", "create") == 1
    assert services.count("az", "ad", "sp", "create") == 1
    assert services.count("az", "ad", "app", "credential", "reset") == 1
    assert services.count("az", "role", "assignment", "create") == 3
    assert {(grant["roleDefinitionId"], grant["scope"]) for grant in services.grants} == {
        (local.ROLES["Reader"], SCOPE),
        (local.ROLES["Web Plan Contributor"], GROUP),
        (local.ROLES["Website Contributor"], GROUP),
    }
    services.current_subscription = OTHER
    assert local.main(paths(tmp_path)) == 0
    assert services.current_subscription == OTHER
    assert services.count("az", "ad", "app", "create") == 1
    assert services.count("az", "ad", "sp", "create") == 1
    assert services.count("az", "ad", "app", "credential", "reset") == 1
    assert services.count("az", "role", "assignment", "create") == 3
    assert services.count("docker", "container", "rm") == 1
    assert (tmp_path / ".env").read_bytes() == before
    for p in (tmp_path / ".env", tmp_path / "state/settings.json"):
        assert stat.S_IMODE(p.stat().st_mode) == 0o600
    assert stat.S_IMODE((tmp_path / "state").stat().st_mode) == 0o700
    output = capsys.readouterr()
    assert services.secret not in output.out + output.err
    assert "token-must-stay-private" not in output.out + output.err


@pytest.mark.parametrize("broad", [None, "Owner", "Contributor"])
def test_existing_identity_and_inherited_permissions_are_reused(
    services: Services, tmp_path: Path, broad: str | None
) -> None:
    save_credentials(tmp_path, services)
    if broad:
        services.grant(
            "8e3af657-a8ff-443c-a75c-2fe8c4bcb635"
            if broad == "Owner"
            else "b24988ac-6180-42a0-ab88-20f7382dd24c",
            SCOPE,
        )
    else:
        for role in local.ROLES.values():
            services.grant(f"/providers/Microsoft.Authorization/roleDefinitions/{role}", SCOPE)
    assert local.main([*paths(tmp_path), "--resource-group", "rg-one"]) == 0
    assert services.count("az", "ad", "app", "create") == 0
    assert services.count("az", "ad", "app", "credential", "reset") == 0
    assert services.count("az", "role", "assignment", "create") == 0
    state = json.loads((tmp_path / "state/settings.json").read_text())
    assert state["resourceGroups"] == ["rg-one"]


def test_user_can_import_existing_secret_interactively(
    services: Services, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    services.existing_identity()
    monkeypatch.setattr(local.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(local.getpass, "getpass", lambda prompt: services.secret)
    assert local.main([*paths(tmp_path), "--subscription", SUB, "--resource-group", "rg-one"]) == 0
    assert local.load_env(tmp_path / ".env")["AZURE_CLIENT_SECRET"] == services.secret
    assert services.count("az", "ad", "app", "credential", "reset") == 0


def test_rejected_secret_is_preserved_and_rotation_is_explicit(
    services: Services, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env_file = save_credentials(tmp_path, services)
    before = env_file.read_bytes()
    services.expired = True
    args = [*paths(tmp_path), "--resource-group", "rg-one"]
    assert local.main(args) == 1
    assert env_file.read_bytes() == before
    assert services.count("az", "ad", "app", "credential", "reset") == 0
    assert services.count("docker", "run") == 0
    assert services.count("az", "role", "assignment", "create") == 0
    output = capsys.readouterr()
    assert "--rotate-secret" in output.err
    assert services.secret not in output.err + output.out
    assert local.main([*args, "--rotate-secret"]) == 0
    assert local.main(paths(tmp_path)) == 0
    assert services.count("az", "ad", "app", "credential", "reset") == 1


def write_import_source(tmp_path: Path, service: Services) -> Path:
    service.existing_identity()
    source = tmp_path / "source.env"
    local.save_env(source, SUB, TENANT, CLIENT, service.secret)
    # Older files used unquoted values, including literal dollar signs.
    fields = local.load_env(source)
    fields["AZUREOPS_RESOURCE_GROUP"] = "unused"
    source.write_text("".join(f"{key}={value}\n" for key, value in fields.items()))
    source.chmod(0o644)
    return source


def test_setup_only_does_not_require_or_contact_docker(
    services: Services, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(local.shutil, "which", lambda tool: None if tool == "docker" else "/bin/az")
    services.container = {"keep": "existing"}
    args = [
        *paths(tmp_path),
        "--setup-only",
        "--subscription",
        SUB,
        "--resource-group",
        "rg-one",
        "--rotate-secret",
    ]
    assert local.main(args) == 0
    assert (tmp_path / ".env").is_file()
    assert services.count("az", "ad", "app", "create") == 1
    assert services.count("az", "ad", "app", "credential", "reset") == 1
    assert services.count("az", "role", "assignment", "create") == 3
    assert services.count("docker") == 0
    assert services.container == {"keep": "existing"}
    assert local.main([*paths(tmp_path), "--setup-only"]) == 0
    assert services.count("az", "ad", "app", "credential", "reset") == 1
    assert services.count("az", "role", "assignment", "create") == 3
    assert services.count("docker") == 0


def test_import_setup_repeat_and_docker_use_same_credentials_without_duplicates(
    services: Services, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = write_import_source(tmp_path, services)
    # Import a legacy backend file into the repository-root .env.
    moved_source = tmp_path / "apps/api/.env"
    moved_source.parent.mkdir(parents=True)
    source.rename(moved_source)
    source = moved_source
    before = source.read_bytes()
    source_stat = source.stat()
    for role in local.ROLES.values():
        services.grant(role, SCOPE)
    args = [*paths(tmp_path), "--setup-only", "--import-env", str(source), "--resource-group", "rg-one"]
    assert local.main(args) == 0
    output = local.load_env(tmp_path / ".env")
    assert output["AZURE_CLIENT_SECRET"] == services.secret
    assert output["AZUREOPS_USE_MOCK"] == "false"
    assert output["AZUREOPS_ENVIRONMENT"] == "development"
    assert "AZUREOPS_RESOURCE_GROUP" not in output
    assert local.main(args) == 0
    assert local.main([*paths(tmp_path), "--setup-only"]) == 0
    assert services.count("docker") == 0
    assert services.count("az", "ad", "app", "create") == 0
    assert services.count("az", "ad", "sp", "create") == 0
    assert services.count("az", "ad", "app", "credential", "reset") == 0
    assert services.count("az", "role", "assignment", "create") == 0
    assert source.read_bytes() == before
    assert source.stat().st_mode == source_stat.st_mode
    assert source.stat().st_mtime_ns == source_stat.st_mtime_ns
    assert local.main(paths(tmp_path)) == 0
    assert services.count("docker", "run") == 1
    captured = capsys.readouterr()
    assert services.secret not in captured.out + captured.err


def test_default_credentials_file_is_shared_by_setup_and_docker(
    services: Services, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = write_import_source(tmp_path, services)
    other_directory = tmp_path / "another-working-directory"
    other_directory.mkdir()
    monkeypatch.chdir(other_directory)
    for role in local.ROLES.values():
        services.grant(role, SCOPE)
    assert local.main(["--setup-only", "--import-env", str(source), "--resource-group", "rg-one"]) == 0
    canonical = tmp_path / ".env"
    assert canonical.is_file()
    state_path = tmp_path / ".azureops/local/settings.json"
    assert state_path.is_file()
    assert json.loads(state_path.read_text())["envFile"] == str(canonical)
    assert not (tmp_path / "unused-home").exists()
    assert local.load_env(canonical)["AZURE_CLIENT_SECRET"] == services.secret
    assert local.main([]) == 0
    run = next(call for call in services.calls if call[:2] == ("docker", "run"))
    assert "AZURE_CLIENT_SECRET" in run
    assert services.count("az", "ad", "app", "credential", "reset") == 0
    assert services.count("az", "role", "assignment", "create") == 0


def test_import_preserves_literal_secret_characters_in_both_modes(services: Services, tmp_path: Path) -> None:
    services.secret = r"literal $CREDENTIAL ${SECRET} $(never-execute) # 'quote' \"double\" \\ backslash"
    source = write_import_source(tmp_path, services)
    assert local.load_env(source, secure_permissions=False)["AZURE_CLIENT_SECRET"] == services.secret
    assert local.main([*paths(tmp_path), "--import-env", str(source), "--resource-group", ""]) == 0
    assert local.load_env(tmp_path / ".env")["AZURE_CLIENT_SECRET"] == services.secret


@pytest.mark.parametrize("key", ["AZURE_CLIENT_ID", "AZURE_TENANT_ID", "AZUREOPS_SUBSCRIPTION_ID"])
def test_import_conflict_preserves_saved_credentials(services: Services, tmp_path: Path, key: str) -> None:
    source = write_import_source(tmp_path, services)
    destination = save_credentials(tmp_path, services)
    before = destination.read_bytes()
    fields = local.load_env(source, secure_permissions=False)
    fields[key] = OTHER
    source.write_text("".join(f"{name}={value}\n" for name, value in fields.items()))
    args = [*paths(tmp_path), "--setup-only", "--import-env", str(source), "--resource-group", ""]
    assert local.main(args) == 1
    assert destination.read_bytes() == before
    assert services.count("az") == 0
    assert services.count("docker") == 0


def test_rejected_import_secret_does_not_replace_working_file(
    services: Services, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = write_import_source(tmp_path, services)
    destination = save_credentials(tmp_path, services)
    before = destination.read_bytes()
    source.write_text(source.read_text().replace(services.secret, "rejected-import-value"))

    def reject_import(request, timeout: int):
        if not isinstance(request, str):
            secret = urllib.parse.parse_qs(request.data.decode())["client_secret"][0]
            if secret == "rejected-import-value":
                raise urllib.error.HTTPError(request.full_url, 401, "rejected", Message(), None)
        return services.urlopen(request, timeout)

    monkeypatch.setattr(local.urllib.request, "urlopen", reject_import)
    args = [*paths(tmp_path), "--setup-only", "--import-env", str(source), "--resource-group", ""]
    assert local.main(args) == 1
    assert destination.read_bytes() == before
    assert not (tmp_path / "state/settings.json").exists()
    assert services.count("az", "ad") == 0
    assert services.count("az", "role") == 0


def test_import_validates_replacement_secret_without_rotating(services: Services, tmp_path: Path) -> None:
    source = write_import_source(tmp_path, services)
    destination = save_credentials(tmp_path, services)
    local.save_env(destination, SUB, TENANT, CLIENT, "outdated-local-value")
    args = [*paths(tmp_path), "--setup-only", "--import-env", str(source), "--resource-group", ""]
    assert local.main(args) == 0
    assert local.load_env(destination)["AZURE_CLIENT_SECRET"] == services.secret
    assert services.count("az", "ad", "app", "credential", "reset") == 0


@pytest.mark.parametrize("source_kind", ["missing", "incomplete", "same-as-destination"])
def test_invalid_import_stops_without_cloud_changes(
    services: Services, tmp_path: Path, source_kind: str
) -> None:
    source = tmp_path / "source.env"
    if source_kind == "incomplete":
        source.write_text(f"AZURE_CLIENT_ID={CLIENT}\n")
    if source_kind == "same-as-destination":
        source = save_credentials(tmp_path, services)
    args = [*paths(tmp_path), "--setup-only", "--import-env", str(source), "--resource-group", ""]
    assert local.main(args) == 1
    assert services.count("az") == 0
    assert services.count("docker") == 0


def test_import_supports_legacy_subscription_alias(services: Services, tmp_path: Path) -> None:
    source = write_import_source(tmp_path, services)
    source.write_text(source.read_text().replace("AZUREOPS_SUBSCRIPTION_ID=", "AZURE_SUBSCRIPTION_ID="))
    args = [*paths(tmp_path), "--setup-only", "--import-env", str(source), "--resource-group", ""]
    assert local.main(args) == 0
    assert local.load_env(tmp_path / ".env")["AZUREOPS_SUBSCRIPTION_ID"] == SUB


def test_failed_validation_after_creation_does_not_create_more_secrets_on_retry(
    services: Services, tmp_path: Path
) -> None:
    services.network_failure = True
    assert (
        local.main([*paths(tmp_path), "--subscription", SUB, "--resource-group", "", "--rotate-secret"]) == 1
    )
    assert services.count("az", "ad", "app", "credential", "reset") == 1
    assert (tmp_path / ".env").is_file()
    services.network_failure = False
    assert local.main(paths(tmp_path)) == 0
    assert services.count("az", "ad", "app", "credential", "reset") == 1
    assert len(services.grants) == 1  # Reader only.


@pytest.mark.parametrize(
    ("field", "value"),
    [("AZURE_TENANT_ID", OTHER), ("AZUREOPS_SUBSCRIPTION_ID", OTHER), ("AZURE_CLIENT_ID", OTHER)],
)
def test_conflicting_context_stops_before_any_identity_or_permission_changes(
    services: Services, tmp_path: Path, field: str, value: str
) -> None:
    env = save_credentials(tmp_path, services)
    fields = local.load_env(env)
    fields[field] = value
    env.write_text("".join(f"{key}={item}\n" for key, item in fields.items()))
    args = [*paths(tmp_path), "--subscription", SUB, "--client-id", CLIENT, "--resource-group", "rg-one"]
    assert local.main(args) == 1
    assert services.count("az", "ad", "app", "create") == 0
    assert services.count("az", "ad", "app", "credential", "reset") == 0
    assert services.count("az", "role", "assignment", "create") == 0
    assert services.count("docker", "run") == 0


def test_duplicate_identity_names_require_explicit_client_id(services: Services, tmp_path: Path) -> None:
    services.existing_identity()
    services.principals.append(services.identity() | {"appId": OTHER})
    assert local.main([*paths(tmp_path), "--subscription", SUB, "--resource-group", ""]) == 1
    assert services.count("az", "ad", "app", "create") == 0
    assert services.count("az", "ad", "app", "credential", "reset") == 0


def test_unrelated_container_is_never_removed(services: Services, tmp_path: Path) -> None:
    save_credentials(tmp_path, services)
    services.container = {"other": "container"}
    assert local.main([*paths(tmp_path), "--resource-group", ""]) == 1
    assert services.count("docker", "container", "rm") == 0
    assert services.count("docker", "run") == 0
    assert services.container == {"other": "container"}


def test_failed_build_preserves_running_container(services: Services, tmp_path: Path) -> None:
    save_credentials(tmp_path, services)
    assert local.main([*paths(tmp_path), "--resource-group", ""]) == 0
    services.build_failure = True
    before = services.container
    assert local.main(paths(tmp_path)) == 1
    assert services.count("docker", "container", "rm") == 0
    assert services.container == before


def test_existing_app_without_service_principal_is_recovered(services: Services, tmp_path: Path) -> None:
    services.app = {"appId": CLIENT, "displayName": "azureops-local"}
    assert (
        local.main([*paths(tmp_path), "--subscription", SUB, "--resource-group", "", "--rotate-secret"]) == 0
    )
    assert services.count("az", "ad", "app", "create") == 0
    assert services.count("az", "ad", "sp", "create") == 1


def test_blank_write_scope_does_not_revoke_existing_permissions(services: Services, tmp_path: Path) -> None:
    save_credentials(tmp_path, services)
    services.grant("b24988ac-6180-42a0-ab88-20f7382dd24c", SCOPE)
    assert local.main([*paths(tmp_path), "--resource-group", ""]) == 0
    assert services.count("az", "role", "assignment", "create") == 0
    assert len(services.grants) == 1


def test_env_file_is_parsed_without_executing_shell(tmp_path: Path) -> None:
    target = tmp_path / "env"
    target.write_text("AZURE_CLIENT_SECRET=$(touch /never-created)\n")
    assert local.load_env(target)["AZURE_CLIENT_SECRET"] == "$(touch /never-created)"


def test_first_interactive_setup_remembers_groups_and_adds_one_secret(
    services: Services, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(local.sys.stdin, "isatty", lambda: True)
    answers = iter(["yes", "rg-one, rg-two, rg-one"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr(local.getpass, "getpass", lambda prompt: "")
    assert local.main(paths(tmp_path)) == 0
    assert services.count("az", "ad", "app", "credential", "reset") == 1
    assert len(services.grants) == 5
    settings = json.loads((tmp_path / "state/settings.json").read_text())
    assert settings["resourceGroups"] == ["rg-one", "rg-two"]
    assert local.main(paths(tmp_path)) == 0
    assert services.count("az", "ad", "app", "credential", "reset") == 1
    assert len(services.grants) == 5


def test_custom_credentials_path_is_remembered(services: Services, tmp_path: Path) -> None:
    source = write_import_source(tmp_path, services)
    before = source.read_bytes()
    assert local.main([*paths(tmp_path), "--env-file", str(source), "--resource-group", ""]) == 0
    assert local.main(["--state-dir", str(tmp_path / "state")]) == 0
    assert services.count("az", "ad", "app", "credential", "reset") == 0
    assert source.read_bytes() == before
    assert not (tmp_path / ".env").exists()


def test_only_missing_roles_are_added_and_other_scopes_do_not_count(
    services: Services, tmp_path: Path
) -> None:
    save_credentials(tmp_path, services)
    services.grant(local.ROLES["Reader"], SCOPE)
    services.grant(local.ROLES["Website Contributor"], GROUP)
    services.grant(local.ROLES["Web Plan Contributor"], f"{SCOPE}/resourceGroups/unrelated")
    assert local.main([*paths(tmp_path), "--resource-group", "rg-one"]) == 0
    assert services.count("az", "role", "assignment", "create") == 1
    assert services.grants[-1] == {
        "roleDefinitionId": local.ROLES["Web Plan Contributor"],
        "scope": GROUP,
        "condition": None,
    }


def test_cli_selection_is_restored_after_lookup_error(
    services: Services, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_credentials(tmp_path, services)
    services.current_subscription = OTHER
    original = services.command

    def failing_command(*args: str, visible: bool = False) -> str:
        if args[:4] == ("az", "ad", "sp", "list"):
            raise local.SetupError("Directory lookup failed.")
        return original(*args, visible=visible)

    monkeypatch.setattr(local, "command", failing_command)
    assert local.main([*paths(tmp_path), "--resource-group", ""]) == 1
    assert services.current_subscription == OTHER
    assert services.count("az", "ad", "app", "credential", "reset") == 0


def test_missing_secret_in_noninteractive_run_does_not_rotate(services: Services, tmp_path: Path) -> None:
    services.existing_identity()
    assert local.main([*paths(tmp_path), "--subscription", SUB, "--resource-group", ""]) == 1
    assert services.count("az", "ad", "app", "credential", "reset") == 0
    assert services.count("docker", "run") == 0


@pytest.mark.parametrize("existing_default", [False, True])
def test_existing_checkout_env_is_used_unchanged_on_every_run(
    services: Services, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing_default: bool
) -> None:
    services.existing_identity()
    checkout = tmp_path / "checkout"
    source = checkout / "apps/api/.env"
    source.parent.mkdir(parents=True)
    source.write_text(
        "# Keep my comments and custom settings.\n"
        "AZUREOPS_USE_MOCK=true\nAZUREOPS_ENVIRONMENT=production\n"
        f"AZURE_SUBSCRIPTION_ID={SUB}\nAZURE_TENANT_ID={TENANT}\nAZURE_CLIENT_ID={CLIENT}\n"
        f"AZURE_CLIENT_SECRET={services.secret}\n"
        "AZUREOPS_MANAGEMENT_SCOPE=resourceGroup\nAZUREOPS_RESOURCE_GROUP=rg-one\n"
        "AZUREOPS_ALLOWED_ORIGINS=http://localhost:5174\nCUSTOM_VALUE=keep-me\n"
    )
    source.chmod(0o440)
    before = source.read_bytes()
    source_stat = source.stat()
    default = checkout / ".env"
    if existing_default:
        default.write_text("# A separate setup must stay untouched.\n")
        default.chmod(0o640)
    default_stat = default.stat() if existing_default else None
    monkeypatch.setattr(local, "ROOT", checkout)
    monkeypatch.chdir(checkout)
    for role in local.ROLES.values():
        services.grant(role, SCOPE)
    args = ["--env-file", "apps/api/.env", "--resource-group", "rg-one"]
    assert local.main(args) == 0
    assert local.main(args) == 0
    assert local.main([]) == 0
    state = json.loads((checkout / ".azureops/local/settings.json").read_text())
    assert state["envFile"] == str(source)
    assert state["preserveEnvFile"] is True
    assert services.count("docker", "run") == 3
    assert services.count("az", "ad", "app", "create") == 0
    assert services.count("az", "ad", "sp", "create") == 0
    assert services.count("az", "ad", "app", "credential", "reset") == 0
    assert services.count("az", "role", "assignment", "create") == 0
    assert services.container_environment["CUSTOM_VALUE"] == "keep-me"
    assert services.container_environment["AZUREOPS_ALLOWED_ORIGINS"] == "http://localhost:5174"
    assert services.container_environment["AZUREOPS_MANAGEMENT_SCOPE"] == "resourceGroup"
    assert services.container_environment["AZUREOPS_SUBSCRIPTION_ID"] == SUB
    assert services.container_environment["AZUREOPS_USE_MOCK"] == "false"
    assert services.container_environment["AZUREOPS_ENVIRONMENT"] == "development"
    assert source.read_bytes() == before
    assert source.stat().st_mode == source_stat.st_mode
    assert source.stat().st_mtime_ns == source_stat.st_mtime_ns
    assert source.stat().st_ino == source_stat.st_ino
    if existing_default:
        assert default.read_text() == "# A separate setup must stay untouched.\n"
        assert default.stat() == default_stat
    else:
        assert not default.exists()


@pytest.mark.parametrize("option", ["--rotate-secret", "--import-env"])
def test_writing_options_cannot_change_existing_env(services: Services, tmp_path: Path, option: str) -> None:
    source = write_import_source(tmp_path, services)
    before = source.read_bytes()
    source_stat = source.stat()
    args = [*paths(tmp_path), "--env-file", str(source), option]
    if option == "--import-env":
        args.append(str(source))
    assert local.main(args) == 1
    assert source.read_bytes() == before
    assert source.stat() == source_stat
    assert services.calls == []
    assert not (tmp_path / ".env").exists()


@pytest.mark.parametrize("missing", ["AZURE_TENANT_ID", "AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET"])
def test_incomplete_existing_env_stops_before_azure_changes(
    services: Services, tmp_path: Path, missing: str
) -> None:
    source = write_import_source(tmp_path, services)
    fields = local.load_env(source, secure_permissions=False)
    fields.pop(missing)
    source.write_text("".join(f"{key}={value}\n" for key, value in fields.items()))
    before = source.read_bytes()
    assert local.main([*paths(tmp_path), "--env-file", str(source), "--setup-only"]) == 1
    assert source.read_bytes() == before
    assert services.count("az") == 0
    assert services.count("docker") == 0
    assert not (tmp_path / ".env").exists()


def test_rejected_existing_env_secret_is_preserved(
    services: Services, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = write_import_source(tmp_path, services)
    before = source.read_bytes()
    source_stat = source.stat()
    services.expired = True
    assert local.main([*paths(tmp_path), "--env-file", str(source), "--resource-group", ""]) == 1
    assert source.read_bytes() == before
    assert source.stat() == source_stat
    assert services.count("az", "ad") == 0
    assert services.count("az", "role") == 0
    assert services.count("docker", "build") == 0
    assert not (tmp_path / ".env").exists()
    output = capsys.readouterr()
    assert "Update the secret in your existing --env-file" in output.err
    assert services.secret not in output.out + output.err


def test_missing_saved_existing_env_does_not_create_default(services: Services, tmp_path: Path) -> None:
    source = write_import_source(tmp_path, services)
    args = [*paths(tmp_path), "--env-file", str(source), "--setup-only", "--resource-group", ""]
    assert local.main(args) == 0
    source.unlink()
    calls = len(services.calls)
    assert local.main([*paths(tmp_path), "--setup-only"]) == 1
    assert len(services.calls) == calls
    assert not (tmp_path / ".env").exists()


def test_new_custom_managed_env_can_still_be_created_and_rotated(services: Services, tmp_path: Path) -> None:
    destination = tmp_path / "custom.env"
    assert (
        local.main(
            [
                *paths(tmp_path),
                "--env-file",
                str(destination),
                "--setup-only",
                "--subscription",
                SUB,
                "--resource-group",
                "",
                "--rotate-secret",
            ]
        )
        == 0
    )
    assert destination.is_file()
    assert local.main([*paths(tmp_path), "--setup-only", "--rotate-secret"]) == 0
    assert services.count("az", "ad", "app", "credential", "reset") == 2
    assert not (tmp_path / ".env").exists()


def test_import_can_switch_from_read_only_file_to_managed_default(services: Services, tmp_path: Path) -> None:
    source = write_import_source(tmp_path, services)
    before = source.read_bytes()
    args = [*paths(tmp_path), "--env-file", str(source), "--setup-only", "--resource-group", ""]
    assert local.main(args) == 0
    assert local.main([*paths(tmp_path), "--import-env", str(source), "--setup-only"]) == 0
    assert source.read_bytes() == before
    assert local.load_env(tmp_path / ".env")["AZURE_CLIENT_SECRET"] == services.secret
    state = json.loads((tmp_path / "state/settings.json").read_text())
    assert state["preserveEnvFile"] is False


@pytest.mark.parametrize("role_kind", ["contributor", "owner", "web-roles"])
@pytest.mark.parametrize("interactive", [False, True])
def test_subscription_write_access_skips_initial_group_selection(
    services: Services, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, role_kind: str, interactive: bool
) -> None:
    save_credentials(tmp_path, services)
    services.grant(local.ROLES["Reader"], SCOPE)
    if role_kind == "web-roles":
        for role in local.WRITE_ROLES:
            services.grant(local.ROLES[role], SCOPE)
    else:
        services.grant(
            "b24988ac-6180-42a0-ab88-20f7382dd24c"
            if role_kind == "contributor"
            else "8e3af657-a8ff-443c-a75c-2fe8c4bcb635",
            SCOPE,
        )
    prompts = []

    def confirm_subscription(prompt: str) -> str:
        assert prompt.startswith("Use this subscription?")
        prompts.append(prompt)
        return "yes"

    monkeypatch.setattr(local.sys.stdin, "isatty", lambda: interactive)
    monkeypatch.setattr("builtins.input", confirm_subscription)
    assert local.main([*paths(tmp_path), "--setup-only"]) == 0
    assert len(prompts) == int(interactive)
    state = json.loads((tmp_path / "state/settings.json").read_text())
    assert state["resourceGroups"] == []
    assert services.count("az", "role", "assignment", "create") == 0
    assert services.count("az", "ad", "app", "create") == 0
    assert services.count("az", "ad", "app", "credential", "reset") == 0


@pytest.mark.parametrize(
    "access",
    [
        "plan-only",
        "website-only",
        "group-contributor",
        "conditional-contributor",
        "split-scopes",
        "custom-role",
    ],
)
def test_partial_or_scoped_access_still_asks_for_groups(
    services: Services, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, access: str
) -> None:
    save_credentials(tmp_path, services)
    services.grant(local.ROLES["Reader"], SCOPE)
    if access in {"plan-only", "split-scopes"}:
        services.grant(local.ROLES["Web Plan Contributor"], SCOPE)
    if access == "website-only":
        services.grant(local.ROLES["Website Contributor"], SCOPE)
    if access == "split-scopes":
        services.grant(local.ROLES["Website Contributor"], GROUP)
    if access in {"group-contributor", "conditional-contributor"}:
        services.grant(
            "b24988ac-6180-42a0-ab88-20f7382dd24c",
            GROUP if access == "group-contributor" else SCOPE,
        )
        if access == "conditional-contributor":
            services.grants[-1]["condition"] = "restricted"
    if access == "custom-role":
        services.grant(OTHER, SCOPE)
    prompts = []

    def select_groups(prompt: str) -> str:
        assert prompt.startswith("Resource groups for write access")
        prompts.append(prompt)
        return "rg-one"

    monkeypatch.setattr(local.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", select_groups)
    assert local.main([*paths(tmp_path), "--setup-only", "--subscription", SUB]) == 0
    assert len(prompts) == 1
    state = json.loads((tmp_path / "state/settings.json").read_text())
    assert state["resourceGroups"] == ["rg-one"]


def test_subscription_write_access_still_ensures_reader(services: Services, tmp_path: Path) -> None:
    save_credentials(tmp_path, services)
    for role in local.WRITE_ROLES:
        services.grant(local.ROLES[role], SCOPE)
    assert local.main([*paths(tmp_path), "--setup-only"]) == 0
    assert services.count("az", "role", "assignment", "create") == 1
    assert services.grants[-1]["roleDefinitionId"] == local.ROLES["Reader"]


def test_group_assignments_do_not_count_as_subscription_access() -> None:
    assignments = [
        {"roleDefinitionId": role, "scope": GROUP, "condition": None} for role in local.ROLES.values()
    ]
    assert not any(local.has_role_access(assignments, role, SCOPE) for role in local.WRITE_ROLES)
    inherited = [
        {
            "roleDefinitionId": "8e3af657-a8ff-443c-a75c-2fe8c4bcb635",
            "scope": "/providers/Microsoft.Management/managementGroups/parent",
            "condition": None,
        }
    ]
    assert all(local.has_role_access(inherited, role, SCOPE) for role in local.WRITE_ROLES)


def test_env_client_id_finds_identity_with_another_display_name(services: Services, tmp_path: Path) -> None:
    save_credentials(tmp_path, services)
    services.principals[0]["displayName"] = "my-local-development-app"
    for role in local.ROLES.values():
        services.grant(role, SCOPE)
    assert local.main([*paths(tmp_path), "--setup-only"]) == 0
    lookup = next(call for call in services.calls if call[:4] == ("az", "ad", "sp", "list"))
    assert lookup[lookup.index("--filter") + 1] == f"appId eq '{CLIENT}'"
    assert "--display-name" not in lookup

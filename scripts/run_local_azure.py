"""Prepare shared local Azure credentials and permissions, with optional Docker startup."""

from __future__ import annotations

import argparse
import fcntl
import getpass
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
# This module uses only the standard library, so setup needs no API dependencies.
sys.path.insert(0, str(ROOT / "apps/api"))
from app.env_file import read_env_file  # noqa: E402

LABEL = "io.azureops.local-state"
ROLES = {
    "Reader": "acdd72a7-3385-48ef-bd42-f606fba81ae7",
    "Web Plan Contributor": "2cc479cb-7b4d-49a8-b449-8c00fd0f0a4b",
    "Website Contributor": "de139f84-1756-47ae-9be6-808fbbe84772",
}
BROAD_ROLES = {
    "8e3af657-a8ff-443c-a75c-2fe8c4bcb635",  # Owner
    "b24988ac-6180-42a0-ab88-20f7382dd24c",  # Contributor
}
WRITE_ROLES = ("Web Plan Contributor", "Website Contributor")


class SetupError(Exception):
    pass


def info(message: str) -> None:
    print(f"[INFO] {message}", flush=True)


def command(*args: str, visible: bool = False, environment: dict[str, str] | None = None) -> str:
    result = subprocess.run(
        args,
        check=False,
        cwd=ROOT,
        text=True,
        env=environment,
        stdout=None if visible else subprocess.PIPE,
        stderr=None if visible else subprocess.PIPE,
    )
    if result.returncode:
        # Commands can return credentials. Avoid forwarding their output or arguments.
        raise SetupError(f"{' '.join(args[:3])} failed. Check your CLI login, permissions and network.")
    return result.stdout or ""


def azure(*args: str):
    try:
        return json.loads(command("az", *args, "--output", "json"))
    except ValueError:
        raise SetupError("Azure CLI returned an unexpected response.") from None


def identifier(value: str) -> str:
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise SetupError("Subscription, tenant and client IDs must be UUIDs.") from None


def private_write(path: Path, text: str) -> None:
    if path.is_symlink():
        raise SetupError(f"Use a regular file for {path}.")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def load_env(path: Path, *, secure_permissions: bool = True) -> dict[str, str]:
    if not path.exists():
        return {}
    if secure_permissions and path.is_symlink():
        raise SetupError(f"Use a regular file for {path}.")
    if secure_permissions:
        path.chmod(0o600)
    try:
        return read_env_file(path)
    except ValueError as error:
        raise SetupError(str(error)) from None


def import_credentials(source: Path, existing: dict[str, str]) -> dict[str, str]:
    if not source.is_file():
        raise SetupError(f"Import source does not exist or is not a file: {source}")
    imported = load_env(source, secure_permissions=False)
    required = ("AZURE_TENANT_ID", "AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET")
    if any(not imported.get(key) for key in required):
        raise SetupError("Import requires AZURE_TENANT_ID, AZURE_CLIENT_ID and AZURE_CLIENT_SECRET.")
    if not imported.get("AZUREOPS_SUBSCRIPTION_ID") and imported.get("AZURE_SUBSCRIPTION_ID"):
        imported["AZUREOPS_SUBSCRIPTION_ID"] = imported["AZURE_SUBSCRIPTION_ID"]
    merged = dict(existing)
    for key in ("AZURE_TENANT_ID", "AZURE_CLIENT_ID", "AZUREOPS_SUBSCRIPTION_ID"):
        if not imported.get(key):
            continue
        value = identifier(imported[key])
        if existing.get(key) and identifier(existing[key]) != value:
            raise SetupError(
                f"Imported {key} conflicts with the saved credentials. "
                "Use separate --state-dir and --env-file paths for another setup."
            )
        merged[key] = value
    merged["AZURE_CLIENT_SECRET"] = imported["AZURE_CLIENT_SECRET"]
    return merged


def save_env(path: Path, subscription: str, tenant: str, client: str, secret: str) -> None:
    if not secret or any(character in secret for character in "\r\n\0"):
        raise SetupError("The client secret must be a nonempty, single-line value.")
    # Escape dotenv interpolation while preserving literal quotes and backslashes.
    quoted_secret = secret.replace("\\", "\\\\").replace("$", "\\$").replace('"', '\\"')
    private_write(
        path,
        f"AZUREOPS_USE_MOCK=false\nAZUREOPS_ENVIRONMENT=development\n"
        f"AZUREOPS_SUBSCRIPTION_ID={subscription}\nAZUREOPS_MANAGEMENT_SCOPE=subscription\n"
        f'AZURE_TENANT_ID={tenant}\nAZURE_CLIENT_ID={client}\nAZURE_CLIENT_SECRET="{quoted_secret}"\n',
    )


def validate_secret(
    tenant: str, client: str, secret: str, attempts: int = 1, *, read_only: bool = False
) -> None:
    body = urllib.parse.urlencode(
        {
            "client_id": client,
            "client_secret": secret,
            "scope": "https://management.azure.com/.default",
            "grant_type": "client_credentials",
        }
    ).encode()
    request = urllib.request.Request(
        f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                if json.load(response).get("access_token"):
                    return
        except urllib.error.HTTPError as error:
            if attempt + 1 == attempts:
                if error.code in (400, 401):
                    if attempts > 1:
                        raise SetupError(
                            "The new credential is saved, but Azure is not accepting it yet. "
                            "Wait briefly and rerun without --rotate-secret."
                        ) from None
                    remedy = (
                        "Update the secret in your existing --env-file and rerun."
                        if read_only
                        else "Check the credentials file or use --rotate-secret to append a replacement."
                    )
                    raise SetupError(
                        f"Azure rejected the saved secret. {remedy} Existing credentials were preserved."
                    ) from None
                raise SetupError(
                    "Azure token validation failed. Retry after checking Azure availability."
                ) from None
        except (OSError, ValueError):
            if attempt + 1 == attempts:
                raise SetupError("Could not validate the secret. Check connectivity and retry.") from None
        if attempt + 1 < attempts:
            time.sleep(3)
    raise SetupError("Azure returned no access token. Check the identity and retry.")


@contextmanager
def selected_subscription(subscription: str):
    # Entra CLI commands use the default account and do not accept --subscription.
    previous = identifier(azure("account", "show")["id"])
    changed = previous != subscription
    if changed:
        command("az", "account", "set", "--subscription", subscription)
    try:
        yield
    finally:
        if changed:
            command("az", "account", "set", "--subscription", previous)


def find_identity(client: str | None, subscription: str) -> dict:
    with selected_subscription(subscription):
        return lookup_identity(client, subscription)


def lookup_identity(client: str | None, subscription: str) -> dict:
    def graph(*args: str):
        return azure("ad", *args)

    if client:
        principals = graph("sp", "list", "--filter", f"appId eq '{client}'")
    else:
        principals = [
            item
            for item in graph("sp", "list", "--display-name", "azureops-local")
            if item.get("displayName") == "azureops-local"
        ]
    if len(principals) > 1:
        raise SetupError("Several azureops-local identities exist. Select one with --client-id.")
    if principals:
        principal = principals[0]
        if principal.get("servicePrincipalType") != "Application":
            raise SetupError("Local Azure setup requires an application service principal.")
        return principal
    if client:
        app = graph("app", "show", "--id", client)
    else:
        apps = [
            item
            for item in graph("app", "list", "--display-name", "azureops-local")
            if item.get("displayName") == "azureops-local"
        ]
        if len(apps) > 1:
            raise SetupError("Several azureops-local app registrations exist. Select one with --client-id.")
        app = apps[0] if apps else graph("app", "create", "--display-name", "azureops-local")
    return graph("sp", "create", "--id", app["appId"])


def role_assignments(principal: str, scope: str, subscription: str) -> list[dict]:
    return azure(
        "role",
        "assignment",
        "list",
        "--assignee-object-id",
        principal,
        "--scope",
        scope,
        "--include-inherited",
        "--fill-principal-name",
        "false",
        "--fill-role-definition-name",
        "false",
        "--subscription",
        subscription,
    )


def has_role_access(assignments: list[dict], role: str, scope: str) -> bool:
    covering = BROAD_ROLES | {ROLES[role]}
    scope = scope.rstrip("/").lower()
    for assignment in assignments:
        assigned_scope = assignment.get("scope", "").rstrip("/").lower()
        # The scoped query includes management-group grants only when inherited.
        inherited_management_group = assigned_scope.startswith(
            "/providers/microsoft.management/managementgroups/"
        )
        covers_scope = assigned_scope and (
            scope == assigned_scope or scope.startswith(assigned_scope + "/") or inherited_management_group
        )
        if (
            covers_scope
            and not assignment.get("condition")
            and assignment["roleDefinitionId"].split("/")[-1].lower() in covering
        ):
            return True
    return False


def ensure_role(principal: str, role: str, scope: str, subscription: str) -> None:
    if has_role_access(role_assignments(principal, scope, subscription), role, scope):
        info(f"Reusing {role} access on {scope}.")
        return
    info(f"Granting {role} on {scope}.")
    azure(
        "role",
        "assignment",
        "create",
        "--assignee-object-id",
        principal,
        "--assignee-principal-type",
        "ServicePrincipal",
        "--role",
        ROLES[role],
        "--scope",
        scope,
        "--subscription",
        subscription,
    )


def start_container(args, state_path: Path, credentials: dict[str, str]) -> None:
    label = hashlib.sha256(str(state_path).encode()).hexdigest()
    existing = command(
        "docker",
        "container",
        "ls",
        "--all",
        "--filter",
        f"name=^/{args.container_name}$",
        "--format",
        "{{.ID}}",
    ).strip()
    if existing:
        labels = (
            json.loads(
                command(
                    "docker",
                    "container",
                    "inspect",
                    args.container_name,
                    "--format",
                    "{{json .Config.Labels}}",
                )
            )
            or {}
        )
        if labels.get(LABEL) != label:
            raise SetupError(
                f"Container {args.container_name} belongs to another setup. "
                "Choose a different --container-name or remove that container yourself."
            )
    info("Building the local image with Docker's cache.")
    command("docker", "build", "--tag", "azureops:local", ".", visible=True)
    if existing:
        command("docker", "container", "rm", "--force", args.container_name)
    info(f"Starting container {args.container_name}.")
    command(
        "docker",
        "run",
        "--detach",
        "--init",
        "--name",
        args.container_name,
        "--label",
        f"{LABEL}={label}",
        "--publish",
        f"127.0.0.1:{args.port}:8000",
        *(argument for name in credentials for argument in ("--env", name)),
        "azureops:local",
        environment={**os.environ, **credentials},
    )
    url = f"http://127.0.0.1:{args.port}"
    for _ in range(30):
        try:
            with urllib.request.urlopen(f"{url}/api/v1/health", timeout=2) as response:
                if json.load(response).get("status") == "ok":
                    info(f"AzureOps is ready at {url}")
                    info(f"Stop it with: docker stop {args.container_name}")
                    return
        except (OSError, ValueError):
            pass
        time.sleep(2)
    raise SetupError(f"Container did not become ready. Check: docker logs {args.container_name}")


def setup(args) -> None:
    state_path = args.state_dir / "settings.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    if not isinstance(state, dict):
        raise SetupError(f"Expected a JSON object in {state_path}.")
    credentials = load_env(args.env_file, secure_permissions=not args.preserve_env_file)
    if args.preserve_env_file and any(
        not credentials.get(key) for key in ("AZURE_TENANT_ID", "AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET")
    ):
        raise SetupError(
            "An existing --env-file must contain AZURE_TENANT_ID, AZURE_CLIENT_ID and AZURE_CLIENT_SECRET. "
            "The file was left unchanged."
        )
    if not credentials.get("AZUREOPS_SUBSCRIPTION_ID") and credentials.get("AZURE_SUBSCRIPTION_ID"):
        credentials["AZUREOPS_SUBSCRIPTION_ID"] = credentials["AZURE_SUBSCRIPTION_ID"]
    if args.import_env:
        credentials = import_credentials(args.import_env, credentials)
    saved_subscriptions = [
        identifier(value)
        for value in (
            args.subscription,
            state.get("subscriptionId"),
            credentials.get("AZUREOPS_SUBSCRIPTION_ID"),
        )
        if value
    ]
    if len(set(saved_subscriptions)) > 1:
        raise SetupError("The saved subscription differs. Use separate --state-dir and --env-file paths.")
    subscription = saved_subscriptions[0] if saved_subscriptions else None
    account_args = ("--subscription", subscription) if subscription else ()
    try:
        account = azure("account", "show", *account_args)
        command(
            "az",
            "account",
            "get-access-token",
            *account_args,
            "--query",
            "expiresOn",
            "--output",
            "tsv",
        )
    except SetupError:
        if not sys.stdin.isatty():
            raise SetupError("Sign in with az login, then rerun the script.") from None
        saved_tenant = state.get("tenantId") or credentials.get("AZURE_TENANT_ID")
        login_args = ("--tenant", identifier(saved_tenant)) if saved_tenant else ()
        command("az", "login", *login_args, "--output", "none", visible=True)
        account = azure("account", "show", *account_args)
    subscription = identifier(account["id"])
    tenant = identifier(account["tenantId"])
    if account.get("environmentName", "AzureCloud") != "AzureCloud":
        raise SetupError("This local setup supports Azure public cloud.")
    for saved in (state.get("tenantId"), credentials.get("AZURE_TENANT_ID")):
        if saved and identifier(saved) != tenant:
            raise SetupError("The saved tenant differs. Use separate --state-dir and --env-file paths.")
    info(f"Using subscription {account['name']} ({subscription}).")
    if not state and not args.subscription and sys.stdin.isatty():
        if input("Use this subscription? [Y/n] ").strip().lower() not in (
            "",
            "y",
            "yes",
        ):
            raise SetupError("Choose the subscription with az account set or --subscription, then rerun.")
    groups = args.resource_group if args.resource_group is not None else state.get("resourceGroups")
    if groups is not None and (
        not isinstance(groups, list) or any(not isinstance(group, str) for group in groups)
    ):
        raise SetupError("Saved resourceGroups must be a list of group names.")
    client_ids = [
        identifier(value)
        for value in (
            args.client_id,
            state.get("clientId"),
            credentials.get("AZURE_CLIENT_ID"),
        )
        if value
    ]
    if len(set(client_ids)) > 1:
        raise SetupError(
            "The selected and saved client IDs differ. Use separate state and credentials files."
        )
    if credentials.get("AZURE_CLIENT_SECRET") and not credentials.get("AZURE_CLIENT_ID"):
        raise SetupError("The credentials file has a secret but no AZURE_CLIENT_ID. Add its client ID.")
    secret_validated = False
    if (args.import_env or args.preserve_env_file) and not args.rotate_secret:
        validate_secret(
            tenant, client_ids[0], credentials["AZURE_CLIENT_SECRET"], read_only=args.preserve_env_file
        )
        secret_validated = True
    principal = find_identity(client_ids[0] if client_ids else None, subscription)
    client = identifier(principal["appId"])
    info(f"Using local identity {principal['displayName']} ({client}).")
    scope = f"/subscriptions/{subscription}"
    subscription_roles = role_assignments(principal["id"], scope, subscription)
    subscription_write_access = all(has_role_access(subscription_roles, role, scope) for role in WRITE_ROLES)
    if subscription_write_access:
        info(
            "Existing subscription-wide permissions cover tier and Always On changes in all resource groups."
        )
        if groups is None:
            groups = []
    if groups is None:
        if not sys.stdin.isatty():
            raise SetupError("Specify --resource-group NAME, or --resource-group '' to add no write roles.")
        answer = input("Resource groups for write access (comma separated, blank adds no write roles): ")
        groups = answer.split(",")
    groups = list(dict.fromkeys(group.strip() for group in groups if group.strip()))
    for group in groups:
        azure("group", "show", "--name", group, "--subscription", subscription)
    private_write(
        state_path,
        json.dumps(
            {
                "subscriptionId": subscription,
                "tenantId": tenant,
                "clientId": client,
                "resourceGroups": groups,
                "envFile": str(args.env_file),
                "preserveEnvFile": args.preserve_env_file,
            },
            indent=2,
        )
        + "\n",
    )
    secret = credentials.get("AZURE_CLIENT_SECRET", "")
    new_secret = False
    if args.rotate_secret or not secret:
        if not args.rotate_secret:
            if not sys.stdin.isatty():
                raise SetupError(
                    f"No saved secret in {args.env_file}. Run interactively to enter it, "
                    "or use --rotate-secret to append a new secret."
                )
            secret = getpass.getpass(
                "Existing client secret (hidden, Enter to create an additional secret): "
            )
        if args.rotate_secret or not secret:
            info("Appending a local development credential. Existing credentials will be preserved.")
            with selected_subscription(subscription):
                secret = azure(
                    "ad",
                    "app",
                    "credential",
                    "reset",
                    "--id",
                    client,
                    "--append",
                    "--display-name",
                    "azureops-local-docker",
                    "--years",
                    "1",
                )["password"]
            new_secret = True
        # Save before validation so an interrupted run can reuse the new credential.
        save_env(args.env_file, subscription, tenant, client, secret)
    if not secret_validated:
        validate_secret(tenant, client, secret, attempts=4 if new_secret else 1)
    if not args.preserve_env_file:
        save_env(args.env_file, subscription, tenant, client, secret)
    ensure_role(principal["id"], "Reader", scope, subscription)
    if not subscription_write_access:
        for group in groups:
            group_scope = f"{scope}/resourceGroups/{group}"
            for role in WRITE_ROLES:
                ensure_role(principal["id"], role, group_scope, subscription)
    if args.setup_only:
        info(f"Local Azure setup is ready. Both local modes can use {args.env_file}.")
    else:
        start_container(
            args,
            state_path,
            {
                **credentials,
                "AZUREOPS_USE_MOCK": "false",
                "AZUREOPS_ENVIRONMENT": "development",
                "AZUREOPS_SUBSCRIPTION_ID": subscription,
                "AZUREOPS_MANAGEMENT_SCOPE": credentials.get(
                    "AZUREOPS_MANAGEMENT_SCOPE", credentials.get("MANAGEMENT_SCOPE", "subscription")
                ),
                "AZURE_TENANT_ID": tenant,
                "AZURE_CLIENT_ID": client,
                "AZURE_CLIENT_SECRET": secret,
            },
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="run-local-azure.sh", description=__doc__)
    parser.add_argument(
        "--setup-only", action="store_true", help="Prepare credentials and permissions without Docker."
    )
    parser.add_argument(
        "--import-env",
        type=Path,
        help="Import existing service principal credentials without changing the source.",
    )
    parser.add_argument(
        "--subscription",
        help="Subscription ID for first setup. Later runs use the saved ID.",
    )
    parser.add_argument(
        "--resource-group",
        action="append",
        help="Write scope when subscription-wide access is missing. Repeat for multiple groups.",
    )
    parser.add_argument("--client-id", help="Existing local service principal client ID.")
    parser.add_argument(
        "--rotate-secret",
        action="store_true",
        help="Append and save a new one-year secret.",
    )
    parser.add_argument(
        "--state-dir",
        type=Path,
        default=ROOT / ".azureops/local",
        help="Setup state. Defaults to <repo>/.azureops/local.",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        help="Reuse an existing file without changing it. Defaults to the saved path or <repo>/.env.",
    )
    parser.add_argument("--container-name", default="azureops-local")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    try:
        for tool in ("az",) if args.setup_only else ("az", "docker"):
            if not shutil.which(tool):
                raise SetupError(f"Install {tool} before running local Azure setup.")
        if (
            not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", args.container_name)
            or not 1 <= args.port <= 65535
        ):
            raise SetupError("Use a valid Docker container name and a port between 1 and 65535.")
        args.state_dir = args.state_dir.expanduser().absolute()
        settings_path = args.state_dir / "settings.json"
        saved = json.loads(settings_path.read_text()) if settings_path.exists() else {}
        if not isinstance(saved, dict):
            raise SetupError(f"Expected a JSON object in {settings_path}.")
        explicit_env_file = args.env_file is not None
        import_to_default = not explicit_env_file and args.import_env and saved.get("preserveEnvFile", False)
        if args.env_file is None:
            args.env_file = Path(
                ROOT / ".env" if import_to_default else saved.get("envFile") or ROOT / ".env"
            )
        args.env_file = args.env_file.expanduser().absolute()
        if args.env_file.exists() and not args.env_file.is_file():
            raise SetupError(f"Use a regular credentials file for {args.env_file}.")
        args.preserve_env_file = saved.get("preserveEnvFile", False)
        if explicit_env_file:
            args.preserve_env_file = args.env_file.exists()
        elif import_to_default:
            args.preserve_env_file = False
        if not isinstance(args.preserve_env_file, bool):
            raise SetupError(f"Expected preserveEnvFile to be a boolean in {settings_path}.")
        if args.preserve_env_file:
            if not args.env_file.is_file():
                raise SetupError(f"The saved --env-file is missing or is not a file: {args.env_file}")
            if args.import_env or args.rotate_secret:
                raise SetupError(
                    "An existing --env-file is read-only. Update that file yourself; "
                    "--import-env and --rotate-secret require a script-managed credentials file."
                )
        if args.import_env:
            args.import_env = args.import_env.expanduser().absolute()
            if args.import_env.resolve() == args.env_file.resolve():
                raise SetupError("The import source and credentials destination must be different files.")
        for path in (args.env_file, args.state_dir):
            if path.is_symlink():
                raise SetupError(f"Use a regular path for {path}.")
        if args.state_dir.resolve() == ROOT:
            raise SetupError("Use a subdirectory for local setup state.")
        if not args.preserve_env_file:
            args.env_file.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=args.env_file.parent):
                pass
        if not args.setup_only:
            command("docker", "info", "--format", "{{.ServerVersion}}")
        args.state_dir.mkdir(parents=True, exist_ok=True)
        args.state_dir.chmod(0o700)
        with (args.state_dir / "setup.lock").open("a") as lock:
            os.chmod(lock.name, 0o600)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SetupError("Another local Azure setup is running for this state directory.") from None
            setup(args)
        return 0
    except (SetupError, OSError, ValueError, KeyError) as error:
        message = (
            str(error)
            if isinstance(error, SetupError)
            else "Local setup failed. Check the state files and CLI responses."
        )
        print(f"[ERROR] {message}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print(
            "\nLocal setup cancelled. Saved credentials and Azure grants are retained.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())

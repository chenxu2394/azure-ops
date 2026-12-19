# Local development

The dashboard gets all resource data from the API. The backend uses in-memory mock data by default. Local development skips App Service Easy Auth, so keep the app on localhost, especially when using real Azure credentials.

## Combined container with mock data

Docker is the only prerequisite. You can try the app without an Azure account. Start Docker Desktop or another Docker daemon and run these commands from the repository root.

```sh
docker build -t azureops:local .
docker run --rm -p 127.0.0.1:8000:8000 azureops:local
```

Open the [dashboard](http://localhost:8000) or [API documentation](http://localhost:8000/docs). The mock provider serves `ExampleGroup` and keeps changes in memory. Stop the container with Ctrl+C before starting another server on port 8000.

## Frontend and backend separately with mock data

Install Node.js 22, pnpm 10, Python 3.12+, and uv. Start each terminal in the repository root.

In the first terminal, install the JavaScript dependencies from the same lockfile used by CI and Docker, then start Vite.

```sh
pnpm install --frozen-lockfile
pnpm run dev:web
```

In the second terminal, start the mock backend. This command forces mock mode even if you previously configured Azure access.

```sh
cd apps/api
uv sync
AZUREOPS_USE_MOCK=true uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open [http://localhost:5173](http://localhost:5173). Vite forwards `/api` requests to `http://localhost:8000`.

**API connected** means the dashboard can read data from the backend, including in mock mode. If you see **API unavailable**, check that the backend is running on port 8000 and select **Refresh**. The dashboard clears resource data and disables changes until it can reload the data.

## Local Azure mode

**Changes in Azure mode affect real resources.** Both local modes use a service principal. The setup script creates or reuses `.env` in the repository root by default, or you can select an existing credentials file with `--env-file`. A fresh clone needs no pre-filled credentials file.

### Prepare local Azure access

Install Azure CLI, Bash and Python 3.10+ on macOS, Linux or WSL. Run this command from the repository root. Docker is optional for setup.

```sh
./scripts/run-local-azure.sh --setup-only
```

On first setup, the script uses your Azure CLI session or starts `az login`. Confirm the subscription. It checks the local service principal's subscription-wide write permissions before asking for resource groups, and skips that question when access already covers all groups. Otherwise, enter the groups where you want write access; leave the list blank to add no write roles. The account performing setup needs permission to create Entra applications and assign roles only if those resources or grants are missing.

The script reuses the saved identity or finds an application named `azureops-local`, creating its application and service principal if missing. It reuses a saved secret. Otherwise, it asks for an existing secret with hidden input; press Enter to append a new credential if you have no saved value. Azure cannot retrieve the value of an existing secret.

In `.env`, `AZURE_CLIENT_ID` is the application's client ID. The script uses it to look up the service principal in the directory identified by `AZURE_TENANT_ID`, which must match the subscription's tenant. Azure returns the identity's display name, such as `azureops-local`; the file can identify an application with any display name. `AZURE_CLIENT_SECRET` authenticates that application. Azure role assignments belong to the service principal's object ID and are stored in Azure.

Setup prepares `.env` in the repository root and checks credentials and permissions. Its default paths are tied to the checkout, so they also work when the launcher is called from another working directory. Repeating `--setup-only` reuses the saved identity, secret and choices. It neither requires Docker nor starts, stops or replaces a container.

The root [`.env.example`](../.env.example) is an optional reference for the settings written to the repository-root `.env`. The setup script generates the real file; the normal procedure requires no copying or manual editing of the example.

### Frontend and backend separately with Azure

Install Node.js 22, pnpm 10, Python 3.12+ and uv. After [preparing access](#prepare-local-azure-access), start each terminal in the repository root.

In the frontend terminal, install dependencies and start Vite.

```sh
pnpm install --frozen-lockfile
pnpm run dev:web
```

In the backend terminal, install dependencies and start the API. It automatically loads the repository-root `.env` for application settings and Azure credentials.

```sh
cd apps/api
uv sync
uv run uvicorn app.main:app \
  --reload --host 127.0.0.1 --port 8000
```

The default file is tied to the repository location, independent of the working directory. Only the repository-root `.env` is loaded automatically. Exported shell variables take precedence over root-file values, so clear conflicting Azure credentials or `AZUREOPS_*` values from the terminal before starting.

For an optional override, create a credentials file and select it explicitly. From `apps/api`, run:

```sh
uv run --env-file /path/to/.env.custom uvicorn app.main:app \
  --reload --host 127.0.0.1 --port 8000
```

Replace `/path/to/.env.custom` with the actual file path. The file can have any name or location. uv supplies its values to the process, where they override the root-file defaults. The selected file should configure real Azure mode and development authentication, as shown in [`.env.example`](../.env.example). The backend uses the resolved tenant ID, client ID and client secret for Azure operations.

Open [http://localhost:5173](http://localhost:5173). Vite forwards `/api` requests to the backend on port 8000. Restart the backend after changing the shared file.

### Combined Docker container with Azure

Stop any backend or container using port 8000. Start Docker and run this command from the repository root.

```sh
./scripts/run-local-azure.sh
```

The same command can perform first setup and start Docker in one run. It reuses the repository-root `.env` and the saved choices. If you previously selected an existing `--env-file`, it reuses that path instead. It validates the secret, checks permissions, builds with Docker's cache and starts `azureops-local` in the background.

Open [http://localhost:8000](http://localhost:8000). Stop it with the following command.

```sh
docker stop azureops-local
```

Run the launcher again after changing the file. It replaces only a container labeled as belonging to this setup, after a successful build. The `.dockerignore` file excludes credentials from the build context.

Both local modes skip user sign-in and the owner/partner policy. All requests use the local service principal. Keep servers bound to `127.0.0.1`; the Docker launcher sets this binding automatically.

### Permissions and saved configuration

| Role | Scope added when missing | Use |
| --- | --- | --- |
| Reader | Selected subscription | Inspect resource groups, plans and web apps |
| [Web Plan Contributor](https://learn.microsoft.com/en-us/azure/role-based-access-control/built-in-roles/web-and-mobile#web-plan-contributor) | Selected resource groups | Change plan tiers |
| [Website Contributor](https://learn.microsoft.com/en-us/azure/role-based-access-control/built-in-roles/web-and-mobile#website-contributor) | Selected resource groups | Read and update web app configuration, including Always On |

These roles also permit other management operations in their assigned scope. If a plan and its web apps are in separate resource groups, include both groups. Existing assignments are reused, including inherited assignments and broader Owner or Contributor grants. Leaving the group list blank preserves any write access the identity already has. The script does not revoke permissions.

The group-selection shortcut recognizes unconditional Owner or Contributor access, or both Web Plan Contributor and Website Contributor, covering the whole subscription. Inherited management-group grants count when they cover that subscription. Resource-group-only grants, conditional assignments and custom roles do not trigger this shortcut. Explicit or saved group selections are retained. Reader access is still checked separately, and no new write grants are added when subscription-wide access already covers both operations.

Script-managed credentials are stored in the repository-root `.env` with file mode `600` by default. An existing file selected with `--env-file` stays in place with its permissions unchanged. Choices, including the credentials path and whether the file is read-only, are stored in `.azureops/local/settings.json` under the repository root. Both `.env` files and `.azureops/` are ignored by Git and excluded from Docker's build context. Keep credentials private. Keep this local identity separate from the AzureOps Entra sign-in application. The deployed App Service uses its [managed identity](identity-and-access.md) for Azure calls.

To select the subscription and writable group explicitly, use the following command. Repeat `--resource-group` for multiple groups. A later invocation with these flags replaces the saved group selection while leaving existing Azure grants in place.

```sh
./scripts/run-local-azure.sh --setup-only \
  --subscription '<subscription-id>' \
  --resource-group '<resource-group-to-manage>'
```

Use `--client-id '<application-client-id>'` for an existing local identity with another name or when more than one `azureops-local` exists. The script temporarily selects the saved subscription for Entra operations, then restores your previous Azure CLI selection.

To use an optional custom credentials file with Docker, pass `--env-file .env.custom` to the launcher. An existing file is read without changing its contents, comments, permissions or modification time. It must contain `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and `AZURE_CLIENT_SECRET`; select the subscription with `AZUREOPS_SUBSCRIPTION_ID` (or `AZURE_SUBSCRIPTION_ID`), `--subscription`, or the Azure CLI selection. The chosen file is remembered for later launcher runs. `--rotate-secret` and `--import-env` cannot write to an existing file selected with `--env-file`.

To copy credentials from another file into the managed root `.env`, use `--setup-only --import-env .env.custom`. This optional import validates the secret, leaves the source unchanged and imports identity and subscription values rather than unrelated application settings. Conflicting saved IDs are rejected, and an invalid secret leaves the destination credentials unchanged.

For an independent setup in the same checkout, also use a separate state directory such as `--state-dir .azureops/another-setup`. Keep passing that state directory on later script runs. Docker supports `--container-name` and `--port` overrides; repeat those overrides on later runs.

A saved secret is validated on each script run. For a script-managed file, append a new one-year credential and update the file with the following command. Other credentials on the application remain valid. For an existing read-only file selected with `--env-file`, update the secret in that file yourself instead.

```sh
./scripts/run-local-azure.sh --setup-only --rotate-secret
```

New credentials are saved before validation so an interrupted run can reuse them. If Azure has not accepted a newly created credential yet, wait briefly and rerun without `--rotate-secret`. Review obsolete credentials in the app registration after confirming the replacement works. The tenant's credential lifetime policy can affect creation. Restart the backend or rerun the Docker launcher to load the updated file.

Use `--help` to see all options. In a noninteractive shell, pass `--subscription` on first setup. Supply `--resource-group` when subscription-wide write access is missing, or `--resource-group ''` to select no new write grants. A detected subscription-wide grant skips this requirement. Supply existing credentials with `--import-env` or `--env-file`, or explicitly use `--rotate-secret` to create a credential.

### Troubleshooting local Azure

- If the Azure CLI session expires during setup, sign in with `az login` and rerun the script.
- If the saved credentials path no longer exists, pass `--env-file .env` (or the intended custom path) to select the current file.
- If credentials are rejected, update your existing read-only file, import a valid saved secret, or use `--rotate-secret` for a script-managed file. A rejected import leaves the existing destination credentials in place.
- If an operation returns 403, check the target resource group's role assignments. New grants can take several minutes to apply. Then select **Refresh** in the dashboard.
- If an existing grant uses a custom role or a role-assignment condition, the script may still request the standard role. Review the requested scope before granting access.
- If the container name is occupied by another setup, choose a different `--container-name`. If port 8000 is in use, stop the other server or choose `--port`.
- If Docker startup fails, inspect `docker logs azureops-local`. The health check confirms the API is running. Verify that the dashboard lists your subscription's resources too.
- Always On requires B1 or higher. Disable it for every app on a plan before switching that plan to F1.

This script manages the local identity, role grants and optional container. It does not run production bootstrap or change GitHub settings.

# AzureOps

AzureOps is a web app for inspecting resource groups, App Service Plans, and their web apps in an Azure subscription. Changing a plan's tier affects every app on that plan. You can set Always On for each web app individually.

The React frontend and FastAPI backend run in one container on Azure App Service. GitHub Actions deploys the container and infrastructure. Microsoft Entra ID signs in users. The owner can work with all resource groups in the subscription and can optionally give partners access to selected groups.

## Quick start with mock data

You only need Docker. No Azure account is required. Start Docker and run these commands from the repository root.

```sh
docker build -t azureops:local .
docker run --rm -p 127.0.0.1:8000:8000 azureops:local
```

Open [http://localhost:8000](http://localhost:8000) and look for `ExampleGroup`. The backend supplies the mock data and keeps your changes in memory until you stop the container with Ctrl+C.

To run the frontend and backend separately, install Node.js 22, pnpm 10, Python 3.12+, and uv. See [local development](docs/local-development.md) for startup commands and Azure authentication.

To test with real Azure resources, see [local Azure setup](docs/local-development.md#local-azure-mode). Docker and separate backend runs share the repository-root `.env`; `--env-file` supports other credentials files.

## Deploy to your own Azure subscription

Follow the [deployment guide](docs/deployment.md) to set up AzureOps under your GitHub account or organization. The workflow publishes a **public container image** even if your repository is private. The dashboard requires Entra sign-in.

1. Publish a copy of the repository to your GitHub account and select your Azure subscription.
2. Copy [the example configuration](infra/deployment.config.example.json) to `infra/deployment.config.json`. Choose resource names and set your Entra user object ID. For owner-only access, replace the sample partner list with `"partners": []`.
3. Review the [bootstrap permissions](docs/identity-and-access.md#before-running-bootstrap), then run `./scripts/bootstrap-azure.sh`. Bootstrap [checks the web app name](docs/deployment.md#4-run-bootstrap) before changing Azure or GitHub settings.
4. Run **Deploy AzureOps** in GitHub Actions. After the first image is published, make the GitHub Container Registry (GHCR) package public and rerun the workflow.
5. [Verify the deployment](docs/deployment.md#7-verify-the-deployment) by checking the health endpoint, signing in and confirming the expected resource groups.

## Repository

- `apps/web`: frontend.
- `apps/api`: API and Azure Resource Manager integration.
- `infra`: Bicep templates for AzureOps and its Azure permissions.
- `scripts`: repeatable bootstrap and deployment configuration checks.
- `Dockerfile`: combined frontend and API image.

## Documentation

- [Architecture](docs/architecture.md): how the components connect.
- [Local development](docs/local-development.md): Docker and separate frontend/backend runs.
- [Deployment](docs/deployment.md): configuration, bootstrap, GitHub Actions, and GHCR.
- [Infrastructure](docs/infrastructure.md): Bicep stages and Azure RBAC scopes.
- [Identities and access](docs/identity-and-access.md): sign-in, deployment, runtime identity, and partner limits.

## License

AzureOps is available under the [MIT License](LICENSE).

# AzureOps infrastructure

Deployment has four stages. Bootstrap establishes the GitHub deployment boundary; the workflow then provisions the hosting plan and web app, and grants the web app identity its runtime roles.

```text
bootstrap/main.bicep
  ├── configured bootstrap resource group
  │   ├── user-assigned GitHub deployment identity
  │   └── branch-scoped federated credential
  ├── configured AzureOps application resource group
  │   └── Contributor for the GitHub deployment identity
  └── User Access Administrator at subscription scope

platform.bicep
  └── AzureOps App Service Plan

main.bicep
  ├── AzureOps web app
  ├── combined frontend/API container configuration
  ├── system-assigned managed identity
  └── application configuration

reconcile-runtime-roles.sh (run by the deployment workflow)
  └── subscription Azure resource RBAC assignments
```

[`platform.bicep`](../infra/platform.bicep) creates the AzureOps hosting plan at F1 (Free) only if it is missing. Later deployments preserve its current tier.

[`main.bicep`](../infra/main.bicep) defaults to production mode with Always On disabled for the AzureOps web app. It requires a full container image reference. GitHub Actions supplies the GHCR image tagged with the commit SHA.

The dashboard and API support changes between **F1, B1, B2, and B3** for managed App Service Plans. A tier change affects every app on the plan. Always On is configured per web app. Before switching to F1, disable Always On for every app on the plan.

The dashboard previews each tier change before you confirm it. If the plan's tier has changed since the preview, the API rejects the update. To restore a previous tier, select it and confirm the change.

The GitHub deployment identity is separate from the App Service runtime identity. Bootstrap grants it Contributor on the configured AzureOps application resource group and User Access Administrator at subscription scope so the application deployment can create the runtime RBAC assignments. Production AzureOps uses subscription scope for owner access to all resource groups.

The workflow grants the web app's system-assigned managed identity Reader, Web Plan Contributor, and Website Contributor on the subscription selected during bootstrap. It reuses existing role assignments. FastAPI uses this identity for Azure Resource Manager calls. See [identities and access](identity-and-access.md) for details.

App Service `authsettingsV2` requires Microsoft Entra sign-in. The workflow keeps public network access disabled while applying the web app and authentication settings, then enables it when deployment succeeds. See [deployment](deployment.md) for bootstrap inputs, GitHub configuration, and image publishing.


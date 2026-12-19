# AzureOps identities and access

AzureOps separates human sign-in, deployment, and Azure operations. The account that runs bootstrap sets up the other identities; it is not automatically the AzureOps owner. `ownerObjectId` names the user who gets full access inside the web app.

| Actor                        | Purpose                                                                             | Azure permissions                                                                                       |
| ---------------------------- | ----------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| Owner and partners           | Sign in through Microsoft Entra ID and App Service Easy Auth                        | No direct Azure RBAC assignment is needed to use AzureOps                                               |
| GitHub deployment identity   | A user-assigned managed identity used by GitHub Actions through OIDC                | Contributor on the AzureOps application resource group; User Access Administrator at subscription scope |
| App Service runtime identity | A system-assigned managed identity used by FastAPI for Azure Resource Manager calls | Reader, Web Plan Contributor, and Website Contributor at subscription scope                             |

```mermaid
flowchart TB
    OP["Bootstrap operator"] --> BOOT["Bootstrap script"]
    BOOT --> SIGN["Entra sign-in application"]
    BOOT --> DEP["GitHub deployment identity"]

    GH["GitHub Actions"] -->|OIDC sign-in| DEP
    DEP -->|Deploy web app and assign runtime roles| APP["AzureOps App Service"]
    APP --> RUN["App Service runtime identity"]

    OWNER["Owner"] --> SIGN
    PARTNERS["Partners"] --> SIGN
    SIGN --> EASY["Easy Auth"]
    EASY --> API["FastAPI access policy"]
    API -->|Azure calls using runtime identity| RUN
    RUN --> ARM["Azure Resource Manager"]
```

## Local development access

The [local setup script](../scripts/run-local-azure.sh) prepares the repository-root `.env` for both Docker and separate frontend/backend runs. Use `--setup-only` to prepare access without Docker. The separate backend loads the root `.env` automatically. The script reuses the saved service principal or finds an application named `azureops-local`, creating it if missing. It adds Reader on the selected subscription and Web Plan Contributor and Website Contributor on the resource groups you choose, only where equivalent access is missing. Inherited assignments and broader Owner or Contributor roles are reused.

The script skips the resource-group question when the local identity already has unconditional Owner or Contributor access across the subscription, or both Web Plan Contributor and Website Contributor covering the subscription. It also recognizes inherited grants that cover the subscription. Reader access is still checked, and explicit or saved group selections are retained. Partial, resource-group-only, conditional or custom-role access keeps the normal group-selection procedure.

`AZURE_CLIENT_ID` in `.env` identifies the application registration. The script looks up its service principal in the subscription's Entra tenant, checks that the tenant matches `AZURE_TENANT_ID`, and reads the display name from Azure. That name defaults to `azureops-local` when the script creates the application. The client secret authenticates the application; its Azure permissions are assigned to the service principal's object ID. When a client ID is provided or saved, it takes precedence over searching by display name.

The script stores the selected subscription, identity, resource groups and credentials path in `.azureops/local/settings.json` under the repository root, and validates the client secret on each run. The `.env` files and `.azureops/` state directory are ignored by Git and excluded from Docker's build context. For an optional custom file, use `--env-file .env.custom` to read it unchanged, or `--import-env .env.custom` to copy its credentials into the managed root file. For script-managed files, a missing secret triggers a prompt for an existing value or an additional credential; `--rotate-secret` appends a replacement while preserving other credentials. Update read-only files yourself. See [local development](local-development.md#local-azure-mode) for setup and startup commands.

Both local modes skip user sign-in and the owner/partner policy. All requests use the local service principal, whose Azure role assignments determine which operations are allowed. Keep servers bound to `127.0.0.1` and the credentials file private.

## Before running bootstrap

Use a dedicated GitHub repository, Azure resource groups, deployment identity and Entra sign-in application. Check the names and subscription in the confirmation prompt. Bootstrap can change existing resources with matching names.

- **GitHub.** Bootstrap switches the repository to GitHub's default immutable OIDC subject format. Other workflows that rely on a custom or name-based subject may lose access. It also writes [repository secrets and variables](deployment.md#reference).
- **Azure.** The deployment identity can assign roles across the subscription. Restrict who can change the deployment branch and its workflows. Reusing the same identity for another repository or branch replaces its `azureops-main` federated credential.
- **Entra.** Bootstrap looks up the sign-in application by display name, which defaults to `<azureOpsWebApp>-signin`. If it finds one match, it updates that application's redirect URI, sign-in settings and requested permissions. Choose a unique `AZUREOPS_AUTH_APP_NAME` if an unrelated application already uses the name.
- **Assignments.** Bootstrap requires assignment to the enterprise application. It removes direct assignments outside the configured owner and partner list. With `"partners": []`, only the owner remains assigned. Keep the application dedicated to AzureOps.

## Bootstrap and deployment

1. The bootstrap operator runs `scripts/bootstrap-azure.sh` with permission to create Azure resources, grant Azure RBAC roles, and configure the Entra sign-in application, including tenant admin consent.
2. Bootstrap creates the GitHub deployment identity and its branch-specific OIDC trust. It grants that identity Contributor on the resource group holding the AzureOps plan and web app, plus User Access Administrator at subscription scope. Contributor can manage the hosting resources; User Access Administrator lets the deployment assign roles to another identity.
3. Bootstrap creates or reuses the Entra sign-in application, requires direct user assignment, and assigns the configured owner and partners. This sign-in application is separate from both managed identities.
4. GitHub Actions exchanges its OIDC token for an Azure token as the deployment identity. It creates the App Service and its system-assigned runtime identity, then uses Azure CLI to assign Reader, Web Plan Contributor, and Website Contributor to that runtime identity at subscription scope. The role-assignment step checks for existing grants so repeated deployments reuse them.

## When someone uses AzureOps

1. Easy Auth redirects the visitor to Entra sign-in. Entra requires assignment to the AzureOps sign-in application. FastAPI also checks the signed-in user's tenant and object ID before serving production pages or API requests. The public `GET /api/v1/health` endpoint is the exception.
2. FastAPI permits the owner to use all resource groups in the selected subscription. With `"partners": []`, it denies all other users. A listed partner with `"resourceGroups": []` can sign in but has no resource-group access.
3. For an allowed request, FastAPI uses the App Service runtime identity to call Azure Resource Manager. The visitor's personal Azure token is not used for that operation.

## Permission boundaries

- Partner limits are enforced by FastAPI. The shared runtime identity has subscription-level Azure permissions, so Azure RBAC does not independently enforce each partner's group list.
- Entra Global Administrators can bypass the sign-in application's assignment requirement. FastAPI's production identity check still rejects anyone who is not the configured owner or a configured partner.
- User Access Administrator at subscription scope gives the GitHub deployment identity broad role-assignment authority. The deployment code uses it to grant the runtime identity's roles, but Azure does not limit that role to this one recipient.
- The GitHub deployment identity uses OIDC rather than a stored Azure client secret. Easy Auth uses a separate Entra sign-in application and credential.

The implementation is in [bootstrap](../scripts/bootstrap-azure.sh), the [bootstrap Bicep template](../infra/bootstrap/main.bicep), the [web app Bicep module](../infra/modules/web-app.bicep), the [runtime role script](../scripts/reconcile-runtime-roles.sh), and the [FastAPI access policy](../apps/api/app/auth.py).

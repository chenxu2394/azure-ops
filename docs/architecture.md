# AzureOps architecture

```mermaid
flowchart TB
    OWNER["Owner"] --> ENTRA["Entra sign-in application"]
    PARTNERS["Partners"] --> ENTRA
    ENTRA --> EASY["App Service Easy Auth"]
    EASY --> APP["AzureOps App Service: web and FastAPI"]

    subgraph DEPLOY["Deployment"]
        BOOTSTRAP["Bootstrap"] --> OIDC["GitHub OIDC identity"]
        GH["GitHub Actions"] --> OIDC
        OIDC --> BICEP["AzureOps Bicep"]
        GH --> BUILD["Build combined Docker image"]
        BUILD --> GHCR["GHCR package with configured name"]
    end

    BOOTSTRAP --> ENTRA
    BICEP --> APP
    GHCR --> APP

    APP --> POLICY["FastAPI user and resource-group policy"]
    POLICY --> ARM["Azure Resource Manager"]
    APP --> MI["System-assigned managed identity"]
    MI -. "Subscription RBAC" .-> ARM
    ARM --> RG["Resource groups in the selected subscription"]
    RG --> PLANS["App Service Plans and web apps"]
```

Bootstrap creates the GitHub OIDC trust and the Entra sign-in application. It assigns the owner and configured partners directly to that application. Easy Auth requires sign-in; FastAPI checks the signed-in user before serving production pages or API requests. The owner can work with all resource groups in the subscription. Each partner can work only with their configured list, which may be empty. The App Service managed identity, rather than a user's Azure token, performs Azure Resource Manager operations.

## Ownership

| Concern | Responsible component |
| --- | --- |
| Bootstrap resources and deployment trust | `infra/bootstrap/main.bicep` and `scripts/bootstrap-azure.sh` |
| AzureOps plan and web app | `infra/platform.bicep` and `infra/main.bicep` |
| Container image | GitHub Actions and the configured GHCR package |
| User sign-in | Entra application and App Service Easy Auth |
| Per-user resource-group access | FastAPI policy from deployment configuration |
| Azure resource permissions | App Service managed identity and subscription RBAC |


# Deploying AzureOps

Deploy one AzureOps instance to manage one Azure subscription. You run bootstrap locally to connect your GitHub repository, Azure subscription and Microsoft Entra tenant. GitHub Actions builds the image and deploys the [infrastructure](infrastructure.md).

## Prerequisites

| You need                       | What to check before you start                                                                                                                                                                                                                                                                                                  |
| ------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| GitHub account or organization | You can push workflows, run Actions, configure repository OIDC, write Actions secrets and variables, publish packages and change package visibility.                                                                                                                                                                            |
| Azure subscription             | You can register providers, run subscription deployments, create resource groups and managed identities, and assign Azure roles at subscription scope. Choose a region with Linux App Service F1 capacity or an existing compatible plan.                                                                                       |
| Microsoft Entra tenant         | You can manage app registrations, enterprise applications and user assignments. If tenant-wide consent for delegated Microsoft Graph `User.Read` is missing, [the Azure CLI consent command](https://learn.microsoft.com/en-us/cli/azure/ad/app/permission#az-ad-app-permission-admin-consent) requires a Global Administrator. |
| Local tools                    | Bash 4 or newer, Git, GitHub CLI (`gh`), Azure CLI (`az`) with Bicep, `jq` and Python 3 (`python3`). Run `bash --version` to check the Bash on your PATH. GitHub Actions runs Docker for you.                                                                                                                                   |

> [!IMPORTANT]
> App Service pulls the image anonymously from GitHub Container Registry (GHCR). Anyone can download the image, including the packaged API code, even if your repository is private. [GitHub does not let you make a public package private again](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility). Confirm your organization allows public packages before continuing.

## 1. Create your own GitHub repository

Create an **empty** repository under your account or organization. Leave the README, license and `.gitignore` options unchecked. Replace the angle-bracketed values below. When `gh auth login` prompts for a Git protocol, choose HTTPS and authenticate Git. Use the same terminal for the remaining steps.

```bash
gh auth login
REPO='<your-account-or-organization>/<your-repository>'
git clone '<source-repository-url>' AzureOps
cd AzureOps
git remote rename origin upstream
git remote add origin "https://github.com/$REPO.git"
git push -u origin HEAD
git remote -v
gh repo view "$REPO" --json nameWithOwner,defaultBranchRef
```

Check that `origin` and the displayed repository belong to you and that the default branch contains `.github/workflows/deploy-azure.yml`. The initial push can run CI. The deploy job stays disabled until bootstrap succeeds.

If you already published a copy, start in its repository root and set `REPO` to your own `owner/repository`. The commands below target it explicitly so a second remote cannot redirect bootstrap.

## 2. Select your Azure subscription

```bash
az login
az account list --output table
az account set --subscription '<subscription-id>'
az account show --query '{subscription:name,id:id,tenant:tenantId}' --output table
az ad signed-in-user show --query id --output tsv
```

Check the subscription and tenant before continuing. The last command prints your Entra **user object ID**. Use it for `ownerObjectId` if you will own the dashboard. For a different owner or partner, look up their user principal name in the selected tenant.

```bash
az ad user show --id '<user-principal-name>' --query id --output tsv
```

Invite guests first and use their object ID in this tenant. Subscription IDs, tenant IDs and application client IDs cannot identify a user.

## 3. Configure your deployment

```bash
cp infra/deployment.config.example.json infra/deployment.config.json
```

Edit the copy and replace the `replace-with-...` values. For owner-only access, replace the entire sample partner list with `"partners": []`.

Git ignores `infra/deployment.config.json` and named copies such as `infra/deployment.config.test.json`. Only `infra/deployment.config.example.json` belongs in version control. Docker excludes these deployment files and local `.env` files from the build context. Keep a private backup of your configuration and any [overrides](#bootstrap-overrides) for later runs.

| Field                          | Example                    | How to choose it                                                                           |
| ------------------------------ | -------------------------- | ------------------------------------------------------------------------------------------ |
| `location`                     | `eastus2`                  | Region for the application resource group, plan and web app                                |
| `bootstrapLocation`            | `eastus2`                  | Region for the bootstrap resource group and subscription deployment record                 |
| `bootstrapResourceGroupName`   | `rg-azureops-bootstrap`    | Dedicated group for the GitHub deployment identity                                         |
| `applicationResourceGroupName` | `rg-azureops`              | Separate group for the hosting plan and web app                                            |
| `identityName`                 | `id-azureops-github`       | Dedicated user-assigned managed identity for GitHub Actions                                |
| `azureOpsPlan`                 | `asp-azureops`             | Hosting plan name in the application group                                                 |
| `azureOpsWebApp`               | `contoso-azureops-8372`    | Choose a globally unique web app name                                                      |
| `ghcrPackageName`              | `azureops`                 | Lowercase package name under the GitHub owner. Pick an unused name for a new installation. |
| `ownerObjectId`                | User object ID from step 2 | One owner with access to all resource groups in the subscription                           |
| `partners`                     | `[]`                       | Required array. Set it to `[]` for owner-only access.                                      |

To grant partner access, use entries like these in the `partners` array. Substitute real user object IDs and resource group names. Each user may appear only once, including the owner.

```json
[
  {
    "objectId": "22222222-2222-4222-8222-222222222222",
    "resourceGroups": ["rg-development", "rg-staging"]
  },
  {
    "objectId": "33333333-3333-4333-8333-333333333333",
    "resourceGroups": []
  }
]
```

The first partner can manage two groups. The second can sign in but sees no groups. Omit that entry unless you want to grant sign-in access.

## 4. Run bootstrap

Read [what bootstrap changes](identity-and-access.md#before-running-bootstrap) first. It changes repository-wide OIDC settings, grants the deployment identity subscription-wide role assignment authority and synchronizes direct Entra assignments. Use dedicated resources.

```bash
GITHUB_REPOSITORY="$REPO" ./scripts/bootstrap-azure.sh
```

Bootstrap validates the access policy with Python's standard library. You can run it without installing the backend dependencies. Before asking for confirmation, it checks `azureOpsWebApp` with Azure App Service. If you set `AZUREOPS_APP_NAME`, it checks that name instead.

- **First deployment.** Choose a globally unique name. The check does not reserve it. GitHub Actions creates the web app in step 5.
- **Existing deployment.** Keep the same name when adding partners or rotating credentials. Bootstrap recognizes the existing site by its subscription, application resource group, web app name and the `application=AzureOps` tag set by Bicep.

If the name is invalid, belongs to another site or cannot be verified, bootstrap stops without changing Azure or GitHub settings. The [troubleshooting table](#troubleshooting) covers each case.

Review the subscription, repository, branch, names and partner count in the summary before confirming. The deployment branch defaults to the destination repository's default branch.

Bootstrap creates or reuses the resource groups, deployment identity, role grants and sign-in application. It saves the [GitHub settings](#reference) and prints a deployment command.

## 5. Run the first deployment

Open **Actions → Deploy AzureOps → Run workflow** on the configured deployment branch, or use the command printed by bootstrap. The following commands look up the branch and start the same workflow from your terminal.

```bash
BRANCH=$(gh variable get AZURE_DEPLOYMENT_BRANCH --repo "$REPO")
gh workflow run deploy-azure.yml --repo "$REPO" --ref "$BRANCH"
```

Watch the run through **Build and push combined container**. After CI and Azure login, the workflow creates the hosting plan at F1 (Free) if missing, then pushes the image. If the push fails, resolve the error and rerun before proceeding.

## 6. Make the GHCR package public

The first push creates the package, normally private. App Service may fail to start even if the workflow succeeds.

1. Open the GitHub account or organization that owns the repository. Go to **Packages** and select the configured `ghcrPackageName`.
2. Verify the package owner and name. Under **Package settings → Change visibility**, choose **Public** and confirm. Skip this step if it is already public.
3. Once the first run finishes, rerun **Deploy AzureOps** on the same branch and wait for **Open protected AzureOps web app** to succeed.

## 7. Verify the deployment

Get the hostname from Azure and check that the container responds.

```bash
CONFIG=infra/deployment.config.json
APP_HOST=$(az webapp show --resource-group "$(jq -r .applicationResourceGroupName "$CONFIG")" \
  --name "$(jq -r .azureOpsWebApp "$CONFIG")" --query defaultHostName --output tsv)
echo "https://$APP_HOST/"
curl -fsS "https://$APP_HOST/api/v1/health"
```

Expect `{"status":"ok"}`. The public health check only confirms that the API is running. Verify access separately without changing any Azure resources.

- [ ] Open `https://<hostname>/` in a private window and confirm it requires Microsoft sign-in.
- [ ] Sign in as the owner and check the resource groups against the selected subscription.
- [ ] If configured, verify that a partner sees only their allowed groups.
- [ ] If you have an unlisted test user, confirm they cannot open the dashboard.

## Subsequent deployments

Push to the configured branch or repeat [step 5](#5-run-the-first-deployment). Pushes changing only Markdown files or `scripts/bootstrap-azure.sh` skip deployment. Rerun bootstrap to apply changes to that script.

Each run checks the frontend and backend first. Deployment requires both checks to pass, `AZURE_BOOTSTRAPPED=true` and a matching branch. CI also runs independently for pull requests and merge groups.

The workflow preserves an existing plan's tier and sets Always On to off for the AzureOps web app. F1 has quotas and may need time to start after inactivity. The site can be briefly unavailable while the workflow disables public networking, configures Easy Auth and grants the runtime identity its roles. The final step reopens the protected site.

## Update authorized users

Edit the ignored configuration and repeat steps 4, 5 and 7. Bootstrap synchronizes Entra assignments and GitHub variables. Deployment applies the updated FastAPI policy. To remove the last partner, keep the key and set `"partners": []`. Confirm that the summary shows zero partners before approving the removal.

## Rotate the sign-in credential

Bootstrap normally reuses the saved credential. Before the two-year credential expires, select the original subscription, restore your configuration and set `REPO` to your GitHub `owner/repository`. Run bootstrap with rotation enabled.

```bash
GITHUB_REPOSITORY="$REPO" AZUREOPS_ROTATE_AUTH_SECRET=true ./scripts/bootstrap-azure.sh
```

This appends a credential and updates the GitHub secret. Deploy again and verify a fresh sign-in. In Entra **App registrations → your sign-in application → Certificates & secrets**, identify the previous credential by its dates and ID before removing it. Record the new expiration date.

## Change the deployment target

- **Branch.** Push the new branch first. Run `GITHUB_REPOSITORY="$REPO" GITHUB_BRANCH='<new-branch>' ./scripts/bootstrap-azure.sh`, then deploy from that branch. Keep supplying the override on future runs if it differs from the default branch.
- **Repository.** Pause deployments from the old repository. Publish the code to the new repository and repeat steps 4–7 with the new `REPO`. Reusing the same deployment identity replaces the old federated trust. Check package publishing access for the new repository or choose a new package name and repeat the visibility step. Remove obsolete secrets and variables from the old repository.
- **Subscription.** Treat this as a new installation. Back up the current configuration, select the new subscription and repeat steps 2–7 with fresh names and user IDs valid in its tenant. Bootstrap overwrites the destination repository's settings. Use a separate repository and identities to keep both deployments running independently. Retire the old resources separately.

## Troubleshooting

| Symptom                                            | What to check                                                                                                                                              |
| -------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `bad substitution` in bootstrap                    | Make sure `bash --version` reports Bash 4 or newer in the same terminal.                                                                                   |
| Web app name unavailable on first setup             | Choose another `azureOpsWebApp`, check for an `AZUREOPS_APP_NAME` override and rerun bootstrap. |
| Existing web app rejected on a rerun               | Verify the active subscription, resource group, name and `application=AzureOps` tag. Only restore a missing tag after confirming the site is yours. |
| Azure cannot check the name or read the site       | Check the CLI error, your Azure sign-in, subscription permissions and Microsoft.Web provider registration. Retry after resolving the error. |
| Deployment job skipped                             | Check the branch and CI results. If bootstrap failed after setting `AZURE_BOOTSTRAPPED=false`, fix the error and rerun bootstrap to enable deployments.    |
| Azure OIDC login fails                             | Compare the repository, branch and immutable OIDC subject with the deployment identity's federated credential. Rerun bootstrap for the intended target.    |
| F1 provisioning fails                              | Check Linux App Service availability, subscription quota and any existing plan in the selected region.                                                     |
| GHCR push fails                                    | Check organization package policy and whether the package permits this repository's `GITHUB_TOKEN` to publish.                                             |
| Container fails to start                           | Check the package visibility, image tag and App Service container logs.                                                                                    |
| Sign-in returns `AADSTS700054`                     | Rerun bootstrap to enable ID token issuance. This setting alone needs no redeployment.                                                                     |
| Dashboard returns 403                              | Verify the tenant, user object IDs, Entra assignments and deployed policy.                                                                                 |
| Azure operations fail after sign-in                | Check the runtime identity's [subscription role assignments](infrastructure.md) and allow time for new grants to take effect.                              |
| Site remains unavailable after a failed deployment | Check the failed step and public network access. Fix the issue and rerun deployment so authentication and permissions are applied before the site reopens. |

## Remove a deployment

1. Disable **Deploy AzureOps** and let active runs finish. Record the subscription, resource names, both managed identity principal IDs and sign-in application client ID.
2. Review [the role assignments](identity-and-access.md). Remove AzureOps-specific grants for the runtime and deployment identities, including their subscription assignments, before deleting the identities.
3. Check both resource groups for shared resources. Delete only the dedicated AzureOps web app, plan and deployment identity, or their groups if everything inside belongs to this installation. Keep the resource groups that AzureOps merely managed.
4. Remove the dedicated sign-in app registration and verify its enterprise application and assignments are gone.
5. Remove the AzureOps secrets and variables listed below. Review the repository's OIDC settings and retire the GHCR package only if no other deployments use it.

## Reference

### GitHub Actions secrets

| Secret                        | Use                                                                  |
| ----------------------------- | -------------------------------------------------------------------- |
| `AZURE_CLIENT_ID`             | GitHub OIDC deployment identity                                      |
| `AZURE_TENANT_ID`             | Tenant for Azure login and user sign-in                              |
| `AZURE_SUBSCRIPTION_ID`       | Subscription used by the deployment                                  |
| `AZUREOPS_AUTH_CLIENT_SECRET` | Credential used by App Service Easy Auth for the sign-in application |

### GitHub Actions variables

| Variable                                                   | Use                                                                |
| ---------------------------------------------------------- | ------------------------------------------------------------------ |
| `AZUREOPS_APPLICATION_RESOURCE_GROUP`, `AZUREOPS_LOCATION` | Resource group and region for the AzureOps web app                 |
| `AZUREOPS_PLAN_NAME`, `AZUREOPS_APP_NAME`                  | Names of the hosting plan and web app                              |
| `AZUREOPS_GHCR_PACKAGE_NAME`                               | Container package name                                             |
| `AZUREOPS_AUTH_CLIENT_ID`                                  | Entra sign-in application client ID                                |
| `AZUREOPS_OWNER_OBJECT_ID`, `AZUREOPS_PARTNERS`            | Owner and per-partner access policy                                |
| `AZURE_DEPLOYMENT_BRANCH`                                  | Branch allowed to deploy                                           |
| `AZURE_BOOTSTRAPPED`                                       | Gate set to `false` during bootstrap and `true` after it completes |

The workflow tags each image as `ghcr.io/<lowercase-github-owner>/<ghcrPackageName>:<commit-sha>`. The package name is independent of the web app, plan and repository names.

### Bootstrap overrides

[Bootstrap](../scripts/bootstrap-azure.sh) reads these shell variables before using defaults or values in the JSON file. Overrides apply to that invocation. Changes written to GitHub and Azure persist. Record any overrides you need for later runs.

| Variable                                                                   | Default or configuration field                               |
| -------------------------------------------------------------------------- | ------------------------------------------------------------ |
| `DEPLOYMENT_CONFIG`                                                        | `infra/deployment.config.json`                               |
| `GITHUB_REPOSITORY`, `GITHUB_BRANCH`                                       | Repository detected by `gh repo view` and its default branch |
| `AZUREOPS_BOOTSTRAP_LOCATION`, `AZUREOPS_LOCATION`                         | `bootstrapLocation`, `location`                              |
| `AZUREOPS_BOOTSTRAP_RESOURCE_GROUP`, `AZUREOPS_APPLICATION_RESOURCE_GROUP` | `bootstrapResourceGroupName`, `applicationResourceGroupName` |
| `AZUREOPS_IDENTITY_NAME`                                                   | `identityName`                                               |
| `AZUREOPS_PLAN_NAME`, `AZUREOPS_APP_NAME`                                  | `azureOpsPlan`, `azureOpsWebApp`                             |
| `AZUREOPS_GHCR_PACKAGE_NAME`                                               | `ghcrPackageName`, defaults to `azureops`                    |
| `AZUREOPS_OWNER_OBJECT_ID`, `AZUREOPS_PARTNERS`                            | `ownerObjectId`, `partners` as a JSON array                  |
| `AZUREOPS_AUTH_APP_NAME`                                                   | `<azureOpsWebApp>-signin`                                    |
| `AZUREOPS_ROTATE_AUTH_SECRET`                                              | `false`                                                      |
| `AZUREOPS_BOOTSTRAP_DEPLOYMENT_NAME`                                       | `azureops-bootstrap`                                         |

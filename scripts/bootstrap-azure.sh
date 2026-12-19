#!/usr/bin/env bash
set -euo pipefail

# Repeatable bootstrap for the standalone AzureOps GitHub Actions -> Azure trust.
# This creates only AzureOps deployment resources and configures this repository.

SCRIPT_DIRECTORY="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPOSITORY_ROOT="$(cd "${SCRIPT_DIRECTORY}/.." && pwd)"
DEPLOYMENT_CONFIG="${DEPLOYMENT_CONFIG:-${REPOSITORY_ROOT}/infra/deployment.config.json}"

info() { printf '[INFO] %s\n' "$*"; }
die() { printf '[ERROR] %s\n' "$*" >&2; exit 1; }

for command_name in az gh git jq python3; do
  command -v "${command_name}" >/dev/null 2>&1 || die "Missing required command: ${command_name}"
done

ACCOUNT_JSON="$(az account show --output json)" || die "Sign in to Azure first with: az login"
ACTIVE_SUBSCRIPTION_ID="$(jq -er '.id' <<<"$ACCOUNT_JSON")"
ACTIVE_SUBSCRIPTION_NAME="$(jq -er '.name' <<<"$ACCOUNT_JSON")"
gh auth status >/dev/null 2>&1 || die "Sign in to GitHub first with: gh auth login"
[[ -f "${DEPLOYMENT_CONFIG}" ]] || die "Deployment configuration not found: ${DEPLOYMENT_CONFIG}. Copy infra/deployment.config.example.json to infra/deployment.config.json or set DEPLOYMENT_CONFIG."

read_config_string() {
  local value
  value="$(jq -er --arg key "$1" '.[$key] | select(type == "string" and length > 0)' "${DEPLOYMENT_CONFIG}")" \
    || die "Missing string '$1' in ${DEPLOYMENT_CONFIG}"
  printf '%s' "${value}"
}

read_config_string_or_default() {
  local value
  value="$(jq -er --arg key "$1" --arg default "$2" 'if has($key) and (.[$key] | type == "string" and length > 0) then .[$key] else $default end' "${DEPLOYMENT_CONFIG}")" \
    || die "Invalid string '$1' in ${DEPLOYMENT_CONFIG}"
  printf '%s' "${value}"
}

require_configured_value() {
  case "$2" in
    replace-with-*) die "Set '$1' in ${DEPLOYMENT_CONFIG} before bootstrapping." ;;
  esac
}

require_boolean_value() {
  case "$2" in
    true|false) ;;
    *) die "'$1' must be true or false." ;;
  esac
}

check_web_app_name() {
  local base_url request result expected_id sites
  base_url="https://management.azure.com/subscriptions/${ACTIVE_SUBSCRIPTION_ID}/providers/Microsoft.Web"
  request="$(jq -nc --arg name "$APP_NAME" '{name: $name, type: "Microsoft.Web/sites"}')"
  info "Checking Azure web app name '${APP_NAME}'..."
  result="$(az rest --method POST --url "${base_url}/checknameavailability?api-version=2024-04-01" \
    --headers Content-Type=application/json --body "$request" --output json)" \
    || die "Could not check web app name '${APP_NAME}'. Resolve the Azure error above and rerun bootstrap."

  if jq -e '.nameAvailable == true' <<<"$result" >/dev/null; then
    info "Web app name '${APP_NAME}' is available."
    return
  fi
  jq -e '.nameAvailable == false' <<<"$result" >/dev/null \
    || die "Azure returned an unexpected name availability response for '${APP_NAME}'."

  # A deployed site's own name is taken. Only reuse the exact site tagged by infra/main.bicep.
  if jq -e '.reason == "AlreadyExists"' <<<"$result" >/dev/null; then
    expected_id="/subscriptions/${ACTIVE_SUBSCRIPTION_ID}/resourceGroups/${APPLICATION_RESOURCE_GROUP}/providers/Microsoft.Web/sites/${APP_NAME}"
    sites="$(az resource list --subscription "$ACTIVE_SUBSCRIPTION_ID" --resource-type Microsoft.Web/sites \
      --name "$APP_NAME" --output json)" \
      || die "Could not verify the existing AzureOps web app '${APP_NAME}'. Check Azure read access."
    if jq -e --arg id "$expected_id" \
      'any(.[]; (.id | ascii_downcase) == ($id | ascii_downcase) and .tags.application == "AzureOps")' \
      <<<"$sites" >/dev/null; then
      info "Reusing existing AzureOps web app '${APP_NAME}' in '${APPLICATION_RESOURCE_GROUP}'."
      return
    fi
  fi

  die "Web app name '${APP_NAME}' is unavailable. $(jq -r '.message // ""' <<<"$result")
For a new installation, choose a unique azureOpsWebApp in ${DEPLOYMENT_CONFIG} (or update AZUREOPS_APP_NAME).
For a rerun, check the subscription, application resource group and application=AzureOps tag.
No Azure or GitHub settings were changed."
}

if [[ -n "${GITHUB_REPOSITORY:-}" ]]; then
  REPOSITORY="${GITHUB_REPOSITORY}"
else
  REPOSITORY="$(gh repo view --json nameWithOwner --jq '.nameWithOwner' 2>/dev/null)" \
    || die "Could not detect the GitHub repository from the current git remote."
fi

[[ "${REPOSITORY}" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] \
  || die "GITHUB_REPOSITORY must have the form owner/repository: ${REPOSITORY}"

GITHUB_OWNER="${REPOSITORY%%/*}"
GITHUB_REPOSITORY_NAME="${REPOSITORY#*/}"

BOOTSTRAP_LOCATION="${AZUREOPS_BOOTSTRAP_LOCATION:-$(read_config_string bootstrapLocation)}"
APPLICATION_LOCATION="${AZUREOPS_LOCATION:-$(read_config_string location)}"
BOOTSTRAP_RESOURCE_GROUP="${AZUREOPS_BOOTSTRAP_RESOURCE_GROUP:-$(read_config_string bootstrapResourceGroupName)}"
APPLICATION_RESOURCE_GROUP="${AZUREOPS_APPLICATION_RESOURCE_GROUP:-$(read_config_string applicationResourceGroupName)}"
IDENTITY_NAME="${AZUREOPS_IDENTITY_NAME:-$(read_config_string identityName)}"
PLAN_NAME="${AZUREOPS_PLAN_NAME:-$(read_config_string azureOpsPlan)}"
APP_NAME="${AZUREOPS_APP_NAME:-$(read_config_string azureOpsWebApp)}"
GHCR_PACKAGE_NAME="${AZUREOPS_GHCR_PACKAGE_NAME:-$(read_config_string_or_default ghcrPackageName 'azureops')}"
OWNER_OBJECT_ID="${AZUREOPS_OWNER_OBJECT_ID:-$(read_config_string ownerObjectId)}"
PARTNERS_JSON="${AZUREOPS_PARTNERS:-$(jq -c '.partners' "${DEPLOYMENT_CONFIG}")}"
AUTH_APP_NAME="${AZUREOPS_AUTH_APP_NAME:-${APP_NAME}-signin}"
ROTATE_AUTH_SECRET="${AZUREOPS_ROTATE_AUTH_SECRET:-false}"
DEPLOYMENT_NAME="${AZUREOPS_BOOTSTRAP_DEPLOYMENT_NAME:-azureops-bootstrap}"

require_configured_value bootstrapResourceGroupName "${BOOTSTRAP_RESOURCE_GROUP}"
require_configured_value applicationResourceGroupName "${APPLICATION_RESOURCE_GROUP}"
require_configured_value identityName "${IDENTITY_NAME}"
require_configured_value azureOpsPlan "${PLAN_NAME}"
require_configured_value azureOpsWebApp "${APP_NAME}"
[[ "${GHCR_PACKAGE_NAME}" =~ ^[a-z0-9]+(([.]|__|_|-+)[a-z0-9]+)*$ ]] \
  || die "ghcrPackageName must be a lowercase container package name (letters, digits, dot, underscore, or hyphen)."
require_configured_value ownerObjectId "${OWNER_OBJECT_ID}"
require_boolean_value AZUREOPS_ROTATE_AUTH_SECRET "${ROTATE_AUTH_SECRET}"
PARTNERS_JSON="$(python3 "${SCRIPT_DIRECTORY}/validate_access_policy.py" \
  --owner "${OWNER_OBJECT_ID}" --partners "${PARTNERS_JSON}")" \
  || die "Invalid AzureOps owner or partners configuration."

REPOSITORY_JSON="$(gh api "repos/${REPOSITORY}")" \
  || die "GitHub repository ${REPOSITORY} does not exist or is not accessible."

OWNER_ID="$(jq -er '.owner.id' <<<"$REPOSITORY_JSON")"
REPOSITORY_ID="$(jq -er '.id' <<<"$REPOSITORY_JSON")"
DEPLOYMENT_BRANCH="${GITHUB_BRANCH:-$(jq -er '.default_branch' <<<"$REPOSITORY_JSON")}"
GITHUB_SUBJECT="repo:${GITHUB_OWNER}@${OWNER_ID}/${GITHUB_REPOSITORY_NAME}@${REPOSITORY_ID}:ref:refs/heads/${DEPLOYMENT_BRANCH}"

check_web_app_name

cat <<EOF

AzureOps bootstrap:
  Azure subscription:         ${ACTIVE_SUBSCRIPTION_NAME} (${ACTIVE_SUBSCRIPTION_ID})
  Bootstrap resource group:   ${BOOTSTRAP_RESOURCE_GROUP}
  Application resource group: ${APPLICATION_RESOURCE_GROUP}
  Application location:       ${APPLICATION_LOCATION}
  GitHub repository:           ${REPOSITORY}
  Deployment branch:          ${DEPLOYMENT_BRANCH}
  Deployment identity:        ${IDENTITY_NAME}
  Immutable OIDC subject:      ${GITHUB_SUBJECT}
  Management scope:            subscription
  AzureOps App Service plan:  ${PLAN_NAME}
  AzureOps web app:            ${APP_NAME}
  GHCR package:                ghcr.io/${GITHUB_OWNER,,}/${GHCR_PACKAGE_NAME}
  Sign-in application:         ${AUTH_APP_NAME}
  Partners:                    $(printf '%s' "${PARTNERS_JSON}" | jq 'length')

This creates the standalone AzureOps bootstrap and application resource groups,
the AzureOps GitHub OIDC identity, and the required deployment RBAC. It
configures this repository's Azure login secrets and deployment variables.
It grants tenant admin consent to the sign-in application's delegated
Microsoft Graph User.Read permission and assigns the configured users.

It does not deploy the AzureOps App Service.
EOF

read -r -p "Type BOOTSTRAP ${REPOSITORY} to continue: " CONFIRMATION
[[ "${CONFIRMATION}" == "BOOTSTRAP ${REPOSITORY}" ]] || die "Bootstrap cancelled."

# Keep deployments paused if this run cannot finish the sign-in assignments.
gh variable set AZURE_BOOTSTRAPPED --body 'false' --repo "${REPOSITORY}"

info "Opting the repository into immutable GitHub OIDC subjects..."
printf '%s' '{"use_default":true,"use_immutable_subject":true}' |
  gh api \
    --method PUT \
    -H 'X-GitHub-Api-Version: 2026-03-10' \
    "repos/${REPOSITORY}/actions/oidc/customization/sub" \
    --input - \
    >/dev/null

for provider in Microsoft.ManagedIdentity Microsoft.Web; do
  info "Registering ${provider}..."
  az provider register --namespace "${provider}" --wait
done

info "Creating the standalone AzureOps/GitHub OIDC trust..."
DEPLOYMENT_OUTPUTS="$(az deployment sub create \
  --subscription "${ACTIVE_SUBSCRIPTION_ID}" \
  --name "${DEPLOYMENT_NAME}" \
  --location "${BOOTSTRAP_LOCATION}" \
  --template-file "${REPOSITORY_ROOT}/infra/bootstrap/main.bicep" \
  --parameters \
    bootstrapLocation="${BOOTSTRAP_LOCATION}" \
    bootstrapResourceGroupName="${BOOTSTRAP_RESOURCE_GROUP}" \
    applicationResourceGroupName="${APPLICATION_RESOURCE_GROUP}" \
    applicationResourceGroupLocation="${APPLICATION_LOCATION}" \
    identityName="${IDENTITY_NAME}" \
    githubSubject="${GITHUB_SUBJECT}" \
  --only-show-errors \
  --query properties.outputs --output json)"

CLIENT_ID="$(jq -er '.clientId.value' <<<"$DEPLOYMENT_OUTPUTS")"
TENANT_ID="$(jq -er '.tenantId.value' <<<"$DEPLOYMENT_OUTPUTS")"
SUBSCRIPTION_ID="$(jq -er '.subscriptionId.value' <<<"$DEPLOYMENT_OUTPUTS")"

while IFS= read -r object_id; do
  az ad user show --id "${object_id}" --output none \
    || die "User ${object_id} was not found in the selected Entra tenant. Invite external partners before bootstrapping."
done < <(printf '%s' "${PARTNERS_JSON}" | jq -r --arg owner "${OWNER_OBJECT_ID}" '$owner, (.[].objectId)')

AUTH_REDIRECT_URI="https://${APP_NAME}.azurewebsites.net/.auth/login/aad/callback"
AUTH_APP_IDS="$(az ad app list --display-name "${AUTH_APP_NAME}" --output json \
  | jq -r --arg name "${AUTH_APP_NAME}" '[.[] | select(.displayName == $name) | .appId] | join("\n")')"
[[ "$(printf '%s\n' "${AUTH_APP_IDS}" | sed '/^$/d' | wc -l | tr -d ' ')" -le 1 ]] \
  || die "More than one Entra app is named ${AUTH_APP_NAME}; choose a unique AZUREOPS_AUTH_APP_NAME."
AUTH_APP_CREATED=false
# App Service Easy Auth requests an ID token in its Entra sign-in flow.
if [[ -z "${AUTH_APP_IDS}" ]]; then
  info "Creating the AzureOps sign-in application..."
  AUTH_CLIENT_ID="$(az ad app create \
    --display-name "${AUTH_APP_NAME}" \
    --sign-in-audience AzureADMyOrg \
    --enable-id-token-issuance true \
    --web-redirect-uris "${AUTH_REDIRECT_URI}" \
    --query appId --output tsv)"
  AUTH_APP_CREATED=true
else
  AUTH_CLIENT_ID="${AUTH_APP_IDS}"
  az ad app update --id "${AUTH_CLIENT_ID}" \
    --sign-in-audience AzureADMyOrg \
    --enable-id-token-issuance true \
    --web-redirect-uris "${AUTH_REDIRECT_URI}" --output none
fi
az ad app update --id "${AUTH_CLIENT_ID}" \
  --required-resource-accesses @"${REPOSITORY_ROOT}/infra/signin-permissions.json" \
  --output none
az ad sp show --id "${AUTH_CLIENT_ID}" --output none 2>/dev/null \
  || az ad sp create --id "${AUTH_CLIENT_ID}" --output none
AUTH_SERVICE_PRINCIPAL_ID="$(az ad sp show --id "${AUTH_CLIENT_ID}" --query id --output tsv)"
GRAPH_SERVICE_PRINCIPAL_ID="$(az ad sp show \
  --id 00000003-0000-0000-c000-000000000000 --query id --output tsv)"

has_user_read_admin_consent() {
  local grants
  grants="$(az ad app permission list-grants --id "${AUTH_CLIENT_ID}" --output json)" \
    || die "Could not check the sign-in application's existing permission grants."
  printf '%s' "${grants}" | jq -e --arg resource "${GRAPH_SERVICE_PRINCIPAL_ID}" \
    'any(.[]; .resourceId == $resource and .consentType == "AllPrincipals" and ((.scope // "" | split(" ")) | index("User.Read") != null))' \
    >/dev/null
}

if has_user_read_admin_consent; then
  info "Microsoft Graph User.Read admin consent already granted."
else
  info "Granting Microsoft Graph User.Read admin consent..."
  if ! az ad app permission admin-consent --id "${AUTH_CLIENT_ID}" --output none; then
    has_user_read_admin_consent \
      || die "Admin consent failed and no Microsoft Graph User.Read grant was found."
  fi
fi
bash "${SCRIPT_DIRECTORY}/reconcile-signin-users.sh" \
  "${AUTH_SERVICE_PRINCIPAL_ID}" "${OWNER_OBJECT_ID}" "${PARTNERS_JSON}"

STORED_AUTH_CLIENT_ID="$(gh variable list --repo "${REPOSITORY}" --json name,value \
  | jq -r '.[] | select(.name == "AZUREOPS_AUTH_CLIENT_ID") | .value')"
AUTH_SECRET_PRESENT="$(gh secret list --repo "${REPOSITORY}" --json name \
  | jq -r '.[] | select(.name == "AZUREOPS_AUTH_CLIENT_SECRET") | .name')"
if [[ "${AUTH_APP_CREATED}" == true || "${ROTATE_AUTH_SECRET}" == true || -z "${AUTH_SECRET_PRESENT}" || "${STORED_AUTH_CLIENT_ID}" != "${AUTH_CLIENT_ID}" ]]; then
  info "Creating a sign-in credential and saving it as a GitHub secret..."
  AUTH_CLIENT_SECRET="$(az ad app credential reset --id "${AUTH_CLIENT_ID}" \
    --append --years 2 --query password --output tsv)"
  printf '%s' "${AUTH_CLIENT_SECRET}" | gh secret set AZUREOPS_AUTH_CLIENT_SECRET --repo "${REPOSITORY}"
  unset AUTH_CLIENT_SECRET
fi

info "Setting Azure login secrets for ${REPOSITORY}..."
printf '%s' "${CLIENT_ID}" | gh secret set AZURE_CLIENT_ID --repo "${REPOSITORY}"
printf '%s' "${TENANT_ID}" | gh secret set AZURE_TENANT_ID --repo "${REPOSITORY}"
printf '%s' "${SUBSCRIPTION_ID}" | gh secret set AZURE_SUBSCRIPTION_ID --repo "${REPOSITORY}"

info "Setting standalone AzureOps deployment variables..."
gh variable set AZUREOPS_APPLICATION_RESOURCE_GROUP --body "${APPLICATION_RESOURCE_GROUP}" --repo "${REPOSITORY}"
gh variable set AZUREOPS_LOCATION --body "${APPLICATION_LOCATION}" --repo "${REPOSITORY}"
gh variable set AZUREOPS_PLAN_NAME --body "${PLAN_NAME}" --repo "${REPOSITORY}"
gh variable set AZUREOPS_APP_NAME --body "${APP_NAME}" --repo "${REPOSITORY}"
gh variable set AZUREOPS_GHCR_PACKAGE_NAME --body "${GHCR_PACKAGE_NAME}" --repo "${REPOSITORY}"
gh variable set AZUREOPS_AUTH_CLIENT_ID --body "${AUTH_CLIENT_ID}" --repo "${REPOSITORY}"
gh variable set AZUREOPS_OWNER_OBJECT_ID --body "${OWNER_OBJECT_ID}" --repo "${REPOSITORY}"
gh variable set AZUREOPS_PARTNERS --body "${PARTNERS_JSON}" --repo "${REPOSITORY}"
gh variable set AZURE_DEPLOYMENT_BRANCH --body "${DEPLOYMENT_BRANCH}" --repo "${REPOSITORY}"
gh variable set AZURE_BOOTSTRAPPED --body 'true' --repo "${REPOSITORY}"

cat <<EOF

Bootstrap complete for ${REPOSITORY}:${DEPLOYMENT_BRANCH}.

The next push to ${DEPLOYMENT_BRANCH} will deploy AzureOps. You can also run:
  gh workflow run deploy-azure.yml --ref ${DEPLOYMENT_BRANCH} --repo ${REPOSITORY}
EOF

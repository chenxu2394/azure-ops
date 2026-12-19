#!/usr/bin/env bash
set -euo pipefail

[[ "$#" -eq 2 ]] || { printf 'Usage: %s <resource-group> <web-app>\n' "$0" >&2; exit 1; }
RESOURCE_GROUP="$1"
APP_NAME="$2"

SUBSCRIPTION_ID="$(az account show --query id --output tsv)"
PRINCIPAL_ID="$(az webapp identity show \
  --resource-group "$RESOURCE_GROUP" --name "$APP_NAME" \
  --query principalId --output tsv)"
[[ "$PRINCIPAL_ID" =~ ^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$ ]] \
  || { printf 'Web app %s has no system-assigned managed identity.\n' "$APP_NAME" >&2; exit 1; }

SCOPE="/subscriptions/$SUBSCRIPTION_ID"

# Built-in Azure role IDs: Reader, Web Plan Contributor, Website Contributor.
ROLE_IDS=(
  acdd72a7-3385-48ef-bd42-f606fba81ae7
  2cc479cb-7b4d-49a8-b449-8c00fd0f0a4b
  de139f84-1756-47ae-9be6-808fbbe84772
)

for ROLE_ID in "${ROLE_IDS[@]}"; do
  ASSIGNMENTS="$(az role assignment list \
    --assignee-object-id "$PRINCIPAL_ID" \
    --role "$ROLE_ID" --scope "$SCOPE" \
    --fill-principal-name false --fill-role-definition-name false \
    --output json)"
  if printf '%s' "$ASSIGNMENTS" | jq -e --arg scope "$SCOPE" \
    'any(.[]; .scope == $scope)' >/dev/null; then
    printf 'Role %s is already assigned to %s at %s.\n' "$ROLE_ID" "$APP_NAME" "$SCOPE"
    continue
  fi

  az role assignment create \
    --assignee-object-id "$PRINCIPAL_ID" \
    --assignee-principal-type ServicePrincipal \
    --role "$ROLE_ID" --scope "$SCOPE" --output none
  printf 'Assigned role %s to %s at %s.\n' "$ROLE_ID" "$APP_NAME" "$SCOPE"
done

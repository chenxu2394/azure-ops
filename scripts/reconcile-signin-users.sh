#!/usr/bin/env bash
set -euo pipefail

# Keep the dedicated AzureOps enterprise application's direct assignments
# equal to the owner plus the configured partners.
SERVICE_PRINCIPAL_ID="$1"
OWNER_OBJECT_ID="$2"
PARTNERS_JSON="$3"
GRAPH_BASE="https://graph.microsoft.com/v1.0/servicePrincipals/${SERVICE_PRINCIPAL_ID}"
DEFAULT_ROLE_ID="00000000-0000-0000-0000-000000000000"

DESIRED_IDS="$(printf '%s' "${PARTNERS_JSON}" \
  | jq -c --arg owner "${OWNER_OBJECT_ID}" '[($owner | ascii_downcase)] + [.[].objectId | ascii_downcase]')"

ASSIGNMENTS='[]'
NEXT_URL="${GRAPH_BASE}/appRoleAssignedTo"
while [[ -n "${NEXT_URL}" ]]; do
  PAGE="$(az rest --method GET --url "${NEXT_URL}" --output json)"
  ASSIGNMENTS="$(printf '%s' "${PAGE}" | jq -c --argjson previous "${ASSIGNMENTS}" '$previous + .value')"
  NEXT_URL="$(printf '%s' "${PAGE}" | jq -r '."@odata.nextLink" // empty')"
done

while IFS= read -r USER_ID; do
  if ! printf '%s' "${ASSIGNMENTS}" \
    | jq -e --arg user "${USER_ID}" 'any(.[]; (.principalId | ascii_downcase) == $user)' >/dev/null; then
    BODY="$(jq -nc --arg principal "${USER_ID}" --arg resource "${SERVICE_PRINCIPAL_ID}" \
      --arg role "${DEFAULT_ROLE_ID}" \
      '{principalId:$principal,resourceId:$resource,appRoleId:$role}')"
    az rest --method POST --url "${GRAPH_BASE}/appRoleAssignedTo" \
      --headers Content-Type=application/json --body "${BODY}" --output none
  fi
done < <(printf '%s' "${DESIRED_IDS}" | jq -r '.[]')

while IFS=$'\t' read -r ASSIGNMENT_ID USER_ID; do
  if ! printf '%s' "${DESIRED_IDS}" \
    | jq -e --arg user "${USER_ID,,}" 'index($user) != null' >/dev/null; then
    az rest --method DELETE --url "${GRAPH_BASE}/appRoleAssignedTo/${ASSIGNMENT_ID}" --output none
  fi
done < <(printf '%s' "${ASSIGNMENTS}" | jq -r '.[] | [.id,.principalId] | @tsv')

az rest --method PATCH --url "${GRAPH_BASE}" \
  --headers Content-Type=application/json \
  --body '{"appRoleAssignmentRequired":true}' --output none

az rest --method GET --url "${GRAPH_BASE}" --output json \
  | jq -e '.appRoleAssignmentRequired == true' >/dev/null \
  || { printf 'Entra application assignment requirement was not enabled.\n' >&2; exit 1; }

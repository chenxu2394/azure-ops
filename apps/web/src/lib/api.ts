import type { AppServicePlanSummary, PlanSku, ResourceGroupSummary, ScalePreview } from "@/types"

const apiBaseUrl = import.meta.env.VITE_API_BASE_URL ?? ""

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json")
  }

  const response = await fetch(apiBaseUrl + path, {
    ...init,
    credentials: "include",
    headers,
  })

  if (!response.ok) {
    let detail = "AzureOps API returned " + response.status
    try {
      const body = (await response.json()) as { detail?: string }
      if (body.detail) detail = body.detail
    } catch {
      // Keep the status-based message when the response is not JSON.
    }
    throw new Error(detail)
  }

  const body = await response.text()
  return (body ? JSON.parse(body) : undefined) as T
}

function resourcePath(value: string) {
  return encodeURIComponent(value)
}

function planPath(resourceGroup: string, planName: string) {
  return "/api/v1/plans/" + resourcePath(resourceGroup) + "/" + resourcePath(planName)
}

export function listPlans() {
  return request<AppServicePlanSummary[]>("/api/v1/plans")
}

export function listResourceGroups() {
  return request<ResourceGroupSummary[]>("/api/v1/resource-groups")
}

export function previewScale(resourceGroup: string, planName: string, targetSku: PlanSku) {
  return request<ScalePreview>(planPath(resourceGroup, planName) + "/scale/preview", {
    method: "POST",
    body: JSON.stringify({ target_sku: targetSku }),
  })
}

export function updatePlanSku(
  resourceGroup: string,
  planName: string,
  targetSku: PlanSku,
  expectedCurrentSku: PlanSku,
) {
  return request<AppServicePlanSummary>(planPath(resourceGroup, planName) + "/scale", {
    method: "POST",
    body: JSON.stringify({
      target_sku: targetSku,
      expected_current_sku: expectedCurrentSku,
      confirm: true,
    }),
  })
}

export function updateAlwaysOn(
  resourceGroup: string,
  planName: string,
  appName: string,
  enabled: boolean,
  expectedCurrent: boolean,
) {
  return request<AppServicePlanSummary>(
    planPath(resourceGroup, planName) + "/web-apps/" + resourcePath(appName) + "/always-on",
    {
      method: "PATCH",
      body: JSON.stringify({
        enabled,
        expected_current: expectedCurrent,
        confirm: true,
      }),
    },
  )
}

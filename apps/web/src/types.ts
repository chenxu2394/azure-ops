export type WebAppState = "Running" | "Stopped" | "Unknown"
export type PlanSku = "F1" | "B1" | "B2" | "B3"

export interface ResourceGroupSummary {
  name: string
  location: string | null
}

export interface WebAppSummary {
  name: string
  environment: string
  state: WebAppState
  always_on: boolean | null
  hostname: string | null
}

export interface AppServicePlanSummary {
  id: string
  name: string
  resource_group: string
  location: string
  sku_name: string
  sku_tier: string
  number_of_workers: number
  always_on_eligible: boolean
  web_apps: WebAppSummary[]
}

export interface ScalePreview {
  resource_group: string
  plan_name: string
  current_sku: string
  target_sku: PlanSku
  will_change: boolean
  warning: string | null
  mode: "preview"
}

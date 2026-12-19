import { useCallback, useEffect, useMemo, useState } from "react"
import { Activity, CloudCog, Database, RefreshCw, Server, ShieldCheck } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { listPlans, listResourceGroups, previewScale, updateAlwaysOn, updatePlanSku } from "@/lib/api"
import type { AppServicePlanSummary, PlanSku, ResourceGroupSummary, WebAppSummary } from "@/types"

function isPlanSku(value: string): value is PlanSku {
  return value === "F1" || value === "B1" || value === "B2" || value === "B3"
}

function stateVariant(state: WebAppSummary["state"]) {
  if (state === "Running") return "success" as const
  if (state === "Stopped") return "secondary" as const
  return "warning" as const
}

export function PlanDashboard() {
  const [resourceGroups, setResourceGroups] = useState<ResourceGroupSummary[]>([])
  const [plans, setPlans] = useState<AppServicePlanSummary[]>([])
  const [selectedResourceGroup, setSelectedResourceGroup] = useState("")
  const [selectedPlanId, setSelectedPlanId] = useState("")
  const [loadStatus, setLoadStatus] = useState<"loading" | "ready" | "unavailable">("loading")
  const loading = loadStatus === "loading"
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [targetSku, setTargetSku] = useState<PlanSku | "">("")
  const [pendingAction, setPendingAction] = useState<string | null>(null)

  const loadPlans = useCallback(async () => {
    setLoadStatus("loading")
    setError(null)
    setNotice(null)

    try {
      const [loadedResourceGroups, loadedPlans] = await Promise.all([listResourceGroups(), listPlans()])
      setResourceGroups(loadedResourceGroups)
      setPlans(loadedPlans)
      setLoadStatus("ready")
      return true
    } catch (requestError) {
      setResourceGroups([])
      setPlans([])
      setLoadStatus("unavailable")
      setError(requestError instanceof Error ? requestError.message : "Unable to reach the API")
      return false
    }
  }, [])

  useEffect(() => {
    void loadPlans()
  }, [loadPlans])

  useEffect(() => {
    setSelectedResourceGroup((current) => {
      if (current && resourceGroups.some((resourceGroup) => resourceGroup.name === current)) {
        return current
      }
      return resourceGroups[0]?.name ?? ""
    })
  }, [resourceGroups])

  const resourceGroupPlans = useMemo(
    () => plans.filter((candidate) => candidate.resource_group === selectedResourceGroup),
    [plans, selectedResourceGroup],
  )

  useEffect(() => {
    setSelectedPlanId((current) => {
      if (current && resourceGroupPlans.some((candidate) => candidate.id === current)) {
        return current
      }
      return resourceGroupPlans[0]?.id ?? ""
    })
  }, [resourceGroupPlans])

  const plan =
    resourceGroupPlans.find((candidate) => candidate.id === selectedPlanId) ?? resourceGroupPlans[0]
  const runningApps = plan?.web_apps.filter((app) => app.state === "Running").length ?? 0
  const canWrite = loadStatus === "ready" && error === null && pendingAction === null

  useEffect(() => {
    setTargetSku(plan && isPlanSku(plan.sku_name) ? plan.sku_name : "")
  }, [plan])

  const applyPlanScale = async () => {
    if (
      !canWrite ||
      !plan ||
      !isPlanSku(plan.sku_name) ||
      !isPlanSku(targetSku) ||
      targetSku === plan.sku_name
    ) {
      return
    }

    setPendingAction("scale-preview")
    setNotice(null)
    setError(null)

    try {
      const preview = await previewScale(plan.resource_group, plan.name, targetSku)
      const warning = preview.warning ? "\n\n" + preview.warning : ""
      const confirmed = window.confirm(
        "Change " +
          plan.name +
          " from " +
          plan.sku_name +
          " to " +
          targetSku +
          "?\n\nThis changes the tier for every hosted web app and may change cost." +
          warning,
      )
      if (!confirmed) {
        return
      }

      setPendingAction("scale")
      await updatePlanSku(plan.resource_group, plan.name, targetSku, plan.sku_name)
      if (await loadPlans()) {
        setNotice("The App Service Plan was changed to " + targetSku + ".")
      }
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to change the App Service Plan")
    } finally {
      setPendingAction(null)
    }
  }

  const toggleAlwaysOn = async (app: WebAppSummary) => {
    if (!canWrite || !plan || app.always_on === null || !plan.always_on_eligible) {
      return
    }

    const enabled = !app.always_on
    const confirmed = window.confirm((enabled ? "Enable" : "Disable") + " Always On for " + app.name + "?")
    if (!confirmed) {
      return
    }

    setPendingAction("always-on:" + app.name)
    setNotice(null)
    setError(null)

    try {
      await updateAlwaysOn(plan.resource_group, plan.name, app.name, enabled, app.always_on)
      if (await loadPlans()) {
        setNotice((enabled ? "Enabled" : "Disabled") + " Always On for " + app.name + ".")
      }
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to update Always On")
    } finally {
      setPendingAction(null)
    }
  }

  return (
    <main className="mx-auto min-h-screen max-w-7xl px-5 py-8 lg:px-8">
      <header className="mb-8 flex flex-col gap-5 border-b border-slate-200 pb-7 dark:border-slate-800 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <div className="mb-3 flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-slate-950 text-white dark:bg-white dark:text-slate-950">
              <CloudCog size={20} aria-hidden="true" />
            </div>
            <span className="text-sm font-semibold tracking-wide text-slate-500 dark:text-slate-400">
              AZUREOPS
            </span>
          </div>
          <h1 className="text-3xl font-semibold tracking-tight text-slate-950 dark:text-white">
            Azure operations overview
          </h1>
          <p className="mt-2 max-w-2xl text-sm text-slate-500 dark:text-slate-400">
            Inspect the managed App Service Plan and apply controlled tier or Always On changes.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <Badge variant={loading ? "secondary" : loadStatus === "ready" ? "success" : "warning"}>
            {loading ? "Loading…" : loadStatus === "ready" ? "API connected" : "API unavailable"}
          </Badge>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void loadPlans()}
            disabled={loading || pendingAction !== null}
          >
            <RefreshCw
              size={15}
              className={loading || pendingAction === "scale" ? "animate-spin" : undefined}
              aria-hidden="true"
            />
            Refresh
          </Button>
        </div>
      </header>

      {error && (
        <div
          role="alert"
          className="mb-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-950 dark:bg-amber-950/40 dark:text-amber-200"
        >
          {error}
        </div>
      )}

      {notice && (
        <div className="mb-4 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900 dark:border-emerald-950 dark:bg-emerald-950/40 dark:text-emerald-200">
          {notice}
        </div>
      )}

      <div className="mb-6 grid gap-4 md:grid-cols-3">
        <Card>
          <CardContent className="flex items-center gap-4 pt-5">
            <div className="rounded-xl bg-blue-50 p-3 text-blue-700 dark:bg-blue-950/50 dark:text-blue-300">
              <Server size={20} aria-hidden="true" />
            </div>
            <div>
              <p className="text-sm text-slate-500 dark:text-slate-400">Managed plan</p>
              <p className="mt-1 text-xl font-semibold text-slate-950 dark:text-white">{plan?.name ?? "—"}</p>
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="flex items-center gap-4 pt-5">
            <div className="rounded-xl bg-emerald-50 p-3 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300">
              <Activity size={20} aria-hidden="true" />
            </div>
            <div>
              <p className="text-sm text-slate-500 dark:text-slate-400">Running web apps</p>
              <p className="mt-1 text-xl font-semibold text-slate-950 dark:text-white">
                {runningApps}{" "}
                <span className="text-sm font-normal text-slate-400">of {plan?.web_apps.length ?? 0}</span>
              </p>
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="flex items-center gap-4 pt-5">
            <div className="rounded-xl bg-violet-50 p-3 text-violet-700 dark:bg-violet-950/50 dark:text-violet-300">
              <ShieldCheck size={20} aria-hidden="true" />
            </div>
            <div>
              <p className="text-sm text-slate-500 dark:text-slate-400">Access mode</p>
              <p className="mt-1 text-xl font-semibold text-slate-950 dark:text-white">
                {loading ? "—" : loadStatus === "ready" ? "Managed writes" : "Unavailable"}
              </p>
            </div>
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)]">
        <Card className="min-w-0">
          <CardHeader>
            <div className="flex items-start justify-between gap-4">
              <div>
                <CardTitle>App Service Plan</CardTitle>
                <CardDescription>
                  Choose a resource group, then an App Service Plan in that group.
                </CardDescription>
              </div>
              <Badge variant="outline">{plan?.sku_name ?? "—"}</Badge>
            </div>
            {resourceGroups.length > 0 && (
              <div className="mt-4 grid gap-3 sm:grid-cols-2">
                <div className="flex min-w-0 flex-col gap-2">
                  <label
                    className="text-sm font-medium text-slate-700 dark:text-slate-200"
                    htmlFor="resource-group"
                  >
                    Resource group
                  </label>
                  <select
                    id="resource-group"
                    aria-label="Azure resource group"
                    className="w-full min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm outline-none focus:border-slate-500 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                    value={selectedResourceGroup}
                    onChange={(event) => {
                      setSelectedResourceGroup(event.target.value)
                      setSelectedPlanId("")
                    }}
                    disabled={loading || pendingAction !== null}
                  >
                    {resourceGroups.map((resourceGroup) => (
                      <option key={resourceGroup.name} value={resourceGroup.name}>
                        {resourceGroup.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="flex min-w-0 flex-col gap-2">
                  <label
                    className="text-sm font-medium text-slate-700 dark:text-slate-200"
                    htmlFor="managed-plan"
                  >
                    App Service Plan
                  </label>
                  <select
                    id="managed-plan"
                    aria-label="Managed App Service Plan"
                    className="w-full min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm outline-none focus:border-slate-500 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                    value={plan?.id ?? ""}
                    onChange={(event) => setSelectedPlanId(event.target.value)}
                    disabled={loading || pendingAction !== null || resourceGroupPlans.length === 0}
                  >
                    {resourceGroupPlans.length === 0 ? (
                      <option value="">No App Service Plans</option>
                    ) : (
                      resourceGroupPlans.map((candidate) => (
                        <option key={candidate.id} value={candidate.id}>
                          {candidate.name}
                        </option>
                      ))
                    )}
                  </select>
                </div>
              </div>
            )}
          </CardHeader>
          <CardContent>
            <div className="mb-4 flex flex-col gap-2 rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-900/50 sm:flex-row sm:items-center sm:justify-between">
              <label className="text-sm font-medium text-slate-700 dark:text-slate-200" htmlFor="target-sku">
                Change tier
              </label>
              <div className="flex w-full min-w-0 flex-col gap-2 sm:w-auto sm:flex-row">
                <select
                  id="target-sku"
                  aria-label="Target App Service Plan tier"
                  className="w-full min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm outline-none focus:border-slate-500 sm:w-auto dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
                  value={targetSku}
                  onChange={(event) => setTargetSku(event.target.value as PlanSku)}
                  disabled={!canWrite || !plan}
                >
                  <option value="" disabled>
                    Select tier
                  </option>
                  <option value="F1">F1 · Free</option>
                  <option value="B1">B1 · Basic Small</option>
                  <option value="B2">B2 · Basic Medium</option>
                  <option value="B3">B3 · Basic Large</option>
                </select>
                <Button
                  size="sm"
                  className="w-full sm:w-auto"
                  onClick={() => void applyPlanScale()}
                  disabled={!canWrite || !plan || !isPlanSku(targetSku) || targetSku === plan.sku_name}
                >
                  {pendingAction === "scale-preview"
                    ? "Checking..."
                    : pendingAction === "scale"
                      ? "Changing..."
                      : "Apply"}
                </Button>
              </div>
            </div>
            <dl className="divide-y divide-slate-100 text-sm dark:divide-slate-800">
              <div className="flex items-center justify-between gap-4 py-3">
                <dt className="text-slate-500 dark:text-slate-400">Resource group</dt>
                <dd className="font-medium text-slate-900 dark:text-slate-100">
                  {plan?.resource_group ?? "—"}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-4 py-3">
                <dt className="text-slate-500 dark:text-slate-400">Location</dt>
                <dd className="font-medium text-slate-900 dark:text-slate-100">{plan?.location ?? "—"}</dd>
              </div>
              <div className="flex items-center justify-between gap-4 py-3">
                <dt className="text-slate-500 dark:text-slate-400">Tier</dt>
                <dd className="font-medium text-slate-900 dark:text-slate-100">{plan?.sku_tier ?? "—"}</dd>
              </div>
              <div className="flex items-center justify-between gap-4 py-3">
                <dt className="text-slate-500 dark:text-slate-400">Workers</dt>
                <dd className="font-medium text-slate-900 dark:text-slate-100">
                  {plan?.number_of_workers ?? "—"}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-4 py-3">
                <dt className="text-slate-500 dark:text-slate-400">Always On capability</dt>
                <dd className="font-medium text-slate-900 dark:text-slate-100">
                  {!plan ? "—" : plan.always_on_eligible ? "Available" : "Unavailable on F1"}
                </dd>
              </div>
            </dl>
          </CardContent>
        </Card>

        <Card className="min-w-0">
          <CardHeader>
            <div className="flex items-start justify-between gap-4">
              <div>
                <CardTitle>Hosted web apps</CardTitle>
                <CardDescription>Apps sharing this App Service Plan.</CardDescription>
              </div>
              <Badge variant="secondary">
                <Database size={13} className="mr-1" aria-hidden="true" /> {plan?.web_apps.length ?? 0}{" "}
                resources
              </Badge>
            </div>
          </CardHeader>
          <CardContent>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-400 dark:border-slate-800">
                  <tr>
                    <th className="pb-3 pr-4 font-medium">Application</th>
                    <th className="pb-3 pr-4 font-medium">Environment</th>
                    <th className="pb-3 pr-4 font-medium">State</th>
                    <th className="pb-3 font-medium">Always On</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {plan?.web_apps.map((app) => {
                    const alwaysOnDisabled = !canWrite || !plan.always_on_eligible || app.always_on === null

                    return (
                      <tr key={app.name}>
                        <td className="py-4 pr-4">
                          <div className="font-medium text-slate-900 dark:text-slate-100">{app.name}</div>
                          <div className="mt-1 text-xs text-slate-400">{app.hostname ?? "No hostname"}</div>
                        </td>
                        <td className="py-4 pr-4 text-slate-600 dark:text-slate-300">{app.environment}</td>
                        <td className="py-4 pr-4">
                          <Badge variant={stateVariant(app.state)}>{app.state}</Badge>
                        </td>
                        <td className="py-4 text-slate-600 dark:text-slate-300">
                          {app.always_on === null ? (
                            <span>Unknown</span>
                          ) : (
                            <button
                              type="button"
                              role="switch"
                              aria-checked={app.always_on}
                              aria-label={app.name + " Always On"}
                              disabled={alwaysOnDisabled}
                              onClick={() => void toggleAlwaysOn(app)}
                              className="inline-flex items-center gap-2 rounded-md focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-500 disabled:cursor-not-allowed disabled:opacity-50"
                            >
                              <span
                                aria-hidden="true"
                                className={
                                  "inline-flex h-5 w-9 items-center rounded-full p-0.5 transition-colors " +
                                  (app.always_on ? "bg-emerald-600" : "bg-slate-300 dark:bg-slate-600")
                                }
                              >
                                <span
                                  className={
                                    "h-4 w-4 rounded-full bg-white shadow-sm transition-transform " +
                                    (app.always_on ? "translate-x-4" : "translate-x-0")
                                  }
                                />
                              </span>
                              <span>{app.always_on ? "Enabled" : "Disabled"}</span>
                            </button>
                          )}
                          {!plan.always_on_eligible && (
                            <div className="mt-1 text-xs text-slate-400">Scale up to enable</div>
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      </div>

      <footer className="mt-8 flex items-center gap-2 text-xs text-slate-400">
        <ShieldCheck size={14} aria-hidden="true" /> Confirm each change before applying it. Tier changes
        affect every app on the plan.
      </footer>
    </main>
  )
}

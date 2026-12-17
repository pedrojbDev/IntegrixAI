import { FileDown, RefreshCw, Zap } from "lucide-react"
import { useRef, useState } from "react"

import { DashboardPicker } from "@/components/filters/dashboard-picker"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { WINDOW_OPTIONS } from "@/lib/api/filters"
import { REPORT_PERIOD_OPTIONS } from "@/lib/api/reports"
import type { DashboardFilterOption, DashboardFilters, ReportPeriodDays } from "@/types/dashboard"

type DashboardFilterBarProps = {
  filters: DashboardFilters
  assistants: DashboardFilterOption[]
  assistantsStatus: "pending" | "error" | "success"
  tenants: DashboardFilterOption[]
  tenantsStatus: "pending" | "error" | "success"
  globalAllowed: boolean
  scopeReady: boolean
  onChange: (filters: DashboardFilters) => void
  onRefresh: () => void
  onSync: () => void
  onExportReport: (periodDays: ReportPeriodDays) => void
  refreshing?: boolean
  syncing?: boolean
  exporting?: boolean
  isAdmin: boolean
}

export function DashboardFilterBar({
  filters,
  assistants,
  assistantsStatus,
  tenants,
  tenantsStatus,
  globalAllowed,
  scopeReady,
  onChange,
  onRefresh,
  onSync,
  onExportReport,
  refreshing,
  syncing,
  exporting,
  isAdmin,
}: DashboardFilterBarProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [reportPeriodDays, setReportPeriodDays] = useState<ReportPeriodDays>(30)
  const [startDate, setStartDate] = useState(filters.startDate || "")
  const [endDate, setEndDate] = useState(filters.endDate || "")
  const [dateError, setDateError] = useState("")
  const assistantId = filters.assistantId?.trim() || ""
  const selectedAssistant = assistants.find((assistant) => assistant.id === assistantId)
  const selectedLabel = selectedAssistant?.name || (assistantId ? "Assistente selecionado" : "Visão geral da operação")
  const tenantId = filters.tenantId?.trim() || ""
  const tenantLabel = tenants.find((tenant) => tenant.id === tenantId)?.name || tenantId
    || (globalAllowed ? "Todas as organizações" : "Selecionar organização")

  function applyDates() {
    const days = (Date.parse(`${endDate}T00:00:00Z`) - Date.parse(`${startDate}T00:00:00Z`)) / 86400000
    if (!startDate || !endDate || !Number.isFinite(days) || days < 0 || days > 365) {
      setDateError("Escolha duas datas em ordem, com até 366 dias no intervalo.")
      return
    }
    setDateError("")
    onChange({ ...filters, window: "custom", startDate, endDate })
  }

  function changeWindow(window: DashboardFilters["window"]) {
    setDateError("")
    if (window === "custom") {
      const today = new Intl.DateTimeFormat("sv-SE", { timeZone: "America/Sao_Paulo" }).format(new Date())
      const start = filters.startDate || today
      const end = filters.endDate || today
      setStartDate(start)
      setEndDate(end)
      onChange({ ...filters, window, startDate: start, endDate: end })
    } else {
      onChange({ ...filters, window, startDate: undefined, endDate: undefined })
    }
  }

  return (
    <div className="flex flex-col gap-3 border-b border-border bg-background/95 px-4 py-3 backdrop-blur lg:px-6">
      <div className="flex flex-col gap-3 xl:flex-row xl:items-end">
        <div className="grid min-w-0 flex-1 grid-cols-1 gap-3 sm:grid-cols-3">
          <label className="space-y-1.5">
            <span className="text-xs font-medium text-muted-foreground">Período do painel</span>
            <Select value={filters.window} onChange={(event) => changeWindow(event.target.value as DashboardFilters["window"])}>
              {WINDOW_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </label>
          <DashboardPicker
            label="Organização"
            title="Selecione uma organização"
            value={tenantId}
            valueLabel={tenantLabel}
            options={globalAllowed ? [{ id: "", name: "Todas as organizações" }, ...tenants] : tenants}
            status={tenantsStatus}
            emptyMessage="Nenhuma organização disponível."
            onSelect={(id) => onChange({ ...filters, tenantId: id || undefined })}
          />
          <DashboardPicker
            label="Assistente"
            title="Selecione um assistente"
            value={assistantId}
            valueLabel={scopeReady ? selectedLabel : "Escolha primeiro a organização"}
            options={scopeReady ? [{ id: "", name: "Visão geral da operação" }, ...assistants] : []}
            status={assistantsStatus}
            emptyMessage="Nenhum assistente disponível."
            disabled={!scopeReady}
            onSelect={(id) => onChange({ ...filters, assistantId: id || undefined })}
          />
        </div>
        <div className="flex flex-wrap gap-2">
          <Button className="flex-1 px-3 xl:flex-none" disabled={refreshing} onClick={onRefresh} type="button" variant="outline">
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            {refreshing ? "Atualizando…" : "Atualizar"}
          </Button>
          {isAdmin ? (
            <Button className="flex-1 px-3 xl:flex-none" disabled={syncing} onClick={onSync} type="button" variant="outline">
              <Zap className="h-4 w-4" aria-hidden="true" />
              {syncing ? "Sincronizando…" : "Sincronizar custos"}
            </Button>
          ) : null}
          <Button className="flex-1 xl:flex-none" disabled={exporting || !scopeReady} type="button" onClick={() => {
            const matching = REPORT_PERIOD_OPTIONS.find(option => filters.window === `${option.value}d`)
            setReportPeriodDays(matching?.value ?? 30)
            dialog.current?.showModal()
          }}>
            <FileDown className="h-4 w-4" aria-hidden="true" />
            {exporting ? "Gerando PDF…" : "Relatório PDF"}
          </Button>
        </div>
        <dialog ref={dialog} aria-labelledby="report-title" className="m-auto w-[calc(100%-2rem)] max-w-md rounded-xl border bg-card p-6 text-foreground shadow-xl backdrop:bg-black/60">
          <h2 id="report-title" className="text-lg font-semibold">Relatório operacional</h2>
          <p className="mt-1 text-sm text-muted-foreground">Atendimento, custos e desempenho das ferramentas.</p>
          <dl className="my-5 space-y-2 border-y py-4 text-sm">
            <dt className="text-xs text-muted-foreground">Organização</dt>
            <dd className="break-words">{tenantLabel}</dd>
            <dt className="text-xs text-muted-foreground">Assistente</dt>
            <dd className="break-words">{selectedLabel}</dd>
          </dl>
          <label className="space-y-2 text-sm font-medium">
            Período do PDF
            <Select value={reportPeriodDays} onChange={event => setReportPeriodDays(Number(event.target.value) as ReportPeriodDays)}>
              {REPORT_PERIOD_OPTIONS.map(option => (
                <option key={option.value} value={option.value}>Últimos {option.label}</option>
              ))}
            </Select>
          </label>
          <p className="mt-2 text-sm text-muted-foreground">O PDF usa o período acima, independente das datas do painel.</p>
          <div className="mt-6 flex justify-end gap-2">
            <Button variant="outline" onClick={() => dialog.current?.close()}>Cancelar</Button>
            <Button disabled={exporting} onClick={() => {
              dialog.current?.close()
              onExportReport(reportPeriodDays)
            }}>Baixar PDF</Button>
          </div>
        </dialog>
      </div>
      {filters.window === "custom" ? (
        <div className="flex flex-wrap items-end gap-3 rounded-md border border-border bg-muted/30 p-3" role="group" aria-label="Intervalo personalizado">
          <label className="space-y-1.5">
            <span className="block text-xs font-medium text-muted-foreground">De</span>
            <Input aria-label="Data inicial" type="date" value={startDate} onChange={(event) => setStartDate(event.target.value)} />
          </label>
          <label className="space-y-1.5">
            <span className="block text-xs font-medium text-muted-foreground">Até</span>
            <Input aria-label="Data final" type="date" value={endDate} onChange={(event) => setEndDate(event.target.value)} />
          </label>
          <Button onClick={applyDates} type="button" variant="outline">Aplicar datas</Button>
          <span className="text-xs text-muted-foreground">Datas inclusivas · horário de São Paulo · até 366 dias</span>
          {dateError ? <p className="w-full text-sm text-destructive" role="alert">{dateError}</p> : null}
        </div>
      ) : null}
    </div>
  )
}

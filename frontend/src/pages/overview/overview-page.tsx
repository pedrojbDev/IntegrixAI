import { useCallback } from "react"

import { ResponsiveLineChart } from "@/components/charts/responsive-line-chart"
import { EmptyState, ErrorState, PanelSkeleton } from "@/components/feedback/state-panels"
import { SectionHeader } from "@/components/layout/section-header"
import { ToolsTable } from "@/components/tables/tools-table"
import { Card, CardContent, CardHeader } from "@/components/ui/card"
import { useSessionQuery } from "@/features/auth/use-auth"
import { useDashboardPreferences } from "@/features/shared-dashboard/dashboard-preferences"
import { useDashboardAssistantsQuery, useOverviewQueries } from "@/hooks/use-dashboard-queries"
import { useRefreshEvent } from "@/hooks/use-refresh-event"
import {
  formatCurrencyBRL,
  formatCurrencyUSD,
  formatDateTimeBR,
  formatDurationMs,
  formatDurationSeconds,
  formatNumberBR,
  formatPercent,
} from "@/lib/format"

const categories: Record<string, string> = {
  transport: "Telefonia", stt: "Transcrição", llm: "Modelo de linguagem",
  tts: "Síntese de voz", vapi: "Plataforma Vapi", analysis: "Análise pós-chamada",
  adjustment_and_other: "Ajustes e outros",
}

const syncLabels: Record<string, string> = { fresh: "Em dia", delayed: "Atrasada", stale: "Desatualizada" }

function Reading({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 py-3 text-sm">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="font-medium">{value}</dd>
    </div>
  )
}

function rate(part: number, total: number) {
  return total > 0 ? (part / total) * 100 : 0
}

export function OverviewPage() {
  const { filters } = useDashboardPreferences()
  const session = useSessionQuery()
  const principalId = session.data?.authenticated ? session.data.principal.id : undefined
  const assistants = useDashboardAssistantsQuery(principalId, filters.tenantId?.trim())
  const queries = useOverviewQueries(filters)
  const loading = queries.health.isLoading || queries.overview.isLoading || queries.costs.isLoading || queries.tools.isLoading
  const error = queries.overview.error || queries.costs.error || queries.tools.error || queries.health.error

  const refresh = useCallback(() => {
    void queries.health.refetch()
    void queries.overview.refetch()
    void queries.costs.refetch()
    void queries.tools.refetch()
  }, [queries.costs, queries.health, queries.overview, queries.tools])
  useRefreshEvent(refresh)

  if (loading) {
    return <PanelSkeleton rows={10} />
  }

  if (error) {
    return <ErrorState error={error} />
  }

  const overview = queries.overview.data
  const costs = queries.costs.data
  const tools = queries.tools.data || []
  const health = queries.health.data

  if (!overview || !costs || !health) {
    return <EmptyState description="Nenhum dado operacional foi retornado para os filtros atuais." title="Sem dados" />
  }

  const totalCalls = overview.kpis.totalCalls
  const breakdown = overview.assistantBreakdown
  const assistantNames = new Map(assistants.data?.map(({ id, name }) => [id, name]))
  const quality = overview.questionQuality
  const evaluatedQuestions = quality
    ? quality.fullyAnsweredCalls + quality.partlyAnsweredCalls + quality.unansweredCalls
    : 0
  const automatedResolutionRate = rate(overview.kpis.automatedResolutionCalls, totalCalls)
  const successfulHandoffRate = rate(overview.kpis.successfulHandoffCalls, totalCalls)
  const { kpis } = overview
  const { summary, fx, reconciliation } = costs
  const hasCost = summary.callsWithCost > 0
  const hasDuration = summary.callsWithDuration > 0
  const success = totalCalls ? formatPercent(kpis.agentSuccessRatePct) : "—"
  const indicators = [
    ["Chamadas", formatNumberBR(totalCalls), "Com resultado registrado"],
    ["Sucesso do agente", success, `${formatNumberBR(kpis.successfulAgentCalls)} resolvidas ou transferidas`],
    ["Resolução automática", totalCalls ? formatPercent(automatedResolutionRate) : "—", `${formatNumberBR(kpis.automatedResolutionCalls)} sem intervenção humana`],
    ["Transferências", totalCalls ? formatPercent(successfulHandoffRate) : "—", `${formatNumberBR(kpis.successfulHandoffCalls)} para a equipe humana`],
  ]
  const state = health.healthState
  const status = state === "stable" ? "Estável" : state === "critical" ? "Crítico" : state === "warning" ? "Atenção" : "Sem dados"
  const costPerMinute = summary.totalDurationSeconds > 0 && summary.callsWithDuration === summary.vapiCalls && summary.callsWithCost === summary.vapiCalls
    ? formatCurrencyUSD(summary.totalCostUsd / (summary.totalDurationSeconds / 60))
    : "—"

  return (
    <div className="space-y-5 tabular-nums [overflow-wrap:anywhere]">
      <section aria-label="Resultados do atendimento" className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border bg-border xl:grid-cols-4">
        {indicators.map(([label, value, detail]) => (
          <div className="bg-card p-4 sm:p-5" key={label}>
            <h2 className="text-sm font-medium">{label}</h2>
            <p className={`my-2 text-2xl font-semibold tracking-tight sm:text-3xl ${label === "Sucesso do agente" && totalCalls ? "text-primary" : ""}`}>{value}</p>
            <p className="text-xs text-muted-foreground">{detail}</p>
          </div>
        ))}
      </section>

      {!filters.assistantId && breakdown && totalCalls > 0 && (
        <Card>
          <CardHeader>
            <h2 className="text-sm font-medium">Chamadas por assistente</h2>
          </CardHeader>
          <CardContent>
            <dl className="divide-y">
              {breakdown.items.map(({ assistantId, totalCalls }) => (
                <Reading
                  key={assistantId}
                  label={assistantNames.get(assistantId) ?? `Assistente ${assistantId.slice(-8)}`}
                  value={formatNumberBR(totalCalls)}
                />
              ))}
              {breakdown.unassignedCalls > 0 && (
                <Reading label="Sem assistente identificado" value={formatNumberBR(breakdown.unassignedCalls)} />
              )}
            </dl>
          </CardContent>
        </Card>
      )}

      {quality?.enabled && (
        <section aria-label="Qualidade do atendimento" className="grid gap-3 sm:grid-cols-2">
          <Card>
            <CardContent className="pt-4">
              <h2 className="text-sm font-medium">Resolutividade</h2>
              <p className="my-2 text-2xl font-semibold">
                {totalCalls && quality.classifiedCalls ? formatPercent(rate(quality.resolvedCalls, totalCalls)) : "—"}
              </p>
              <p className="text-xs text-muted-foreground">
                {quality.classifiedCalls
                  ? `${formatNumberBR(quality.resolvedCalls)} de ${formatNumberBR(totalCalls)} chamadas. Inclui ${formatNumberBR(quality.initialHumanResolutions)} pedidos iniciais por atendente com transferência concluída.`
                  : "Aguardando análise da intenção inicial."}
              </p>
              {quality.classifiedCalls > 0 && quality.classifiedCalls < totalCalls && (
                <p className="mt-1 text-xs text-muted-foreground">
                  Intenção analisada em {formatNumberBR(quality.classifiedCalls)} de {formatNumberBR(totalCalls)} chamadas.
                </p>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardContent className="pt-4">
              <h2 className="text-sm font-medium">Dúvidas respondidas</h2>
              <p className="my-2 text-2xl font-semibold">
                {evaluatedQuestions ? formatPercent(rate(quality.fullyAnsweredCalls, evaluatedQuestions)) : "—"}
              </p>
              <p className="text-xs text-muted-foreground">
                {evaluatedQuestions
                  ? `${formatNumberBR(quality.fullyAnsweredCalls)} de ${formatNumberBR(evaluatedQuestions)} dúvidas avaliadas receberam resposta completa.`
                  : "Nenhuma dúvida avaliável neste período."}
              </p>
              {quality.classifiedCalls > 0 && (
                <p className="mt-1 text-xs text-muted-foreground">
                  {formatNumberBR(quality.classifiedCalls)} de {formatNumberBR(totalCalls)} chamadas analisadas.
                </p>
              )}
            </CardContent>
          </Card>
        </section>
      )}

      <section className="grid gap-5 xl:grid-cols-[minmax(0,2fr)_minmax(310px,1fr)]">
        <Card className="min-w-0">
          <CardHeader>
            <SectionHeader title="Evolução das chamadas" description="Intervalos com atividade, no horário de Brasília." />
          </CardHeader>
          <CardContent>
            {overview.series.length ? (
              <ResponsiveLineChart data={overview.series} series={[
                { key: "calls", label: "Chamadas", color: "hsl(var(--chart-3))", area: true },
                { key: "automatedResolutions", label: "Resoluções automáticas", color: "hsl(var(--primary))" },
                { key: "successfulHandoffs", label: "Transferências", color: "hsl(var(--warning))" },
              ]} />
            ) : <EmptyState title="Sem chamadas" description="Não há atendimentos concluídos neste período." />}
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="flex-row items-center justify-between space-y-0">
            <SectionHeader title="Estado da operação" />
            <span className="flex items-center gap-2 text-sm">
              <span className={`h-2 w-2 rounded-full ${state === "stable" ? "bg-primary" : state === "critical" ? "bg-destructive" : state === "warning" ? "bg-warning" : "bg-muted-foreground"}`} />
              {status}
            </span>
          </CardHeader>
          <CardContent>
            <p className="text-xs text-muted-foreground">Duração média da chamada</p>
            <p className="my-1 text-2xl font-semibold">{hasDuration ? formatDurationSeconds(summary.avgDurationSeconds) : "—"}</p>
            <p className="mb-3 text-xs text-muted-foreground">{hasDuration ? `${formatDurationSeconds(summary.totalDurationSeconds)} em ${formatNumberBR(summary.callsWithDuration)} chamadas` : "Sem duração registrada"}</p>
            <dl className="divide-y border-t">
              <Reading label="Execuções de ferramentas" value={formatNumberBR(kpis.toolExecutionCount)} />
              <Reading label="Tempo médio por execução" value={kpis.toolExecutionCount ? formatDurationMs(kpis.avgDurationMs) : "—"} />
              <Reading label="Falhas técnicas" value={kpis.toolExecutionCount ? `${formatNumberBR(kpis.technicalFailureEvents)} (${formatPercent(kpis.technicalFailureRatePct)})` : "—"} />
              <Reading label="Sincronização de custos" value={syncLabels[health.sync.freshnessState] ?? "Sem registro"} />
            </dl>
            {health.sync.lastSyncedAt && <p className="text-xs text-muted-foreground">Última sincronização em {formatDateTimeBR(health.sync.lastSyncedAt)}</p>}
          </CardContent>
        </Card>
      </section>

      {costs.visibility === "hidden" ? (
        <p className="rounded-lg border p-4 text-sm text-muted-foreground">Os valores financeiros ainda não foram liberados.</p>
      ) : (
        <section className="space-y-4">
          <div className="pt-2">
            <h2 className="font-semibold">Custos e consumo</h2>
            <p className="mt-1 text-sm text-muted-foreground">
              {costs.visibility === "admin_preview" && "Prévia administrativa. "}
              A Vapi contabiliza as chamadas pela data de início. O total pode diferir do volume de atendimentos.
            </p>
          </div>
          <div className="grid gap-5 xl:grid-cols-[minmax(0,2fr)_minmax(310px,1fr)]">
            <Card className="min-w-0">
              <CardHeader className="grid gap-4 space-y-0 sm:grid-cols-2">
                <div>
                  <h3 className="text-sm text-muted-foreground">Custo total da Vapi</h3>
                  <p className="mt-1 break-words text-2xl font-semibold">{hasCost ? formatCurrencyUSD(summary.totalCostUsd) : "—"}</p>
                </div>
                <div>
                  <h3 className="text-sm text-muted-foreground">Conversão em reais · {fx.complete ? "PTAX" : "PTAX incompleta"}</h3>
                  <p className="mt-1 break-words text-2xl font-semibold">{hasCost ? formatCurrencyBRL(summary.totalCostBrl) : "—"}</p>
                </div>
              </CardHeader>
              <CardContent>
                {hasCost && costs.series.length ? (
                  <ResponsiveLineChart data={costs.series} series={[
                    { key: "costUsd", label: "Dólares", format: formatCurrencyUSD, color: "hsl(var(--chart-3))", area: true },
                    { key: "costBrl", label: "Reais", format: formatCurrencyBRL, color: "hsl(var(--primary))" },
                  ]} />
                ) : <EmptyState title="Sem série de custos" description="Não há valores por intervalo para os filtros atuais." />}
              </CardContent>
            </Card>
            <Card>
              <CardHeader><SectionHeader title="Composição dos custos" /></CardHeader>
              <CardContent>
                {hasCost && costs.breakdown.length ? (
                  <ul className="space-y-3">
                    {costs.breakdown.map(item => (
                      <li key={item.category}>
                        <div className="flex flex-wrap justify-between gap-1 text-sm">
                          <span>{categories[item.category] ?? item.category}</span>
                          <span>{formatCurrencyUSD(item.costUsd)} <span className="text-xs text-muted-foreground">· {formatPercent(item.sharePct)}</span></span>
                        </div>
                        <div className="mt-1.5 h-1 overflow-hidden rounded bg-muted">
                          <div className="h-full bg-primary" style={{ width: `${Math.min(100, Math.max(0, item.sharePct))}%` }} />
                        </div>
                      </li>
                    ))}
                  </ul>
                ) : <p className="text-sm text-muted-foreground">Sem componentes informados.</p>}
                <dl className="mt-4 divide-y border-t">
                  <Reading label="Custo por chamada" value={hasCost ? formatCurrencyUSD(summary.avgCostPerCallUsd) : "—"} />
                  <Reading label="Custo por minuto" value={costPerMinute} />
                </dl>
              </CardContent>
            </Card>
          </div>
          <details className="rounded-lg border bg-card px-5">
            <summary className="cursor-pointer py-4 text-sm font-medium">
              Cobertura de custos · {summary.vapiCalls ? formatPercent(summary.coveragePct) : "Sem chamadas"} · {formatNumberBR(summary.callsWithoutCost)} sem custo informado
            </summary>
            <div className="grid gap-x-10 border-t pb-3 md:grid-cols-2">
              <dl className="divide-y">
                <Reading label="Chamadas com custo" value={`${summary.callsWithCost} de ${summary.vapiCalls}`} />
                <Reading label="Chamadas vinculadas à Vapi" value={`${reconciliation.linkedOperationalCalls} de ${reconciliation.operationalCalls}`} />
                <Reading label="Chamadas com ajustes" value={formatNumberBR(reconciliation.componentAdjustmentCalls)} />
              </dl>
              <dl className="divide-y">
                <Reading label="Última cotação PTAX" value={fx.lastRateDate?.split("-").reverse().join("/") ?? "—"} />
                <Reading label="Conversões provisórias" value={formatNumberBR(fx.provisionalCalls)} />
                <Reading label="Sem conversão" value={formatNumberBR(fx.missingRateCalls)} />
              </dl>
            </div>
          </details>
        </section>
      )}
      <Card>
        <CardHeader>
          <SectionHeader title="Desempenho por ferramenta" description="Uma chamada pode executar várias ferramentas. As taxas usam o número de execuções." />
        </CardHeader>
        <CardContent>
          {tools.length ? <ToolsTable items={tools} /> : <EmptyState description="Nenhuma ferramenta executada neste período." title="Sem execuções" />}
        </CardContent>
      </Card>
    </div>
  )
}

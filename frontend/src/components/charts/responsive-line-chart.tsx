import {
  Area,
  ComposedChart,
  CartesianGrid,
  Line,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts"
import { useEffect, useRef, useState } from "react"

import { formatDateTimeBR, formatNumberBR } from "@/lib/format"

type SeriesConfig = {
  key: string
  label: string
  color: string
  area?: boolean
  format?: (value: number) => string
}

type ResponsiveLineChartProps = {
  data: Array<Record<string, string | number | null>>
  series: SeriesConfig[]
}

export function ResponsiveLineChart({ data, series }: ResponsiveLineChartProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const [chartWidth, setChartWidth] = useState(0)

  useEffect(() => {
    const container = containerRef.current
    if (!container) {
      return
    }

    const updateWidth = () => {
      setChartWidth(Math.floor(container.clientWidth))
    }
    updateWidth()

    const observer = new ResizeObserver(updateWidth)
    observer.observe(container)
    return () => observer.disconnect()
  }, [])

  return (
    <div className="w-full min-w-0 text-xs" ref={containerRef}>
      <ul className="mb-4 flex flex-wrap gap-x-5 gap-y-2 text-muted-foreground">
        {series.map(item => (
          <li className="flex items-center gap-2" key={item.key}>
            <span className="h-0.5 w-4" style={{ backgroundColor: item.color }} />
            {item.label}
          </li>
        ))}
      </ul>
      {chartWidth > 0 ? (
        <ComposedChart data={data} height={256} margin={{ bottom: 0, left: -18, right: 10, top: 8 }} width={chartWidth}>
          <CartesianGrid stroke="hsl(var(--border))" strokeDasharray="3 3" vertical={false} />
          <XAxis
            axisLine={false}
            dataKey="timestamp"
            minTickGap={28}
            stroke="hsl(var(--muted-foreground))"
            tickFormatter={(value) => formatDateTimeBR(String(value))}
            tickLine={false}
            tickMargin={10}
          />
          <YAxis
            axisLine={false}
            allowDecimals={!series.some(item => item.key === "calls")}
            stroke="hsl(var(--muted-foreground))"
            tickFormatter={(value) => formatNumberBR(Number(value))}
            tickLine={false}
            width={58}
          />
          <Tooltip
            formatter={(value, name) => {
              const format = series.find(item => item.label === name)?.format ?? formatNumberBR
              return [format(Number(value)), name]
            }}
            contentStyle={{
              background: "hsl(var(--popover))",
              border: "1px solid hsl(var(--border))",
              borderRadius: "8px",
              color: "hsl(var(--popover-foreground))",
            }}
            labelFormatter={(value) => formatDateTimeBR(String(value))}
          />
          {series.map((item) =>
            item.area ? (
              <Area
                dataKey={item.key}
                fill={item.color}
                fillOpacity={0.07}
                dot={data.length === 1}
                isAnimationActive={false}
                key={item.key}
                name={item.label}
                stroke={item.color}
                strokeWidth={2}
                type="linear"
              />
            ) : (
              <Line
                dataKey={item.key}
                dot={data.length === 1}
                isAnimationActive={false}
                key={item.key}
                name={item.label}
                stroke={item.color}
                strokeWidth={2}
                type="linear"
              />
            ),
          )}
        </ComposedChart>
      ) : null}
    </div>
  )
}

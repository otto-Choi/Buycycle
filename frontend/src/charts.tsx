import { Card } from '@astryxdesign/core/Card'
import { Text } from '@astryxdesign/core/Text'
import { VStack } from '@astryxdesign/core/VStack'
import { Bar, CartesianGrid, Cell, ComposedChart, Label, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer, Scatter, Tooltip, XAxis, YAxis } from 'recharts'
import { won } from './api'
import { CATEGORICAL, NEUTRAL, percent, type Part, type PerformanceRow, type WeightRow } from './chartData'

const AXIS_TICK = { fontSize: 'var(--font-size-sm)', fill: 'var(--color-text-secondary)' }
const LEGEND_TEXT = { fontSize: 'var(--font-size-sm)' }
const legendText = (value: string) => (
  <Text type="supporting" color="secondary">
    {value}
  </Text>
)

function TooltipCard({ title, rows }: { title: string; rows: string[] }) {
  return (
    <Card padding={3}>
      <VStack gap={1}>
        <Text type="label">{title}</Text>
        {rows.map(row => (
          <Text key={row} type="supporting" color="secondary">
            {row}
          </Text>
        ))}
      </VStack>
    </Card>
  )
}

type Hovered<T> = { active?: boolean; payload?: readonly { payload?: T }[] }

function TargetTick(props: { cx?: number; cy?: number }) {
  const { cx = 0, cy = 0 } = props
  return <rect x={cx - 1.5} y={cy - 11} width={3} height={22} rx={1.5} fill={NEUTRAL} />
}

const signed = (weight: number) => `${weight > 0 ? '+' : ''}${percent(weight)}p`

export function WeightChart({ rows }: { rows: WeightRow[] }) {
  const hasAfter = rows.some(row => row.after !== undefined)
  const data = rows.map(row => ({ ...row, nowPct: row.now / 100, afterPct: (row.after ?? 0) / 100, targetPct: row.target / 100 }))
  const max = Math.ceil(Math.max(10, ...data.flatMap(r => [r.nowPct, r.afterPct, r.targetPct])) / 10) * 10

  const tooltip = ({ active, payload }: Hovered<(typeof data)[number]>) => {
    const row = payload?.[0]?.payload
    if (!active || !row) return null
    const lines = [`지금 ${percent(row.now)}${row.value === undefined ? '' : ` (${won(row.value)})`}`]
    if (row.after !== undefined) lines.push(`주문 뒤 ${percent(row.after)}`)
    lines.push(`목표 ${percent(row.target)}`, `차이 ${signed((row.after ?? row.now) - row.target)}`)
    return <TooltipCard title={row.label} rows={lines} />
  }

  return (
    <ResponsiveContainer width="100%" height={rows.length * (hasAfter ? 56 : 44) + 56}>
      <ComposedChart data={data} layout="vertical" margin={{ top: 0, right: 16, bottom: 0, left: 0 }} barGap={2}>
        <XAxis type="number" domain={[0, max]} ticks={Array.from({ length: max / 10 + 1 }, (_, i) => i * 10)} unit="%" tick={AXIS_TICK} axisLine={false} tickLine={false} />
        <YAxis type="category" dataKey="label" width={160} tick={AXIS_TICK} axisLine={false} tickLine={false} />
        <Tooltip content={tooltip} cursor={{ fill: 'var(--color-background-muted)' }} />
        <Legend verticalAlign="top" align="left" height={32} wrapperStyle={LEGEND_TEXT} formatter={legendText} itemSorter={null} />
        <Bar name="지금 비중" dataKey="nowPct" fill={CATEGORICAL[0]} barSize={12} radius={[0, 4, 4, 0]} isAnimationActive={false} />
        {hasAfter && (
          <Bar name="주문 뒤 비중" dataKey="afterPct" fill={CATEGORICAL[1]} barSize={12} radius={[0, 4, 4, 0]} isAnimationActive={false} />
        )}
        <Scatter name="목표 비중" dataKey="targetPct" fill={NEUTRAL} shape={TargetTick} legendType="rect" isAnimationActive={false} />
      </ComposedChart>
    </ResponsiveContainer>
  )
}

export function CompositionDonut({ parts }: { parts: Part[] }) {
  const total = parts.reduce((sum, part) => sum + part.value, 0)
  const share = (value: number) => `${((value / total) * 100).toFixed(1)}%`
  const named = parts.map(part => ({ ...part, label: `${part.name} ${share(part.value)}` }))

  const tooltip = ({ active, payload }: Hovered<(typeof named)[number]>) => {
    const part = payload?.[0]?.payload
    if (!active || !part) return null
    return <TooltipCard title={part.name} rows={[`${won(part.value)} (${share(part.value)})`]} />
  }

  return (
    <ResponsiveContainer width="100%" height={200}>
      <PieChart>
        <Tooltip content={tooltip} />
        <Legend layout="vertical" verticalAlign="middle" align="right" wrapperStyle={LEGEND_TEXT} formatter={legendText} />
        <Pie
          data={named}
          dataKey="value"
          nameKey="label"
          innerRadius="62%"
          outerRadius="95%"
          cornerRadius={4}
          stroke="var(--color-background-card)"
          strokeWidth={2}
          isAnimationActive={false}
        >
          {named.map(part => (
            <Cell key={part.key} fill={part.color} />
          ))}
          <Label value={won(total)} position="center" fill="var(--color-text-primary)" fontSize="var(--font-size-base)" />
        </Pie>
      </PieChart>
    </ResponsiveContainer>
  )
}

const manwon = (value: number) => `${Math.round(value / 10_000).toLocaleString('ko-KR')}만`

export function PerformanceChart({ rows, rateLabel }: { rows: PerformanceRow[]; rateLabel: string }) {
  const tooltip = ({ active, payload }: Hovered<PerformanceRow>) => {
    const row = payload?.[0]?.payload
    if (!active || !row) return null
    return (
      <TooltipCard
        title={row.day}
        rows={[`실제 평가 ${won(row.value)}`, `${rateLabel} ${won(row.deposit)}`, `투입 원금 ${won(row.invested)}`, `차이 ${won(row.value - row.deposit)}`]}
      />
    )
  }

  return (
    <ResponsiveContainer width="100%" height={280}>
      <LineChart data={rows} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
        <CartesianGrid vertical={false} stroke="var(--color-border)" />
        <XAxis dataKey="day" tickFormatter={(day: string) => day.slice(2).replaceAll('-', '.')} tick={AXIS_TICK} axisLine={false} tickLine={false} minTickGap={32} />
        <YAxis tickFormatter={manwon} tick={AXIS_TICK} axisLine={false} tickLine={false} width={64} domain={['auto', 'auto']} />
        <Tooltip content={tooltip} cursor={{ stroke: 'var(--color-border)' }} />
        <Legend verticalAlign="top" align="left" height={32} wrapperStyle={LEGEND_TEXT} formatter={legendText} itemSorter={null} />
        <Line name="실제 평가금액" dataKey="value" stroke={CATEGORICAL[0]} strokeWidth={2} dot={false} activeDot={{ r: 4 }} isAnimationActive={false} />
        <Line name={rateLabel} dataKey="deposit" stroke={CATEGORICAL[1]} strokeWidth={2} dot={false} activeDot={{ r: 4 }} isAnimationActive={false} />
        <Line name="투입 원금" dataKey="invested" type="stepAfter" stroke={NEUTRAL} strokeWidth={2} strokeDasharray="4 4" dot={false} isAnimationActive={false} />
      </LineChart>
    </ResponsiveContainer>
  )
}

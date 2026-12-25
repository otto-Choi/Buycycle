import { Card } from '@astryxdesign/core/Card'
import { Text } from '@astryxdesign/core/Text'
import { VStack } from '@astryxdesign/core/VStack'
import { Bar, BarChart, CartesianGrid, Cell, ComposedChart, Label, Legend, Line, LineChart, Pie, PieChart, ReferenceLine, ResponsiveContainer, Scatter, Tooltip, XAxis, YAxis } from 'recharts'
import { signedPercent, won } from './api'
import { textWidth } from './measure'
import { CATEGORICAL, NEUTRAL, OVER, UNDER, percent, type Part, type PerformanceRow, type WeightRow } from './chartData'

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

const LABEL_GAP = 16
const MAX_LABEL_WIDTH = 240
const labelWidth = (labels: string[]) => Math.min(MAX_LABEL_WIDTH, Math.ceil(Math.max(0, ...labels.map(label => textWidth(label, 'chart')))) + LABEL_GAP)

function NameTick({ x = 0, y = 0, payload }: { x?: number | string; y?: number | string; payload?: { value: string } }) {
  return (
    <text x={x} y={y} dy="0.35em" textAnchor="end" {...AXIS_TICK}>
      {payload?.value}
    </text>
  )
}

const signed = (weight: number) => `${signedPercent(weight / 100, 1)}p`

export function GapChart({ rows }: { rows: WeightRow[] }) {
  const data = rows.map(row => {
    const gapPct = (row.now - row.target) / 100
    return { ...row, gapPct, over: gapPct > 0 ? gapPct : null, under: gapPct < 0 ? gapPct : null, detail: signed(row.now - row.target) }
  })
  const reach = Math.ceil(Math.max(10, ...data.map(r => Math.abs(r.gapPct))) / 10) * 10

  const tooltip = ({ active, payload }: Hovered<(typeof data)[number]>) => {
    const row = payload?.[0]?.payload
    if (!active || !row) return null
    const lines = [`지금 ${percent(row.now)}${row.value === undefined ? '' : ` (${won(row.value)})`}`, `목표 ${percent(row.target)}`, `차이 ${signed(row.now - row.target)}`]
    return <TooltipCard title={row.label} rows={lines} />
  }

  return (
    <ResponsiveContainer width="100%" height={rows.length * 44 + 72}>
      <BarChart data={data} layout="vertical" margin={{ top: 0, right: 8, bottom: 0, left: 0 }}>
        <XAxis type="number" domain={[-reach, reach]} ticks={[-reach, -reach / 2, 0, reach / 2, reach]} tickFormatter={(gap: number) => `${signedPercent(gap, Number.isInteger(gap) ? 0 : 1)}p`} tick={AXIS_TICK} axisLine={false} tickLine={false} />
        <YAxis yAxisId="name" type="category" dataKey="label" width={labelWidth(rows.map(r => r.label))} tick={NameTick} axisLine={false} tickLine={false} />
        <YAxis yAxisId="detail" type="category" dataKey="detail" orientation="right" width={labelWidth(data.map(r => r.detail))} tick={AXIS_TICK} axisLine={false} tickLine={false} />
        <Tooltip axisId="name" content={tooltip} cursor={{ fill: 'var(--color-background-gray)', stroke: 'none' }} />
        <Legend verticalAlign="top" align="left" height={32} wrapperStyle={LEGEND_TEXT} formatter={legendText} itemSorter={null} />
        <ReferenceLine yAxisId="name" x={0} stroke={NEUTRAL} />
        <Bar yAxisId="name" name="목표보다 많이 들고 있음" dataKey="over" stackId="gap" fill={OVER} barSize={14} radius={[0, 4, 4, 0]} isAnimationActive={false} />
        <Bar yAxisId="name" name="목표보다 적게 들고 있음" dataKey="under" stackId="gap" fill={UNDER} barSize={14} radius={[4, 0, 0, 4]} isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  )
}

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
        <YAxis type="category" dataKey="label" width={labelWidth(rows.map(r => r.label))} tick={NameTick} axisLine={false} tickLine={false} />
        <Tooltip content={tooltip} cursor={{ stroke: 'var(--color-border)' }} />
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

export function CompositionDonut({
  parts,
  format = won,
  center,
  isPrivate = false,
}: {
  parts: Part[]
  format?: (value: number) => string
  center?: string
  isPrivate?: boolean
}) {
  const total = parts.reduce((sum, part) => sum + part.value, 0)
  const share = (value: number) => `${((value / total) * 100).toFixed(1)}%`
  const named = parts.map(part => ({ ...part, label: `${part.name} ${share(part.value)}` }))

  const tooltip = ({ active, payload }: Hovered<(typeof named)[number]>) => {
    const part = payload?.[0]?.payload
    if (!active || !part) return null
    return <TooltipCard title={part.name} rows={[isPrivate ? share(part.value) : `${format(part.value)} (${share(part.value)})`]} />
  }

  return (
    <ResponsiveContainer width="100%" height={200}>
      <PieChart>
        <Tooltip content={tooltip} />
        <Legend layout="vertical" verticalAlign="middle" align="right" wrapperStyle={LEGEND_TEXT} formatter={legendText} itemSorter={null} />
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
          <Label value={isPrivate ? '비율' : (center ?? format(total))} position="center" fill="var(--color-text-primary)" fontSize="var(--font-size-base)" />
        </Pie>
      </PieChart>
    </ResponsiveContainer>
  )
}

const manwon = (value: number) => `${Math.round(value / 10_000).toLocaleString('ko-KR')}만`

const returnOf = (amount: number, invested: number) => (invested > 0 ? (amount / invested - 1) * 100 : null)
const percentOrDash = (value: number | null) => (value === null ? '-' : signedPercent(value))

export function PerformanceChart({ rows, rateLabel, isPrivate = false }: { rows: PerformanceRow[]; rateLabel: string; isPrivate?: boolean }) {
  const data = rows.map(row =>
    isPrivate ? { day: row.day, source: row, value: returnOf(row.value, row.invested), deposit: returnOf(row.deposit, row.invested) } : { ...row, source: row },
  )

  const tooltip = ({ active, payload }: Hovered<(typeof data)[number]>) => {
    const row = payload?.[0]?.payload
    if (!active || !row) return null
    const { value, deposit, invested } = row.source
    const lines = isPrivate
      ? [`실제 수익률 ${percentOrDash(returnOf(value, invested))}`, `${rateLabel} ${percentOrDash(returnOf(deposit, invested))}`]
      : [`실제 평가 ${won(value)}`, `${rateLabel} ${won(deposit)}`, `투입 원금 ${won(invested)}`, `차이 ${won(value - deposit)}`]
    return <TooltipCard title={row.day} rows={lines} />
  }

  return (
    <ResponsiveContainer width="100%" height={280}>
      <LineChart data={data} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
        <CartesianGrid vertical={false} stroke="var(--color-border)" />
        <XAxis dataKey="day" tickFormatter={(day: string) => day.slice(2).replaceAll('-', '.')} tick={AXIS_TICK} axisLine={false} tickLine={false} minTickGap={32} />
        <YAxis tickFormatter={isPrivate ? (value: number) => `${Number(value.toFixed(2))}%` : manwon} tick={AXIS_TICK} axisLine={false} tickLine={false} width={64} domain={['auto', 'auto']} />
        <Tooltip content={tooltip} cursor={{ stroke: 'var(--color-border)' }} />
        <Legend verticalAlign="top" align="left" height={32} wrapperStyle={LEGEND_TEXT} formatter={legendText} itemSorter={null} />
        <Line name={isPrivate ? '실제 수익률' : '실제 평가금액'} dataKey="value" stroke={CATEGORICAL[0]} strokeWidth={2} dot={false} activeDot={{ r: 4 }} isAnimationActive={false} />
        <Line name={rateLabel} dataKey="deposit" stroke={CATEGORICAL[1]} strokeWidth={2} dot={false} activeDot={{ r: 4 }} isAnimationActive={false} />
        {isPrivate ? (
          <ReferenceLine y={0} stroke={NEUTRAL} strokeDasharray="4 4" />
        ) : (
          <Line name="투입 원금" dataKey="invested" type="stepAfter" stroke={NEUTRAL} strokeWidth={2} strokeDasharray="4 4" dot={false} isAnimationActive={false} />
        )}
      </LineChart>
    </ResponsiveContainer>
  )
}

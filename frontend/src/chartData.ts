import { dataVars } from '@astryxdesign/core/theme/dataTokens.stylex'
import type { Schemas } from './api'

type WeightLine = Schemas['WeightLine']

// 다크 모드의 카드 배경에서 보라만 대비가 3:1에 못 미친다(2.6:1)
const PURPLE = `light-dark(${dataVars['--color-data-categorical-purple']}, ${dataVars['--color-data-purple-3']})`

export const CATEGORICAL = [
  dataVars['--color-data-categorical-blue'],
  dataVars['--color-data-categorical-orange'],
  PURPLE,
  dataVars['--color-data-categorical-green'],
  dataVars['--color-data-categorical-pink'],
  dataVars['--color-data-categorical-cyan'],
]
export const NEUTRAL = dataVars['--color-data-neutral']
export const OVER = dataVars['--color-data-categorical-orange']
export const UNDER = dataVars['--color-data-categorical-blue']
export const label = (line: { stock_code: string; name: string }) =>
  line.name === line.stock_code ? line.stock_code : `${line.name} (${line.stock_code})`

export const percent = (weight: number) => `${(weight / 100).toFixed(1)}%`

export type WeightRow = { key: string; label: string; now: number; after?: number; target: number; value?: number }

export const weightRows = (lines: WeightLine[]): WeightRow[] =>
  lines.map(line => ({ key: line.stock_code, label: line.name, now: line.weight, target: line.target_weight, value: line.value }))

export type Part = { key: string; name: string; value: number; color: string }

export function compositionParts(lines: WeightLine[], cash: number, rp: number): Part[] {
  const held = lines.filter(line => line.value > 0)
  return [
    ...held.map((line, index) => ({
      key: line.stock_code,
      name: line.name,
      value: line.value,
      color: CATEGORICAL[index % CATEGORICAL.length],
    })),
    ...(rp > 0 ? [{ key: 'rp', name: 'RP', value: rp, color: CATEGORICAL[held.length % CATEGORICAL.length] }] : []),
    ...(cash > 0 ? [{ key: 'cash', name: '현금', value: cash, color: NEUTRAL }] : []),
  ]
}


// 이자소득세 14%와 지방소득세 1.4%
export const INTEREST_TAX = 0.154
const DAY_MS = 86_400_000

export type PerformanceRow = { day: string; value: number; invested: number; deposit: number }

export function performanceRows(performance: Schemas['Performance'], ratePercent: number, isAfterTax: boolean): PerformanceRow[] {
  const keep = isAfterTax ? 1 - INTEREST_TAX : 1
  const grown = (amount: number, from: string, to: string) => {
    const years = (Date.parse(to) - Date.parse(from)) / DAY_MS / 365
    return amount * (1 + ((1 + ratePercent / 100) ** years - 1) * keep)
  }
  return performance.points.map(point => ({
    ...point,
    deposit: Math.round(performance.flows.filter(flow => flow.day <= point.day).reduce((sum, flow) => sum + grown(flow.amount, flow.day, point.day), 0)),
  }))
}

import createClient from 'openapi-fetch'
import { useEffect, useRef, useState } from 'react'
import type { components, paths } from './schema'

export type Schemas = components['schemas']
export type Info = Schemas['Info']
export type OrderView = Schemas['OrderView']
export type RebalanceMode = Schemas['RebalanceMode']

export const api = createClient<paths>()

type Reply = { data?: unknown; error?: unknown; response: Response }

export async function call<R extends Reply>(request: Promise<R>): Promise<NonNullable<R['data']>> {
  let reply: R
  try {
    reply = await request
  } catch {
    throw new Error('서버에 연결하지 못했습니다. uv run poe ui로 서버가 켜져 있는지 확인해 주세요')
  }
  if (reply.data !== undefined) return reply.data as NonNullable<R['data']>
  throw new Error(messageOf(reply.error, reply.response.status))
}

function messageOf(error: unknown, status: number): string {
  if (typeof error === 'object' && error !== null && 'detail' in error) {
    if (typeof error.detail === 'string') return error.detail
  }
  return status === 422 ? '입력 값이 잘못되었습니다' : `요청 실패 (${status})`
}

export function useAction() {
  const [error, setError] = useState<string | null>(null)
  const [running, setRunning] = useState<string | null>(null)

  async function run<T>(name: string, task: () => Promise<T>): Promise<T | undefined> {
    setRunning(name)
    setError(null)
    try {
      return await task()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught))
      return undefined
    } finally {
      setRunning(null)
    }
  }

  return { error, running, run }
}

export const newRequestKey = () => crypto.randomUUID()

export const won = (value: number) => `${value.toLocaleString('ko-KR')}원`

export const signedWon = (value: number) => `${value > 0 ? '+' : ''}${won(value)}`

export const rateOf = (profit: number, base: number) => Math.round((profit / base) * 10_000) / 100 + 0

export function signedRate(profit: number, base: number) {
  const rate = rateOf(profit, base)
  return `${rate > 0 ? '+' : ''}${rate.toFixed(2)}%`
}

export function totalProfit(items: { value: number; purchase_amount?: number | null }[]) {
  const known = items.filter(i => i.purchase_amount)
  const purchase = known.reduce((sum, i) => sum + (i.purchase_amount ?? 0), 0)
  return purchase ? { purchase, profit: known.reduce((sum, i) => sum + i.value, 0) - purchase } : null
}

export const shares = (value: number) => `${value.toLocaleString('ko-KR')}주`

export function useOnMount(task: () => unknown) {
  const first = useRef(task)
  useEffect(() => {
    void first.current()
  }, [])
}

export type ModeAmount = { mode: RebalanceMode; amount: number }

export const DEFAULT_MODE_AMOUNT: ModeAmount = { mode: 'buy', amount: 0 }

export function requestAmount({ mode, amount }: ModeAmount): number | null {
  return mode === 'sell' && amount === 0 ? null : amount
}

const STOCK_CODE = /^[0-9A-Z]{6}$/

export function useStockNames(codes: string[]): Record<string, string> {
  const key = [...new Set(codes.filter(code => STOCK_CODE.test(code)))].sort().join(',')
  const [names, setNames] = useState<Record<string, string>>({})
  useEffect(() => {
    if (!key) return
    let live = true
    void api.GET('/api/stock-names', { params: { query: { codes: key.split(',') } } }).then(({ data }) => {
      if (live && data) setNames(known => ({ ...known, ...data }))
    })
    return () => {
      live = false
    }
  }, [key])
  return names
}

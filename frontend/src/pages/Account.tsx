import { Button } from '@astryxdesign/core/Button'
import { HStack } from '@astryxdesign/core/HStack'
import { Text } from '@astryxdesign/core/Text'
import { useState, type ReactNode } from 'react'
import { api, call, newRequestKey, shares, signedRate, signedWon, useAction, useOnMount, useStockNames, won, type OrderView, type Schemas } from '../api'
import { percent } from '../chartData'
import { ErrorBanner, Figures, Gain, Note, OrderResults, Page, Section } from '../parts'
import { FitTable } from '../table'
import { TradeDialog, type TradeTarget } from './Trade'

type Summary = Schemas['AccountSummary']
type Row = {
  stock_code: string
  name: string
  target: number | null
  quantity: number
  sellable_quantity: number
  price: number | null
  value: number
  purchase_amount: number | null
}
type SellLine = Schemas['SellLine']

const NOT_HELD = '-'
const fetchedText = (summary: Summary) => new Date(summary.fetched_at).toLocaleString('ko-KR', { dateStyle: 'short', timeStyle: 'short' })
const profitOf = (r: Row) => (r.purchase_amount ? r.value - r.purchase_amount : null)
const profitLabel = (r: Row) => (r.purchase_amount ? signedWon(r.value - r.purchase_amount) : NOT_HELD)
const rateLabel = (r: Row) => (r.purchase_amount ? signedRate(r.value - r.purchase_amount, r.purchase_amount) : NOT_HELD)

function rowsOf(summary: Summary, targets: Schemas['TargetWeight'][], names: Record<string, string>): Row[] {
  const weights = new Map(targets.map(t => [t.stock_code, t.weight]))
  const held: Row[] = summary.holdings.map(h => ({
    ...h,
    name: names[h.stock_code] ?? h.name,
    target: weights.get(h.stock_code) ?? null,
    purchase_amount: h.purchase_amount ?? null,
  }))
  const heldCodes = new Set(held.map(r => r.stock_code))
  const missing: Row[] = targets
    .filter(t => !heldCodes.has(t.stock_code))
    .map(t => ({ stock_code: t.stock_code, name: names[t.stock_code] ?? t.stock_code, target: t.weight, quantity: 0, sellable_quantity: 0, price: null, value: 0, purchase_amount: null }))
  return [...held, ...missing]
}

function totals(rows: Row[]): [string, ReactNode][] {
  const known = rows.filter(r => r.purchase_amount)
  const purchase = known.reduce((sum, r) => sum + (r.purchase_amount ?? 0), 0)
  if (!purchase) return []
  const profit = known.reduce((sum, r) => sum + r.value, 0) - purchase
  return [
    ['매입금액', won(purchase)],
    ['평가손익', <Gain key="profit" value={profit} label={`${signedWon(profit)} (${signedRate(profit, purchase)})`} />],
  ]
}

function GainCell({ row, label }: { row: Row; label: (r: Row) => string }) {
  const profit = profitOf(row)
  return profit === null ? NOT_HELD : <Gain value={profit} label={label(row)} />
}

export function Account() {
  const { error, running, run } = useAction()
  const [summary, setSummary] = useState<Summary | null>(null)
  const [targets, setTargets] = useState<Schemas['TargetWeight'][]>([])
  const [trade, setTrade] = useState<TradeTarget | null>(null)

  useOnMount(async () => {
    const reply = await run('load', () => Promise.all([call(api.GET('/api/account')), call(api.GET('/api/targets'))]))
    if (reply) {
      setSummary(reply[0])
      setTargets(reply[1])
    }
  })

  async function refresh() {
    const reply = await run('refresh', () => call(api.POST('/api/account/refresh')))
    if (reply) setSummary(reply)
  }

  const names = useStockNames([...(summary?.holdings.map(h => h.stock_code) ?? []), ...targets.map(t => t.stock_code)])
  const rows = summary ? rowsOf(summary, targets, names) : []
  const title = (r: Row) => (r.name === r.stock_code ? r.stock_code : `${r.name} (${r.stock_code})`)
  const columns = [
    { key: 'stock_code', header: '종목' },
    { key: 'name', header: '이름' },
    { key: 'target', header: '목표', align: 'end' as const, renderCell: (r: Row) => (r.target === null ? NOT_HELD : percent(r.target)) },
    { key: 'quantity', header: '보유 수량', align: 'end' as const, renderCell: (r: Row) => shares(r.quantity) },
    { key: 'sellable_quantity', header: '매도가능수량', align: 'end' as const, renderCell: (r: Row) => shares(r.sellable_quantity) },
    { key: 'price', header: '현재가', align: 'end' as const, renderCell: (r: Row) => (r.price === null ? NOT_HELD : won(r.price)) },
    { key: 'value', header: '평가금액', align: 'end' as const, renderCell: (r: Row) => won(r.value) },
    { key: 'purchase_amount', header: '매입금액', align: 'end' as const, renderCell: (r: Row) => (r.purchase_amount ? won(r.purchase_amount) : NOT_HELD) },
    { key: 'profit', header: '평가손익', align: 'end' as const, fit: profitLabel, fitAs: 'token' as const, renderCell: (r: Row) => <GainCell row={r} label={profitLabel} /> },
    { key: 'rate', header: '수익률', align: 'end' as const, fit: rateLabel, fitAs: 'token' as const, renderCell: (r: Row) => <GainCell row={r} label={rateLabel} /> },
    {
      key: 'actions',
      header: '',
      fit: () => ['매수', '매도'],
      fitAs: 'button' as const,
      renderCell: (r: Row) => (
        <HStack gap={1}>
          <Button label={`${r.stock_code} 매수`} size="sm" onClick={() => setTrade({ side: 'buy', stockCode: r.stock_code, title: title(r) })}>
            매수
          </Button>
          <Button label={`${r.stock_code} 매도`} size="sm" isDisabled={r.sellable_quantity < 1} onClick={() => setTrade({ side: 'sell', stockCode: r.stock_code, title: title(r) })}>
            매도
          </Button>
        </HStack>
      ),
    },
  ]

  return (
    <Page title="잔고">
      <HStack gap={3} vAlign="center">
        {summary && <Text color="secondary">마지막 조회: {fetchedText(summary)}</Text>}
        <Button label="새로 조회" variant="primary" isLoading={running === 'refresh'} onClick={refresh} />
      </HStack>
      <ErrorBanner message={error} />
      {summary && (
        <>
          <Figures
            items={[
              ['예수금(D+2)', won(summary.cash)],
              ['주문가능금액', won(summary.orderable_cash)],
              ['총평가금액', won(summary.total_value)],
              ['RP 평가금액', won(summary.rp_value)],
              ...totals(rows),
            ]}
          />
          {rows.length ? <FitTable data={rows} columns={columns} idKey="stock_code" /> : <Text>보유 종목도 목표 종목도 없습니다.</Text>}
          <SellAll onOrdered={refresh} />
        </>
      )}
      <TradeDialog target={trade} onClose={() => setTrade(null)} onOrdered={refresh} />
    </Page>
  )
}

const SELL_COLUMNS = [
  { key: 'stock_code', header: '종목' },
  { key: 'name', header: '이름' },
  { key: 'held_quantity', header: '보유 수량', align: 'end' as const, renderCell: (l: SellLine) => shares(l.held_quantity) },
  { key: 'sellable_quantity', header: '매도가능수량', align: 'end' as const, renderCell: (l: SellLine) => shares(l.sellable_quantity) },
  { key: 'price', header: '현재가', align: 'end' as const, renderCell: (l: SellLine) => won(l.price) },
  { key: 'quantity', header: '매도 수량', align: 'end' as const, renderCell: (l: SellLine) => shares(l.quantity) },
  { key: 'estimated_amount', header: '예상 매도 금액', align: 'end' as const, renderCell: (l: SellLine) => won(l.estimated_amount) },
]

function SellAll({ onOrdered }: { onOrdered: () => void }) {
  const { error, running, run } = useAction()
  const [plan, setPlan] = useState<{ plan: Schemas['SellPlan']; key: string } | null>(null)
  const [orders, setOrders] = useState<OrderView[]>([])

  async function load() {
    setPlan(null)
    setOrders([])
    const reply = await run('plan', () => call(api.GET('/api/sell/all')))
    if (reply) setPlan({ plan: reply, key: newRequestKey() })
  }

  async function order() {
    if (!plan) return
    const body = { confirmation: plan.plan.confirmation, request_key: plan.key }
    const reply = await run('order', () => call(api.POST('/api/sell/all', { body })))
    if (reply) {
      setPlan(null)
      setOrders(reply)
      onOrdered()
    }
  }

  return (
    <Section title="전량 매도">
      <HStack>
        <Button label="전량 매도 목록 보기" isLoading={running === 'plan'} onClick={load} />
      </HStack>
      <ErrorBanner message={error} />
      {plan &&
        (plan.plan.lines.length ? (
          <>
            <FitTable data={plan.plan.lines} columns={SELL_COLUMNS} idKey="stock_code" />
            <Note>확인하면 잔고를 다시 조회해 목록이 그대로일 때만 시장가로 매도합니다.</Note>
            <HStack>
              <Button label="목록대로 전량 매도" variant="primary" isLoading={running === 'order'} onClick={order} />
            </HStack>
          </>
        ) : (
          <Text>팔 종목이 없습니다.</Text>
        ))}
      <OrderResults orders={orders} />
    </Section>
  )
}

import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { Card } from '@astryxdesign/core/Card'
import { HStack } from '@astryxdesign/core/HStack'
import { Text } from '@astryxdesign/core/Text'
import { useState } from 'react'
import { DEFAULT_MODE_AMOUNT, api, call, stockText, requestAmount, newRequestKey, shares, useAction, won, type Info, type OrderView, type Schemas } from '../api'
import { WeightChart } from '../charts'
import { FormCard, ErrorBanner, Figures, ModeAmountFields, Note, OrderResults, Page, Stock } from '../parts'
import { FitTable } from '../table'

type RebalanceLine = Schemas['RebalanceLine']

const fetchPlan = (body: Schemas['RebalanceRequest']) => call(api.POST('/api/rebalance/plan', { body }))

type Plan = Awaited<ReturnType<typeof fetchPlan>>

const percent = (weight: number) => `${(weight / 100).toFixed(2)}%`

const COLUMNS = [
  { key: 'stock_code', header: '종목', fit: (l: RebalanceLine) => stockText(l.stock_code, l.name), renderCell: (l: RebalanceLine) => <Stock code={l.stock_code} name={l.name} /> },
  { key: 'price', header: '현재가', align: 'end' as const, renderCell: (l: RebalanceLine) => won(l.price) },
  { key: 'held_quantity', header: '보유 수량', align: 'end' as const, renderCell: (l: RebalanceLine) => shares(l.held_quantity) },
  { key: 'sellable_quantity', header: '매도가능수량', align: 'end' as const, renderCell: (l: RebalanceLine) => shares(l.sellable_quantity) },
  { key: 'sell_quantity', header: '매도 수량', align: 'end' as const, renderCell: (l: RebalanceLine) => shares(l.sell_quantity) },
  { key: 'buy_quantity', header: '매수 수량', align: 'end' as const, renderCell: (l: RebalanceLine) => shares(l.buy_quantity) },
  { key: 'weight_before', header: '지금 비중', align: 'end' as const, renderCell: (l: RebalanceLine) => percent(l.weight_before) },
  { key: 'weight_after', header: '주문 뒤 비중', align: 'end' as const, renderCell: (l: RebalanceLine) => percent(l.weight_after) },
  { key: 'target_weight', header: '목표 비중', align: 'end' as const, renderCell: (l: RebalanceLine) => percent(l.target_weight) },
]

export function Rebalance({ info }: { info: Info }) {
  const { error, running, run } = useAction()
  const [input, setInput] = useState(DEFAULT_MODE_AMOUNT)
  const [plan, setPlan] = useState<{ plan: Plan; key: string } | null>(null)
  const [result, setResult] = useState<{ orders: OrderView[]; note: string } | null>(null)
  const [notified, setNotified] = useState(false)

  const body = () => ({ mode: input.mode, amount: requestAmount(input) })
  const modeLabel = (mode: string) => info.rebalance_modes.find(m => m.value === mode)?.label ?? mode

  async function load() {
    setPlan(null)
    setResult(null)
    setNotified(false)
    const reply = await run('plan', () => fetchPlan(body()))
    if (reply) setPlan({ plan: reply, key: newRequestKey() })
  }

  async function notify() {
    setNotified(false)
    const reply = await run('notify', () => call(api.POST('/api/rebalance/notify', { body: body() })))
    setNotified(reply !== undefined)
  }

  async function order() {
    if (!plan) return
    const p = plan.plan
    const placed = { mode: p.mode, amount: p.amount, confirmation: p.confirmation, request_key: plan.key }
    const reply = await run('order', () => call(api.POST('/api/rebalance', { body: placed })))
    if (reply) {
      setPlan(null)
      setResult({ orders: reply.orders, note: reply.note })
    }
  }

  const trades = plan && (plan.plan.sell_amount || plan.plan.buy_amount)
  return (
    <Page title="리밸런싱">
      <FormCard>
        <ModeAmountFields info={info} value={input} onChange={setInput} />
        <HStack gap={2}>
          <Button label="리밸런싱 목록 보기" isLoading={running === 'plan'} onClick={load} />
          <Button label="계획 알림 보내기" isLoading={running === 'notify'} onClick={notify} />
        </HStack>
      </FormCard>
      <ErrorBanner message={error} />
      {notified && <Banner status="success" title="계획 알림을 보냈습니다." />}
      {plan && (
        <>
          <Card>
            <WeightChart
              rows={plan.plan.lines.map(l => ({
                key: l.stock_code,
                label: l.name,
                now: l.weight_before,
                after: l.weight_after,
                target: l.target_weight,
              }))}
            />
          </Card>
          <FitTable data={plan.plan.lines} columns={COLUMNS} idKey="stock_code" density="compact" />
          <Figures
            items={[
              ['예상 매도 금액', won(plan.plan.sell_amount)],
              ['예상 매수 금액', won(plan.plan.buy_amount)],
            ]}
          />
          {trades ? (
            <>
              <Note>
                확인하면 잔고를 다시 조회해 목록이 그대로일 때만 시장가로 주문합니다.
                {plan.plan.mode === 'both' &&
                  ` 매도가 모두 체결되면(최대 ${info.fill_wait_minutes}분 대기) 그때 잔고와 판 돈으로 매수 수량을 다시 계산합니다.`}
              </Note>
              <HStack>
                <Button
                  label={`목록대로 ${modeLabel(plan.plan.mode)} 리밸런싱`}
                  variant="primary"
                  isLoading={running === 'order'}
                  onClick={order}
                />
              </HStack>
            </>
          ) : (
            <Text>사거나 팔 종목이 없습니다.</Text>
          )}
        </>
      )}
      {result && (
        <>
          <OrderResults orders={result.orders} />
          {result.note && <Banner status="warning" title={result.note} />}
        </>
      )}
    </Page>
  )
}

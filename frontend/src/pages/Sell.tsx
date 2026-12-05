import { Button } from '@astryxdesign/core/Button'
import { HStack } from '@astryxdesign/core/HStack'
import { NumberInput } from '@astryxdesign/core/NumberInput'
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl'
import { Table } from '@astryxdesign/core/Table'
import { Text } from '@astryxdesign/core/Text'
import { TextInput } from '@astryxdesign/core/TextInput'
import { useState } from 'react'
import { api, call, newRequestKey, shares, useAction, won, type OrderView, type Schemas } from '../api'
import { ErrorBanner, Figures, Note, OrderResults, Page } from '../parts'

type SellLine = Schemas['SellLine']

const COLUMNS = [
  { key: 'stock_code', header: '종목' },
  { key: 'name', header: '이름' },
  { key: 'held_quantity', header: '보유 수량', align: 'end' as const, renderCell: (l: SellLine) => shares(l.held_quantity) },
  { key: 'sellable_quantity', header: '매도가능수량', align: 'end' as const, renderCell: (l: SellLine) => shares(l.sellable_quantity) },
  { key: 'price', header: '현재가', align: 'end' as const, renderCell: (l: SellLine) => won(l.price) },
  { key: 'quantity', header: '매도 수량', align: 'end' as const, renderCell: (l: SellLine) => shares(l.quantity) },
  { key: 'estimated_amount', header: '예상 매도 금액', align: 'end' as const, renderCell: (l: SellLine) => won(l.estimated_amount) },
]

export function Sell() {
  const [tab, setTab] = useState('one')
  return (
    <Page title="매도">
      <SegmentedControl label="매도 방식" value={tab} onChange={setTab}>
        <SegmentedControlItem value="one" label="종목 지정" />
        <SegmentedControlItem value="all" label="전량" />
      </SegmentedControl>
      {tab === 'one' ? <SellOne /> : <SellAll />}
    </Page>
  )
}

function SellOne() {
  const { error, running, run } = useAction()
  const [stockCode, setStockCode] = useState('069500')
  const [byQuantity, setByQuantity] = useState(true)
  const [value, setValue] = useState(1)
  const [quote, setQuote] = useState<{ quote: Schemas['SellQuote']; key: string } | null>(null)
  const [orders, setOrders] = useState<OrderView[]>([])

  async function preview() {
    setQuote(null)
    setOrders([])
    const body = byQuantity ? { stock_code: stockCode, quantity: value } : { stock_code: stockCode, amount: value }
    const reply = await run('quote', () => call(api.POST('/api/sell/quote', { body })))
    if (reply) setQuote({ quote: reply, key: newRequestKey() })
  }

  async function order() {
    if (!quote) return
    const q = quote.quote
    const body =
      q.requested_amount === null
        ? { stock_code: q.stock_code, quantity: q.quantity, request_key: quote.key }
        : { stock_code: q.stock_code, amount: q.requested_amount, request_key: quote.key }
    const reply = await run('order', () => call(api.POST('/api/sell', { body })))
    if (reply) {
      setQuote(null)
      setOrders([reply])
    }
  }

  return (
    <>
      <HStack gap={3} vAlign="end" wrap="wrap">
        <TextInput label="매도 종목코드" value={stockCode} onChange={setStockCode} />
        <SegmentedControl label="입력 방식" value={byQuantity ? 'quantity' : 'amount'} onChange={v => setByQuantity(v === 'quantity')}>
          <SegmentedControlItem value="quantity" label="수량" />
          <SegmentedControlItem value="amount" label="금액" />
        </SegmentedControl>
        <NumberInput label={byQuantity ? '수량(주)' : '금액(원)'} value={value} min={0} onChange={setValue} />
        <Button label="매도 미리보기" isLoading={running === 'quote'} onClick={preview} />
      </HStack>
      <ErrorBanner message={error} />
      {quote && (
        <>
          <Figures
            items={[
              ['현재가', won(quote.quote.price)],
              ['매도 수량', `${shares(quote.quote.quantity)} / 가능 ${shares(quote.quote.sellable_quantity)}`],
              ['예상 매도 금액', won(quote.quote.estimated_amount)],
            ]}
          />
          <HStack>
            <Button
              label={`${quote.quote.stock_code} 매도 주문`}
              variant="primary"
              isLoading={running === 'order'}
              onClick={order}
            />
          </HStack>
        </>
      )}
      <OrderResults orders={orders} />
    </>
  )
}

function SellAll() {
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
    }
  }

  return (
    <>
      <HStack>
        <Button label="전량 매도 목록 보기" isLoading={running === 'plan'} onClick={load} />
      </HStack>
      <ErrorBanner message={error} />
      {plan &&
        (plan.plan.lines.length ? (
          <>
            <Table data={plan.plan.lines} columns={COLUMNS} idKey="stock_code" />
            <Note>확인하면 잔고를 다시 조회해 목록이 그대로일 때만 시장가로 매도합니다.</Note>
            <HStack>
              <Button label="목록대로 전량 매도" variant="primary" isLoading={running === 'order'} onClick={order} />
            </HStack>
          </>
        ) : (
          <Text>팔 종목이 없습니다.</Text>
        ))}
      <OrderResults orders={orders} />
    </>
  )
}

import { Button } from '@astryxdesign/core/Button'
import { Dialog, DialogHeader } from '@astryxdesign/core/Dialog'
import { HStack } from '@astryxdesign/core/HStack'
import { Layout, LayoutContent } from '@astryxdesign/core/Layout'
import { NumberInput } from '@astryxdesign/core/NumberInput'
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl'
import { VStack } from '@astryxdesign/core/VStack'
import { useState } from 'react'
import { api, call, newRequestKey, shares, useAction, won, type OrderView, type Schemas } from '../api'
import { AmountInput, ErrorBanner, Figures, Note, OrderResults } from '../parts'

export type TradeTarget = { side: 'buy' | 'sell'; stockCode: string; title: string }

export function TradeDialog({ target, onClose, onOrdered }: { target: TradeTarget | null; onClose: () => void; onOrdered: () => void }) {
  return (
    <Dialog isOpen={target !== null} onOpenChange={isOpen => !isOpen && onClose()} width={480} purpose="form">
      {target && (
        <Layout
          header={<DialogHeader title={`${target.title} ${target.side === 'buy' ? '매수' : '매도'}`} onOpenChange={onClose} />}
          content={
            <LayoutContent>
              {target.side === 'buy' ? (
                <BuyForm stockCode={target.stockCode} onOrdered={onOrdered} />
              ) : (
                <SellForm stockCode={target.stockCode} onOrdered={onOrdered} />
              )}
            </LayoutContent>
          }
        />
      )}
    </Dialog>
  )
}

function BuyForm({ stockCode, onOrdered }: { stockCode: string; onOrdered: () => void }) {
  const { error, running, run } = useAction()
  const [amount, setAmount] = useState(100_000)
  const [quote, setQuote] = useState<{ quote: Schemas['Quote']; key: string } | null>(null)
  const [orders, setOrders] = useState<OrderView[]>([])

  async function askQuote() {
    setQuote(null)
    setOrders([])
    const reply = await run('quote', () => call(api.POST('/api/buy/quote', { body: { stock_code: stockCode, amount } })))
    if (reply) setQuote({ quote: reply, key: newRequestKey() })
  }

  async function order() {
    if (!quote) return
    const body = { stock_code: stockCode, amount: quote.quote.amount, request_key: quote.key }
    const reply = await run('order', () => call(api.POST('/api/buy', { body })))
    if (reply) {
      setQuote(null)
      setOrders([reply])
      onOrdered()
    }
  }

  return (
    <VStack gap={4}>
      <AmountInput label="매수 금액(원)" value={amount} min={0} step={10_000} onChange={setAmount} />
      <HStack>
        <Button label="시세 조회" isLoading={running === 'quote'} onClick={askQuote} />
      </HStack>
      <ErrorBanner message={error} />
      {quote && (
        <>
          <Figures
            items={[
              ['현재가', won(quote.quote.price)],
              ['매수 수량', shares(quote.quote.quantity)],
              ['예상 주문 금액', won(quote.quote.estimated_cost)],
              ['남는 금액', won(quote.quote.leftover)],
            ]}
          />
          <Note>주문 직전에 시세를 다시 조회해 수량을 다시 계산하고 시장가로 냅니다. 체결가가 조회가보다 높으면 입력 금액을 조금 넘을 수 있습니다.</Note>
          <HStack>
            <Button label={`${stockCode} 매수 주문`} variant="primary" isDisabled={quote.quote.quantity < 1} isLoading={running === 'order'} onClick={order} />
          </HStack>
        </>
      )}
      <OrderResults orders={orders} />
    </VStack>
  )
}

function SellForm({ stockCode, onOrdered }: { stockCode: string; onOrdered: () => void }) {
  const { error, running, run } = useAction()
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
        ? { stock_code: stockCode, quantity: q.quantity, request_key: quote.key }
        : { stock_code: stockCode, amount: q.requested_amount, request_key: quote.key }
    const reply = await run('order', () => call(api.POST('/api/sell', { body })))
    if (reply) {
      setQuote(null)
      setOrders([reply])
      onOrdered()
    }
  }

  return (
    <VStack gap={4}>
      <SegmentedControl label="입력 방식" value={byQuantity ? 'quantity' : 'amount'} onChange={v => setByQuantity(v === 'quantity')}>
        <SegmentedControlItem value="quantity" label="수량" />
        <SegmentedControlItem value="amount" label="금액" />
      </SegmentedControl>
      {byQuantity ? (
        <NumberInput label="수량(주)" value={value} min={0} isIntegerOnly onChange={setValue} />
      ) : (
        <AmountInput label="금액(원)" value={value} min={0} step={10_000} onChange={setValue} />
      )}
      <HStack>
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
            <Button label={`${stockCode} 매도 주문`} variant="primary" isLoading={running === 'order'} onClick={order} />
          </HStack>
        </>
      )}
      <OrderResults orders={orders} />
    </VStack>
  )
}

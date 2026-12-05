import { Button } from '@astryxdesign/core/Button'
import { HStack } from '@astryxdesign/core/HStack'
import { NumberInput } from '@astryxdesign/core/NumberInput'
import { TextInput } from '@astryxdesign/core/TextInput'
import { useState } from 'react'
import { api, call, newRequestKey, shares, useAction, won, type OrderView, type Schemas } from '../api'
import { ErrorBanner, Figures, Note, OrderResults, Page } from '../parts'

export function Buy() {
  const { error, running, run } = useAction()
  const [stockCode, setStockCode] = useState('069500')
  const [amount, setAmount] = useState(100_000)
  const [quote, setQuote] = useState<{ quote: Schemas['Quote']; key: string } | null>(null)
  const [orders, setOrders] = useState<OrderView[]>([])

  async function askQuote() {
    setQuote(null)
    setOrders([])
    const body = { stock_code: stockCode, amount }
    const reply = await run('quote', () => call(api.POST('/api/buy/quote', { body })))
    if (reply) setQuote({ quote: reply, key: newRequestKey() })
  }

  async function order() {
    if (!quote) return
    const body = { stock_code: quote.quote.stock_code, amount: quote.quote.amount, request_key: quote.key }
    const reply = await run('order', () => call(api.POST('/api/buy', { body })))
    if (reply) {
      setQuote(null)
      setOrders([reply])
    }
  }

  return (
    <Page title="매수">
      <HStack gap={3} vAlign="end" wrap="wrap">
        <TextInput label="ETF 종목코드" value={stockCode} onChange={setStockCode} />
        <NumberInput label="매수 금액(원)" value={amount} min={0} step={10_000} onChange={setAmount} />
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
          <Note>
            주문 직전에 시세를 다시 조회해 수량을 다시 계산하고 시장가로 냅니다. 체결가가 조회가보다
            높으면 입력 금액을 조금 넘을 수 있습니다.
          </Note>
          <HStack>
            <Button
              label={`${quote.quote.stock_code} 매수 주문`}
              variant="primary"
              isDisabled={quote.quote.quantity < 1}
              isLoading={running === 'order'}
              onClick={order}
            />
          </HStack>
        </>
      )}
      <OrderResults orders={orders} />
    </Page>
  )
}

import { Button } from '@astryxdesign/core/Button'
import { HStack } from '@astryxdesign/core/HStack'
import { Table } from '@astryxdesign/core/Table'
import { Text } from '@astryxdesign/core/Text'
import { useState } from 'react'
import { api, call, shares, useAction, won, type Schemas } from '../api'
import { ErrorBanner, Figures, Page } from '../parts'

type Holding = Schemas['Holding']

const COLUMNS = [
  { key: 'stock_code', header: '종목' },
  { key: 'name', header: '이름' },
  { key: 'quantity', header: '보유 수량', align: 'end' as const, renderCell: (h: Holding) => shares(h.quantity) },
  { key: 'sellable_quantity', header: '매도가능수량', align: 'end' as const, renderCell: (h: Holding) => shares(h.sellable_quantity) },
  { key: 'price', header: '현재가', align: 'end' as const, renderCell: (h: Holding) => won(h.price) },
  { key: 'value', header: '평가금액', align: 'end' as const, renderCell: (h: Holding) => won(h.value) },
]

export function Account() {
  const { error, running, run } = useAction()
  const [summary, setSummary] = useState<Schemas['AccountSummary'] | null>(null)

  async function load() {
    setSummary(null)
    const reply = await run('load', () => call(api.GET('/api/account')))
    if (reply) setSummary(reply)
  }

  return (
    <Page title="잔고">
      <HStack>
        <Button label="잔고 조회" variant="primary" isLoading={running === 'load'} onClick={load} />
      </HStack>
      <ErrorBanner message={error} />
      {summary && (
        <>
          <Figures
            items={[
              ['예수금(D+2)', won(summary.cash)],
              ['주문가능금액', won(summary.orderable_cash)],
              ['총평가금액', won(summary.total_value)],
            ]}
          />
          {summary.holdings.length ? (
            <Table data={summary.holdings} columns={COLUMNS} idKey="stock_code" />
          ) : (
            <Text>보유 종목이 없습니다.</Text>
          )}
        </>
      )}
    </Page>
  )
}

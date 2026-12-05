import { Button } from '@astryxdesign/core/Button'
import { HStack } from '@astryxdesign/core/HStack'
import { pixel, Table } from '@astryxdesign/core/Table'
import { Text } from '@astryxdesign/core/Text'
import { useToast } from '@astryxdesign/core/Toast'
import { useState } from 'react'
import { api, call, shares, useAction, useOnMount, won, type Info, type OrderView } from '../api'
import { ErrorBanner, Page } from '../parts'

const ACTIONS = [
  { path: '/api/orders/{order_id}/fill', label: '체결 확인', allowed: (o: OrderView) => o.can_check_fill },
  { path: '/api/orders/{order_id}/cancel', label: '미체결 취소', allowed: (o: OrderView) => o.can_cancel },
  { path: '/api/orders/{order_id}/reorder', label: '재주문', allowed: (o: OrderView) => o.can_reorder },
] as const

const amount = (value: number | null) => (value === null ? '' : won(value))

export function Orders({ info }: { info: Info }) {
  const { error, running, run } = useAction()
  const showToast = useToast()
  const [orders, setOrders] = useState<OrderView[] | null>(null)

  async function load() {
    const reply = await run('list', () => call(api.GET('/api/orders')))
    if (reply) setOrders(reply)
  }

  useOnMount(load)

  async function act(order: OrderView, action: (typeof ACTIONS)[number]) {
    const params = { path: { order_id: order.id } }
    const reply = await run(`${action.label}-${order.id}`, () => call(api.POST(action.path, { params })))
    if (reply) {
      showToast({ body: `주문 ${reply.id}번: ${reply.status_label}` })
      await load()
    }
  }

  const columns = [
    { key: 'id', header: '번호' },
    { key: 'created_at', header: '주문 시각', renderCell: (o: OrderView) => o.created_at.slice(0, 19).replace('T', ' ') },
    { key: 'mode', header: '모드', renderCell: (o: OrderView) => info.mode_labels[o.mode] ?? o.mode },
    { key: 'side_label', header: '구분' },
    { key: 'stock_code', header: '종목' },
    { key: 'requested_amount', header: '입력 금액', align: 'end' as const, renderCell: (o: OrderView) => amount(o.requested_amount) },
    { key: 'quoted_price', header: '조회가', align: 'end' as const, renderCell: (o: OrderView) => won(o.quoted_price) },
    { key: 'quantity', header: '주문 수량', align: 'end' as const, renderCell: (o: OrderView) => shares(o.quantity) },
    { key: 'order_no', header: '주문번호', renderCell: (o: OrderView) => o.order_no ?? '' },
    { key: 'status_label', header: '상태' },
    { key: 'filled_quantity', header: '체결 수량', align: 'end' as const, renderCell: (o: OrderView) => shares(o.filled_quantity) },
    { key: 'filled_amount', header: '체결 금액', align: 'end' as const, renderCell: (o: OrderView) => won(o.filled_amount) },
    { key: 'message', header: '메모', renderCell: (o: OrderView) => o.message ?? '' },
    {
      key: 'actions',
      header: '',
      width: pixel(320),
      renderCell: (o: OrderView) => (
        <HStack gap={1}>
          {ACTIONS.filter(a => a.allowed(o)).map(a => (
            <Button
              key={a.label}
              label={`주문 ${o.id}번 ${a.label}`}
              size="sm"
              isLoading={running === `${a.label}-${o.id}`}
              onClick={() => act(o, a)}
            />
          ))}
        </HStack>
      ),
    },
  ]

  return (
    <Page title="주문과 체결">
      <HStack>
        <Button label="새로 고침" isLoading={running === 'list'} onClick={load} />
      </HStack>
      <ErrorBanner message={error} />
      {orders &&
        (orders.length ? (
          <Table data={orders} columns={columns} idKey="id" density="compact" />
        ) : (
          <Text>아직 주문이 없습니다.</Text>
        ))}
    </Page>
  )
}

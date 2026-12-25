import { Button } from '@astryxdesign/core/Button'
import { HStack } from '@astryxdesign/core/HStack'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Text } from '@astryxdesign/core/Text'
import { useToast } from '@astryxdesign/core/Toast'
import { useState } from 'react'
import { api, call, stockText, shares, useAction, useOnMount, useStockNames, won, type OrderView } from '../api'
import { ErrorBanner, Page, Status, Stock } from '../parts'
import { FitTable } from '../table'
import { orderTone } from '../status'

const ACTIONS = [
  { path: '/api/orders/{order_id}/fill', label: '체결 확인', allowed: (o: OrderView) => o.can_check_fill },
  { path: '/api/orders/{order_id}/cancel', label: '미체결 취소', allowed: (o: OrderView) => o.can_cancel },
  { path: '/api/orders/{order_id}/reorder', label: '재주문', allowed: (o: OrderView) => o.can_reorder },
] as const

const MEMO_LINE = 10
const SMALL_BUTTON_HEIGHT = 28

export function Orders() {
  const { error, running, run } = useAction()
  const showToast = useToast()
  const [orders, setOrders] = useState<OrderView[] | null>(null)

  const names = useStockNames(orders?.map(o => o.stock_code) ?? [])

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

  const nameOf = (o: OrderView) => names[o.stock_code] ?? o.stock_code
  const columns = [
    { key: 'id', header: '번호' },
    { key: 'created_at', header: '주문 시각', renderCell: (o: OrderView) => o.created_at.slice(5, 16).replace('T', ' ') },
    { key: 'side_label', header: '구분' },
    { key: 'stock_code', header: '종목', fit: (o: OrderView) => stockText(o.stock_code, nameOf(o)), renderCell: (o: OrderView) => <Stock code={o.stock_code} name={nameOf(o)} /> },
    { key: 'quantity', header: '주문', align: 'end' as const, renderCell: (o: OrderView) => `${shares(o.quantity)} × ${won(o.quoted_price)}` },
    { key: 'status_label', header: '상태', fit: (o: OrderView) => o.status_label, fitAs: 'status' as const, renderCell: (o: OrderView) => <Status tone={orderTone(o.status)} label={o.status_label} /> },
    { key: 'filled_quantity', header: '체결', align: 'end' as const, renderCell: (o: OrderView) => `${shares(o.filled_quantity)} · ${won(o.filled_amount)}` },
    {
      key: 'actions',
      header: '',
      fit: (o: OrderView) => ACTIONS.filter(a => a.allowed(o)).map(a => a.label),
      fitAs: 'button' as const,
      renderCell: (o: OrderView) => (
        <HStack gap={1} minHeight={SMALL_BUTTON_HEIGHT}>
          {ACTIONS.filter(a => a.allowed(o)).map(a => (
            <Button
              key={a.label}
              label={`주문 ${o.id}번 ${a.label}`}
              size="sm"
              isLoading={running === `${a.label}-${o.id}`}
              onClick={() => act(o, a)}
            >
              {a.label}
            </Button>
          ))}
        </HStack>
      ),
    },
    { key: 'order_no', header: '주문번호', renderCell: (o: OrderView) => o.order_no ?? '' },
    { key: 'message', header: '메모', fit: (o: OrderView) => (o.message ?? '').slice(0, MEMO_LINE) },
  ]

  return (
    <Page title="주문과 체결" actions={<Button label="새로 고침" isLoading={running === 'list'} onClick={load} />}>
      <ErrorBanner message={error} />
      {!orders && !error && <Skeleton height={240} />}
      {orders &&
        (orders.length ? (
          <FitTable data={orders} columns={columns} idKey="id" density="compact" />
        ) : (
          <Text>아직 주문이 없습니다.</Text>
        ))}
    </Page>
  )
}

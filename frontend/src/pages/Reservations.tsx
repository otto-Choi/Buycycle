import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { HStack } from '@astryxdesign/core/HStack'
import { DateInput } from '@astryxdesign/core/DateInput'
import { Switch } from '@astryxdesign/core/Switch'
import { Text } from '@astryxdesign/core/Text'
import { useToast } from '@astryxdesign/core/Toast'
import { VStack } from '@astryxdesign/core/VStack'
import type { ISODateString } from '@astryxdesign/core/Calendar'
import { useState } from 'react'
import { DEFAULT_MODE_AMOUNT, api, call, requestAmount, useAction, useOnMount, won, type Info, type Schemas } from '../api'
import { FormCard, ErrorBanner, Lines, ModeAmountFields, Note, Page, Status } from '../parts'
import { FitTable } from '../table'
import { reservationTone } from '../status'

type Reservation = Schemas['ReservationView']
type Resolution = Schemas['Resolution']

const CANCEL_TEXT = '예약 취소'
const actionLabels = (r: Reservation) => [...(r.can_cancel ? [CANCEL_TEXT] : []), ...r.resolutions.map(option => option.label)]

export function Reservations({ info }: { info: Info }) {
  const { error, running, run } = useAction()
  const showToast = useToast()
  const [input, setInput] = useState(DEFAULT_MODE_AMOUNT)
  const [tradeDate, setTradeDate] = useState<ISODateString | undefined>(undefined)
  const [reserved, setReserved] = useState<Schemas['Reserved'] | null>(null)
  const [reservations, setReservations] = useState<Reservation[] | null>(null)
  const [runner, setRunner] = useState<boolean | null>(null)

  async function load() {
    const reply = await run('list', () => Promise.all([call(api.GET('/api/reservations')), call(api.GET('/api/runner'))]))
    if (reply) {
      setReservations(reply[0])
      setRunner(reply[1].enabled)
    }
  }

  async function switchRunner(enabled: boolean) {
    const reply = await run('runner', () => call(api.PUT('/api/runner', { body: { enabled } })))
    if (reply) setRunner(reply.enabled)
  }

  useOnMount(load)

  async function reserve() {
    setReserved(null)
    const body = { mode: input.mode, amount: requestAmount(input), trade_date: tradeDate ?? null }
    const reply = await run('reserve', () => call(api.POST('/api/reservations', { body })))
    if (reply) {
      setReserved(reply)
      await load()
    }
  }

  async function cancel(id: number) {
    const params = { path: { reservation_id: id } }
    const reply = await run(`cancel-${id}`, () => call(api.POST('/api/reservations/{reservation_id}/cancel', { params })))
    if (reply) {
      showToast({ body: `예약 ${reply.id}번: ${reply.status_label}` })
      await load()
    }
  }

  async function resolve(id: number, resolution: Resolution) {
    const params = { path: { reservation_id: id } }
    const body = { resolution }
    const reply = await run(`resolve-${id}-${resolution}`, () =>
      call(api.POST('/api/reservations/{reservation_id}/resolve', { params, body })),
    )
    if (reply) {
      showToast({ body: `예약 ${reply.id}번: ${reply.message ?? reply.status_label}` })
      await load()
    }
  }

  const columns = [
    { key: 'id', header: '번호' },
    { key: 'monthly', header: '구분', renderCell: (r: Reservation) => (r.monthly ? '정기' : '임의') },
    { key: 'trade_date', header: '거래일' },
    { key: 'mode_label', header: '방식' },
    { key: 'amount', header: '금액', align: 'end' as const, renderCell: (r: Reservation) => (r.amount === null ? '' : won(r.amount)) },
    { key: 'status_label', header: '상태', fit: (r: Reservation) => r.status_label, fitAs: 'status' as const, renderCell: (r: Reservation) => <Status tone={reservationTone(r.status)} label={r.status_label} /> },
    { key: 'message', header: '메모', renderCell: (r: Reservation) => r.message ?? '' },
    {
      key: 'actions',
      header: '',
      fit: (r: Reservation) => actionLabels(r).reduce((a, b) => (b.length > a.length ? b : a), ''),
      fitAs: 'button' as const,
      renderCell: (r: Reservation) => (
        <VStack gap={1}>
          {r.can_cancel && (
            <Button
              label={`예약 ${r.id}번 취소`}
              size="sm"
              variant="destructive"
              isLoading={running === `cancel-${r.id}`}
              onClick={() => cancel(r.id)}
            >
              {CANCEL_TEXT}
            </Button>
          )}
          {r.resolutions.map(option => (
            <Button
              key={option.value}
              label={`예약 ${r.id}번 ${option.label}`}
              size="sm"
              isLoading={running === `resolve-${r.id}-${option.value}`}
              onClick={() => resolve(r.id, option.value)}
            >
              {option.label}
            </Button>
          ))}
        </VStack>
      ),
    },
  ]
  const unconfirmed = reservations?.filter(r => r.resolutions.length).map(r => `${r.id}번`) ?? []

  return (
    <Page title="예약 거래">
      <Note>{info.reservation_text} OS 스케줄러가 buycycle run-reservations를 실행해야 합니다.</Note>
      {runner !== null && (
        <Switch
          label="예약 실행기"
          description="끄면 run-reservations가 계획 알림과 주문을 하지 않고, 주문 직전 대기 중이던 예약도 주문하지 않습니다."
          value={runner}
          isLoading={running === 'runner'}
          onChange={switchRunner}
        />
      )}
      <FormCard>
        <ModeAmountFields info={info} value={input} onChange={setInput} />
        <DateInput label="거래일" placeholder="비우면 다음 영업일" format="system_date" value={tradeDate} onChange={setTradeDate} hasClear />
        <HStack>
          <Button label="예약" variant="primary" isLoading={running === 'reserve'} onClick={reserve} />
        </HStack>
      </FormCard>
      <ErrorBanner message={error} />
      {unconfirmed.length > 0 && (
        <Banner
          status="warning"
          title="주문이 나간 뒤 실패한 예약이 있습니다"
          description={`예약 ${unconfirmed.join(', ')}: 주문과 체결에서 결과를 본 뒤 표의 버튼으로 남은 금액을 어떻게 할지 골라 주세요.`}
        />
      )}
      {reserved && (
        <Banner status="success" title={reserved.description}>
          <Lines text={reserved.plan_text} />
        </Banner>
      )}
      {reservations &&
        (reservations.length ? (
          <FitTable data={reservations} columns={columns} idKey="id" />
        ) : (
          <Text>예약이 없습니다.</Text>
        ))}
    </Page>
  )
}

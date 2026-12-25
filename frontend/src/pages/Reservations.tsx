import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { Collapsible } from '@astryxdesign/core/Collapsible'
import { DateInput } from '@astryxdesign/core/DateInput'
import { Grid } from '@astryxdesign/core/Grid'
import { Heading } from '@astryxdesign/core/Heading'
import { HStack } from '@astryxdesign/core/HStack'
import { MetadataList, MetadataListItem } from '@astryxdesign/core/MetadataList'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Switch } from '@astryxdesign/core/Switch'
import { Text } from '@astryxdesign/core/Text'
import { useToast } from '@astryxdesign/core/Toast'
import { VStack } from '@astryxdesign/core/VStack'
import type { ISODateString } from '@astryxdesign/core/Calendar'
import { useState } from 'react'
import { DEFAULT_MODE_AMOUNT, api, call, requestAmount, useAction, useOnMount, won, type Info, type Schemas } from '../api'
import { EDIT_TEXT, EditReservation } from '../editReservation'
import { ErrorBanner, FORM_WIDTH, Lines, ModeAmountFields, Note, Section, Status } from '../parts'
import { isWaiting, reservationTone } from '../status'
import { FitTable } from '../table'
import { Monthly } from './Home'

type Reservation = Schemas['ReservationView']
type Resolution = Schemas['Resolution']
type RunnerStatus = Schemas['RunnerStatus']

const MEMO_LINE = 24
const SMALL_BUTTON_HEIGHT = 28
const CANCEL_TEXT = '예약 취소'
const actionLabels = (r: Reservation) => [...(r.can_cancel ? [CANCEL_TEXT, EDIT_TEXT] : []), ...r.resolutions.map(option => option.label)]
const isActive = (r: Reservation) => isWaiting(r.status) || r.resolutions.length > 0
const byTradeDate = (a: Reservation, b: Reservation) => a.trade_date.localeCompare(b.trade_date)

const COLUMNS = [
  { key: 'id', header: '번호' },
  { key: 'monthly', header: '구분', renderCell: (r: Reservation) => (r.monthly ? '정기' : '임의') },
  { key: 'trade_date', header: '거래일' },
  { key: 'mode_label', header: '방식' },
  { key: 'amount', header: '금액', align: 'end' as const, renderCell: (r: Reservation) => (r.amount === null ? '' : won(r.amount)) },
  { key: 'status_label', header: '상태', fit: (r: Reservation) => r.status_label, fitAs: 'status' as const, renderCell: (r: Reservation) => <Status tone={reservationTone(r.status)} label={r.status_label} /> },
  { key: 'message', header: '메모', fit: (r: Reservation) => (r.message ?? '').slice(0, MEMO_LINE) },
]

export function Reservations({ info }: { info: Info }) {
  const { error, running, run } = useAction()
  const showToast = useToast()
  const [input, setInput] = useState(DEFAULT_MODE_AMOUNT)
  const [tradeDate, setTradeDate] = useState<ISODateString | undefined>(undefined)
  const [reserved, setReserved] = useState<Schemas['Reserved'] | null>(null)
  const [runner, setRunner] = useState<RunnerStatus | null>(null)
  const [reservations, setReservations] = useState<Reservation[]>([])
  const [month, setMonth] = useState('')
  const [editing, setEditing] = useState<Reservation | null>(null)

  async function load() {
    const reply = await run('load', () => Promise.all([call(api.GET('/api/runner')), call(api.GET('/api/reservations'))]))
    if (reply) {
      setRunner(reply[0])
      setReservations(reply[1])
      setMonth(new Date().toLocaleDateString('sv-SE').slice(0, 7))
    }
  }

  useOnMount(load)

  async function switchRunner(enabled: boolean) {
    const reply = await run('runner', () => call(api.PUT('/api/runner', { body: { enabled } })))
    if (reply) setRunner(reply)
  }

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

  const activeColumns = [
    ...COLUMNS,
    {
      key: 'actions',
      header: '',
      align: 'end' as const,
      fit: actionLabels,
      fitAs: 'button' as const,
      renderCell: (r: Reservation) => (
        <HStack gap={1} hAlign="end" minHeight={SMALL_BUTTON_HEIGHT}>
          {r.can_cancel && (
            <>
              <Button label={`예약 ${r.id}번 수정`} size="sm" onClick={() => setEditing(r)}>
                {EDIT_TEXT}
              </Button>
              <Button
                label={`예약 ${r.id}번 취소`}
                size="sm"
                variant="destructive"
                isLoading={running === `cancel-${r.id}`}
                onClick={() => cancel(r.id)}
              >
                {CANCEL_TEXT}
              </Button>
            </>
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
        </HStack>
      ),
    },
  ]
  const active = reservations.filter(isActive).sort(byTradeDate)
  const finished = reservations.filter(r => !isActive(r))
  const unconfirmed = reservations.filter(r => r.resolutions.length).map(r => `${r.id}번`)

  return (
    <VStack gap={6}>
      <HStack hAlign="between" vAlign="center">
        <Heading level={2}>예약 거래</Heading>
        <Button label="새로 고침" isLoading={running === 'load'} onClick={load} />
      </HStack>
      <Note>{info.reservation_text} OS 스케줄러가 buycycle run-reservations를 실행하고, 아래 예약 실행기가 켜져 있어야 진행합니다.</Note>
      <ErrorBanner message={error} />
      {!runner ? (
        !error && <Skeleton height={320} />
      ) : (
        <>
          <Grid columns={{ minWidth: 360, max: 2, repeat: 'fit' }} gap={4}>
            <Section title="실행기">
              <VStack gap={4}>
                <Switch
                  label="예약 실행기"
                  description="끄면 run-reservations가 계획 알림과 주문을 하지 않고, 주문 직전 대기 중이던 예약도 주문하지 않습니다."
                  value={runner.enabled}
                  isLoading={running === 'runner'}
                  onChange={switchRunner}
                />
                <MetadataList>
                  <MetadataListItem label="모드">{info.mode_label}</MetadataListItem>
                  <MetadataListItem label="상태">
                    <Status tone={runner.enabled ? 'success' : 'neutral'} label={runner.enabled ? '켜짐' : '꺼짐'} />
                  </MetadataListItem>
                  <MetadataListItem label="마지막 실행">
                    {runner.last_run_at ? (
                      <Text>{runner.last_run_at.slice(0, 16).replace('T', ' ')}</Text>
                    ) : (
                      <Text color="secondary">기록 없음</Text>
                    )}
                  </MetadataListItem>
                </MetadataList>
                {runner.last_run_at && <Lines text={runner.last_run.join('\n') || '할 일이 없습니다.'} />}
              </VStack>
            </Section>
            <Monthly monthlyAmount={runner.monthly_amount} carryBalance={runner.carry_balance} reservations={reservations} month={month} isLinked={false} />
          </Grid>
          {unconfirmed.length > 0 && (
            <Banner
              status="warning"
              title="주문이 나간 뒤 실패한 예약이 있습니다"
              description={`예약 ${unconfirmed.join(', ')}: 주문과 체결에서 결과를 본 뒤 표의 버튼으로 남은 금액을 어떻게 할지 골라 주세요.`}
            />
          )}
          <Section title="진행 중인 예약">
            <Note>{info.order_time_text}</Note>
            {active.length ? <FitTable data={active} columns={activeColumns} idKey="id" /> : <Text>진행 중인 예약이 없습니다.</Text>}
          </Section>
          <Section title="새 예약">
            <ModeAmountFields info={info} value={input} onChange={setInput} />
            <DateInput label="거래일" placeholder="비우면 다음 영업일" format="system_date" width={FORM_WIDTH} value={tradeDate} onChange={setTradeDate} hasClear />
            <HStack>
              <Button label="예약" variant="primary" isLoading={running === 'reserve'} onClick={reserve} />
            </HStack>
            {reserved && (
              <Banner status="success" title={reserved.description}>
                <Lines text={reserved.plan_text} />
              </Banner>
            )}
          </Section>
          {finished.length > 0 && (
            <Collapsible trigger={`끝난 예약 (${finished.length}건)`} defaultIsOpen={false}>
              <FitTable data={finished} columns={COLUMNS} idKey="id" />
            </Collapsible>
          )}
        </>
      )}
      {editing && (
        <EditReservation
          info={info}
          reservation={editing}
          onDone={saved => {
            setEditing(null)
            if (saved) void load()
          }}
        />
      )}
    </VStack>
  )
}

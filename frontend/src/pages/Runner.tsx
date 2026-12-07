import { Button } from '@astryxdesign/core/Button'
import { Grid } from '@astryxdesign/core/Grid'
import { Heading } from '@astryxdesign/core/Heading'
import { HStack } from '@astryxdesign/core/HStack'
import { MetadataList, MetadataListItem } from '@astryxdesign/core/MetadataList'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Switch } from '@astryxdesign/core/Switch'
import { Text } from '@astryxdesign/core/Text'
import { VStack } from '@astryxdesign/core/VStack'
import { useState } from 'react'
import { api, call, useAction, useOnMount, won, type Info, type Schemas } from '../api'
import { ErrorBanner, Lines, Note, Section, Status } from '../parts'
import { isWaiting, reservationTone } from '../status'
import { FitTable } from '../table'
import { EDIT_TEXT, EditReservation } from '../editReservation'
import { Monthly } from './Home'

type Reservation = Schemas['ReservationView']
type RunnerStatus = Schemas['RunnerStatus']

const COLUMNS = [
  { key: 'id', header: '번호' },
  { key: 'monthly', header: '구분', renderCell: (r: Reservation) => (r.monthly ? '정기' : '임의') },
  { key: 'trade_date', header: '거래일' },
  { key: 'mode_label', header: '방식' },
  { key: 'amount', header: '금액', align: 'end' as const, renderCell: (r: Reservation) => (r.amount === null ? '' : won(r.amount)) },
  { key: 'status_label', header: '상태', fit: (r: Reservation) => r.status_label, fitAs: 'status' as const, renderCell: (r: Reservation) => <Status tone={reservationTone(r.status)} label={r.status_label} /> },
  { key: 'message', header: '메모', renderCell: (r: Reservation) => r.message ?? '' },
]

export function Runner({ info }: { info: Info }) {
  const { error, running, run } = useAction()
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

  const active = reservations
    .filter(r => isWaiting(r.status) || r.resolutions.length > 0)
    .sort((a, b) => a.trade_date.localeCompare(b.trade_date))
  const columns = [
    ...COLUMNS,
    {
      key: 'actions',
      header: '',
      fit: () => EDIT_TEXT,
      fitAs: 'button' as const,
      renderCell: (r: Reservation) =>
        r.can_cancel && (
          <Button label={`예약 ${r.id}번 수정`} size="sm" onClick={() => setEditing(r)}>
            {EDIT_TEXT}
          </Button>
        ),
    },
  ]

  return (
    <VStack gap={6}>
      <HStack hAlign="between" vAlign="center">
        <Heading level={2}>예약 실행기</Heading>
        <Button label="새로 고침" isLoading={running === 'load'} onClick={load} />
      </HStack>
      <Note>{info.reservation_text} OS 스케줄러가 buycycle run-reservations를 실행할 때 진행합니다.</Note>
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
            <Monthly
              monthlyAmount={runner.monthly_amount}
              carryBalance={runner.carry_balance}
              reservations={reservations}
              month={month}
            />
          </Grid>
          <Section title="진행 중인 예약" link={['예약 거래', '#reservations']}>
            {active.length ? (
              <FitTable data={active} columns={columns} idKey="id" />
            ) : (
              <Text>진행 중인 예약이 없습니다.</Text>
            )}
          </Section>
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

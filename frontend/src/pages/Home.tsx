import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { Divider } from '@astryxdesign/core/Divider'
import { Grid } from '@astryxdesign/core/Grid'
import { Heading } from '@astryxdesign/core/Heading'
import { HStack } from '@astryxdesign/core/HStack'
import { MetadataList, MetadataListItem } from '@astryxdesign/core/MetadataList'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Switch } from '@astryxdesign/core/Switch'
import { Text } from '@astryxdesign/core/Text'
import { VStack } from '@astryxdesign/core/VStack'
import { useState } from 'react'
import { api, call, rateOf, shares, signedRate, signedWon, totalProfit, useAction, useOnMount, won, type OrderView, type Schemas } from '../api'
import { CompositionDonut, GapChart } from '../charts'
import { compositionParts, label, percent, weightRows } from '../chartData'
import { ErrorBanner, Gain, Section, Status, Tile } from '../parts'
import { FitTable } from '../table'
import { PerformanceCard } from './Performance'
import { isWaiting, orderTone, reservationTone } from '../status'

type WeightLine = Schemas['WeightLine'] & { purchase_amount: number | null }
type Reservation = Schemas['ReservationView']

const PRIVATE_KEY = 'buycycle.privateMode'
const HIDDEN = '비공개'

function storedPrivate() {
  try {
    return localStorage.getItem(PRIVATE_KEY) === 'on'
  } catch {
    return false
  }
}

const gapText = (line: WeightLine) => {
  const gap = line.weight - line.target_weight
  return `${gap > 0 ? '+' : ''}${percent(gap)}p`
}
const rateText = (l: WeightLine) => (l.purchase_amount ? signedRate(l.value - l.purchase_amount, l.purchase_amount) : '-')

const WEIGHT_COLUMNS = [
  { key: 'stock_code', header: '종목', renderCell: (l: WeightLine) => label(l) },
  { key: 'value', header: '평가금액', align: 'end' as const, renderCell: (l: WeightLine) => won(l.value) },
  { key: 'weight', header: '지금', align: 'end' as const, renderCell: (l: WeightLine) => percent(l.weight) },
  { key: 'target_weight', header: '목표', align: 'end' as const, renderCell: (l: WeightLine) => percent(l.target_weight) },
  { key: 'gap', header: '차이', align: 'end' as const, renderCell: gapText },
  {
    key: 'rate',
    header: '수익률',
    align: 'end' as const,
    fit: rateText,
    fitAs: 'token' as const,
    renderCell: (l: WeightLine) => (l.purchase_amount ? <Gain value={rateOf(l.value - l.purchase_amount, l.purchase_amount)} label={rateText(l)} /> : '-'),
  },
]

const ORDER_COLUMNS = [
  { key: 'created_at', header: '시각', renderCell: (o: OrderView) => o.created_at.slice(5, 16).replace('T', ' ') },
  { key: 'side_label', header: '구분' },
  { key: 'stock_code', header: '종목' },
  { key: 'quantity', header: '수량', align: 'end' as const, renderCell: (o: OrderView) => shares(o.quantity) },
  { key: 'status', header: '상태', fit: (o: OrderView) => o.status_label, fitAs: 'status' as const, renderCell: (o: OrderView) => <Status tone={orderTone(o.status)} label={o.status_label} /> },
]

export function Monthly({
  monthlyAmount,
  carryBalance,
  reservations,
  month,
  isPrivate = false,
}: {
  monthlyAmount: number
  carryBalance: number
  reservations: Reservation[]
  month: string
  isPrivate?: boolean
}) {
  const thisMonth = reservations.find(r => r.monthly && r.trade_date.startsWith(month))
  const next = reservations.filter(r => isWaiting(r.status)).sort((a, b) => a.trade_date.localeCompare(b.trade_date))[0]
  const money = (value: number) => (isPrivate ? HIDDEN : won(value))
  return (
    <Section title="정기 매수와 예약" link={['예약 거래', '#reservations']}>
      <MetadataList>
        <MetadataListItem label="월 금액">{monthlyAmount ? money(monthlyAmount) : '끔'}</MetadataListItem>
        <MetadataListItem label="이월액">{money(carryBalance)}</MetadataListItem>
        <MetadataListItem label="이번 달 정기 매수">
          {thisMonth ? (
            <Status tone={reservationTone(thisMonth.status)} label={`${thisMonth.trade_date} ${thisMonth.status_label}`} />
          ) : (
            <Text color="secondary">아직 없음 (이번 달 첫 예약 실행 때 만들어짐)</Text>
          )}
        </MetadataListItem>
        <MetadataListItem label="다음 예약">
          {next ? (
            <Text>{`${next.trade_date} ${next.mode_label} ${next.amount === null ? '' : money(next.amount)}`}</Text>
          ) : (
            <Text color="secondary">없음</Text>
          )}
        </MetadataListItem>
      </MetadataList>
    </Section>
  )
}

export function Home() {
  const { error, running, run } = useAction()
  const [overview, setOverview] = useState<Schemas['Overview'] | null>(null)
  const [reservations, setReservations] = useState<Reservation[]>([])
  const [orders, setOrders] = useState<OrderView[]>([])
  const [month, setMonth] = useState('')
  const [refreshCount, setRefreshCount] = useState(0)
  const [isPrivate, setIsPrivate] = useState(() => storedPrivate())

  function changePrivate(value: boolean) {
    setIsPrivate(value)
    try {
      localStorage.setItem(PRIVATE_KEY, value ? 'on' : 'off')
    } catch {
      return
    }
  }

  async function load() {
    await run('load', async () => {
      const [account, reserved, ordered] = await Promise.all([
        call(api.GET('/api/overview')),
        call(api.GET('/api/reservations')),
        call(api.GET('/api/orders')),
      ])
      setOverview(account)
      setReservations(reserved)
      setOrders(ordered)
      setMonth(new Date().toLocaleDateString('sv-SE').slice(0, 7))
    })
  }

  useOnMount(load)

  const account = overview?.account
  const stocks = account ? account.holdings.reduce((sum, h) => sum + h.value, 0) : 0
  const open = orders.filter(o => o.can_cancel || o.can_check_fill)
  const total = account ? totalProfit(account.holdings) : null
  const totalRate = total ? rateOf(total.profit, total.purchase) : 0
  const purchases = new Map(account?.holdings.map(h => [h.stock_code, h.purchase_amount ?? null]))
  const weights = overview ? overview.weights.map(w => ({ ...w, purchase_amount: purchases.get(w.stock_code) ?? null })) : []
  const gapRows = overview ? weightRows(overview.weights) : []

  return (
    <VStack gap={6}>
      <HStack hAlign="between" vAlign="center">
        <Heading level={2}>현황</Heading>
        <HStack gap={4} vAlign="center">
          <Switch label="프라이빗 모드" value={isPrivate} onChange={changePrivate} />
          <Button
            label="새로 고침"
            isLoading={running === 'load'}
            onClick={() => {
              setRefreshCount(count => count + 1)
              void load()
            }}
          />
        </HStack>
      </HStack>
      <ErrorBanner message={error} />
      {!overview || !account ? (
        !error && <Skeleton height={320} />
      ) : (
        <>
          {isPrivate ? (
            <Grid columns={{ minWidth: 200, max: 5, repeat: 'fit' }} gap={4}>
              <Tile
                label="평가 수익률"
                value={total ? signedRate(total.profit, total.purchase) : '-'}
                tag={total && <Gain value={totalRate} label={totalRate > 0 ? '이익' : totalRate < 0 ? '손실' : '변동 없음'} />}
                note={`${account.holdings.length}종목 보유`}
              />
            </Grid>
          ) : (
            <Grid columns={{ minWidth: 200, max: 5, repeat: 'fit' }} gap={4}>
              <Tile label="총평가금액" value={won(account.total_value)} />
              <Tile label="주식 평가" value={won(stocks)} note={`${account.holdings.length}종목 보유`} />
              {total && (
                <Tile
                  label="평가손익"
                  value={signedWon(total.profit)}
                  tag={<Gain value={totalRate} label={signedRate(total.profit, total.purchase)} />}
                  note={`매입 ${won(total.purchase)}`}
                />
              )}
              <Tile label="예수금(D+2)" value={won(account.cash)} />
              <Tile label="주문가능금액" value={won(account.orderable_cash)} />
            </Grid>
          )}
          <Grid columns={{ minWidth: 360, max: 2, repeat: 'fit' }} gap={4}>
            <Section title="비중: 목표와의 차이" link={['리밸런싱', '#rebalance']}>
              {overview.targets_error ? (
                <Banner status="warning" title={overview.targets_error} />
              ) : (
                <>
                  {overview.rebalance_suggestion && <Banner status="info" title={overview.rebalance_suggestion} />}
                  <GapChart rows={isPrivate ? gapRows.map(({ key, label, now, target }) => ({ key, label, now, target })) : gapRows} />
                </>
              )}
            </Section>
            <VStack gap={4}>
              <Section title="자산 구성">
                <CompositionDonut parts={compositionParts(overview.weights, account.cash, account.rp_value)} isPrivate={isPrivate} />
              </Section>
              <Monthly monthlyAmount={overview.monthly_amount} carryBalance={overview.carry_balance} reservations={reservations} month={month} isPrivate={isPrivate} />
            </VStack>
          </Grid>
          <PerformanceCard key={refreshCount} isPrivate={isPrivate} />
          <Divider />
          <Grid columns={{ minWidth: 440, max: 2, repeat: 'fit' }} gap={4}>
            <Section title="종목별 비중" link={['목표 비중 편집', '#targets']}>
              <FitTable data={weights} columns={isPrivate ? WEIGHT_COLUMNS.filter(c => c.key !== 'value') : WEIGHT_COLUMNS} idKey="stock_code" density="compact" />
            </Section>
            <Section title={open.length ? `최근 주문 (미체결 ${open.length}건)` : '최근 주문'} link={['주문과 체결', '#orders']}>
              {orders.length ? (
                <FitTable data={orders.slice(0, 5)} columns={isPrivate ? ORDER_COLUMNS.filter(c => c.key !== 'quantity') : ORDER_COLUMNS} idKey="id" density="compact" />
              ) : (
                <Text color="secondary">아직 주문이 없습니다.</Text>
              )}
            </Section>
          </Grid>
        </>
      )}
    </VStack>
  )
}

import { Banner } from '@astryxdesign/core/Banner'
import { Grid } from '@astryxdesign/core/Grid'
import { HStack } from '@astryxdesign/core/HStack'
import { NumberInput } from '@astryxdesign/core/NumberInput'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Switch } from '@astryxdesign/core/Switch'
import { Text } from '@astryxdesign/core/Text'
import { useState } from 'react'
import { api, call, signedPercent, signedWon, useAction, useOnMount, won, type Schemas } from '../api'
import { INTEREST_TAX, performanceRows } from '../chartData'
import { PerformanceChart } from '../charts'
import { ErrorBanner, Section, Tile } from '../parts'

export function PerformanceCard({ isPrivate = false }: { isPrivate?: boolean }) {
  const { error, run } = useAction()
  const [performance, setPerformance] = useState<Schemas['Performance'] | null>(null)
  const [rate, setRate] = useState(3)
  const [isAfterTax, setIsAfterTax] = useState(false)

  useOnMount(async () => {
    const reply = await run('load', () => call(api.GET('/api/performance')))
    if (reply) setPerformance(reply)
  })

  const rateLabel = `연 ${rate}% 예금${isAfterTax ? '(세후)' : ''}이었다면`
  const rows = performance ? performanceRows(performance, rate, isAfterTax) : []
  const last = rows.at(-1)
  const returnText = (gain: number) => (last && last.invested > 0 ? signedPercent((gain / last.invested) * 100) : '-')

  return (
    <Section title="투자 성과와 예금 비교">
      <ErrorBanner message={error} />
      <HStack gap={4} vAlign="end" wrap="wrap">
        <NumberInput label="예금 연이율" value={rate} min={0} max={20} step={0.1} units="%" onChange={setRate} />
        <Switch label={`이자 세금(${(INTEREST_TAX * 100).toFixed(1)}%) 빼기`} value={isAfterTax} onChange={setIsAfterTax} />
      </HStack>
      {!performance ? (
        !error && <Skeleton height={280} />
      ) : !last ? (
        <Text color="secondary">체결된 주문이 아직 없어 비교할 수 없습니다.</Text>
      ) : (
        <>
          {performance.mismatch && (
            <Banner
              status="warning"
              title={isPrivate ? `Buycycle 주문 기록과 잔고가 다른 종목: ${(performance.mismatch_codes ?? []).join(', ')}` : performance.mismatch}
            />
          )}
          {isPrivate ? (
            <Grid columns={{ minWidth: 180, max: 4, repeat: 'fit' }} gap={4}>
              <Tile label="투자 수익률" value={returnText(last.value - last.invested)} note={`${rows[0].day}부터, 투입 원금 대비`} />
              <Tile label={rateLabel} value={returnText(last.deposit - last.invested)} note="투입 원금 대비" />
              <Tile label="투자 − 예금" value={returnText(last.value - last.deposit)} note="투입 원금 대비" />
            </Grid>
          ) : (
            <Grid columns={{ minWidth: 180, max: 4, repeat: 'fit' }} gap={4}>
              <Tile label="투입 원금" value={won(last.invested)} note={`${rows[0].day}부터, 매수 − 매도`} />
              <Tile label="지금 평가" value={won(last.value)} note={signedWon(last.value - last.invested)} />
              <Tile label={rateLabel} value={won(last.deposit)} note={signedWon(last.deposit - last.invested)} />
              <Tile label="투자 − 예금" value={signedWon(last.value - last.deposit)} />
            </Grid>
          )}
          <PerformanceChart rows={rows} rateLabel={rateLabel} isPrivate={isPrivate} />
          <Text type="supporting" color="secondary">
            Buycycle로 체결한 매수·매도만 셉니다. 같은 날 같은 금액을 예금에 넣고 뺐다고 보고, 이자는 날마다 복리로 붙입니다. 과거 평가금액은 그날 종가로 계산합니다.
          </Text>
        </>
      )}
    </Section>
  )
}

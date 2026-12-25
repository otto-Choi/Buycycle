import { Button } from '@astryxdesign/core/Button'
import { Grid } from '@astryxdesign/core/Grid'
import { HStack } from '@astryxdesign/core/HStack'
import { NumberInput } from '@astryxdesign/core/NumberInput'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { TextInput } from '@astryxdesign/core/TextInput'
import { useToast } from '@astryxdesign/core/Toast'
import { useState } from 'react'
import { api, call, newRequestKey, useAction, useOnMount, useStockNames, type Schemas } from '../api'
import { CATEGORICAL, NEUTRAL, type Part } from '../chartData'
import { CompositionDonut } from '../charts'
import { ErrorBanner, Figures, Note, Page, Section } from '../parts'
import { FitTable } from '../table'

type Row = { key: string; stock_code: string; percent: number }

const FULL = 10_000
const INPUT_CELL_AS_TEXT = '0'.repeat(12)
const toRows = (weights: Schemas['TargetWeight'][]): Row[] =>
  weights.map(w => ({ key: newRequestKey(), stock_code: w.stock_code, percent: w.weight / 100 }))
const blankRow = (): Row => ({ key: newRequestKey(), stock_code: '', percent: 0 })
const basisPoints = (percent: number) => Math.round(percent * 100)
const percentText = (points: number) => `${(points / 100).toFixed(2)}%`
const DELETE_TEXT = '삭제'
const deleteLabel = (r: Row) => `${r.stock_code || '빈 줄'} ${DELETE_TEXT}`
const REMAINING = '남은 비중'

function targetParts(rows: Row[], total: number, names: Record<string, string>): Part[] {
  const filled = rows.filter(r => basisPoints(r.percent) > 0)
  return [
    ...filled.map((r, index) => ({ key: r.key, name: names[r.stock_code] ?? (r.stock_code || '빈 줄'), value: basisPoints(r.percent), color: CATEGORICAL[index % CATEGORICAL.length] })),
    ...(total < FULL ? [{ key: 'remaining', name: REMAINING, value: FULL - total, color: NEUTRAL }] : []),
  ]
}

export function Targets() {
  const { error, running, run } = useAction()
  const showToast = useToast()
  const [rows, setRows] = useState<Row[] | null>(null)
  const names = useStockNames(rows?.map(r => r.stock_code) ?? [])

  useOnMount(async () => {
    const reply = await run('load', () => call(api.GET('/api/targets')))
    setRows(reply ? toRows(reply) : [blankRow()])
  })

  const change = (key: string, update: Partial<Row>) =>
    setRows(current => current && current.map(r => (r.key === key ? { ...r, ...update } : r)))
  const remove = (key: string) => setRows(current => current && current.filter(r => r.key !== key))

  async function save() {
    if (!rows) return
    const body = rows.map(r => ({ stock_code: r.stock_code.trim(), weight: basisPoints(r.percent) }))
    const reply = await run('save', () => call(api.PUT('/api/targets', { body })))
    if (reply) {
      setRows(toRows(reply))
      showToast({ body: '목표 비중을 저장했습니다. 다음 계획부터 씁니다.' })
    }
  }

  if (!rows) return <Page title="목표 비중"><Skeleton height={240} /></Page>
  const total = rows.reduce((sum, r) => sum + basisPoints(r.percent), 0)
  const order = (r: Row) => rows.indexOf(r) + 1
  const columns = [
    {
      key: 'stock_code',
      header: '종목코드',
      fit: () => INPUT_CELL_AS_TEXT,
      renderCell: (r: Row) => (
        <TextInput
          label={`종목코드 ${order(r)}`}
          isLabelHidden
          placeholder="069500"
          value={r.stock_code}
          onChange={code => change(r.key, { stock_code: code.toUpperCase() })}
        />
      ),
    },
    { key: 'name', header: '종목명', renderCell: (r: Row) => names[r.stock_code] ?? '' },
    {
      key: 'percent',
      header: '비중(%)',
      fit: () => INPUT_CELL_AS_TEXT,
      renderCell: (r: Row) => (
        <NumberInput
          label={`비중 ${order(r)}`}
          isLabelHidden
          units="%"
          min={0}
          max={100}
          step={0.01}
          value={r.percent}
          onChange={percent => change(r.key, { percent })}
        />
      ),
    },
    {
      key: 'actions',
      header: '',
      fit: () => DELETE_TEXT,
      fitAs: 'button' as const,
      renderCell: (r: Row) => (
        <Button label={deleteLabel(r)} size="sm" variant="ghost" onClick={() => remove(r.key)}>
          {DELETE_TEXT}
        </Button>
      ),
    },
  ]

  return (
    <Page title="목표 비중">
      <Note>
        종목코드와 비중(%)을 적습니다. 합계가 100%일 때만 저장되고, 저장한 비중은 다음 계획(리밸런싱 목록, 계획 알림,
        예약 주문)부터 씁니다. 바꾼 이력은 DB에 남습니다.
      </Note>
      <ErrorBanner message={error} />
      <Grid columns={{ minWidth: 360, max: 2, repeat: 'fit' }} gap={4}>
        <Section title="종목과 비중">
          <FitTable data={rows} columns={columns} idKey="key" density="compact" />
          <Figures
            items={[
              ['합계', percentText(total)],
              [REMAINING, percentText(FULL - total)],
            ]}
          />
          {total !== FULL && <Note>합계가 100%가 되어야 저장할 수 있습니다.</Note>}
          <HStack gap={2}>
            <Button label="줄 추가" onClick={() => setRows([...rows, blankRow()])} />
            <Button label="저장" variant="primary" isDisabled={total !== FULL} isLoading={running === 'save'} onClick={save} />
          </HStack>
        </Section>
        <Section title="비중 구성">
          <CompositionDonut parts={targetParts(rows, total, names)} format={percentText} center={`합계 ${percentText(total)}`} />
        </Section>
      </Grid>
    </Page>
  )
}

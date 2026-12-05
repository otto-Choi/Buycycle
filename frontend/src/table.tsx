import { proportional, Table, type TableColumn, type TableProps } from '@astryxdesign/core/Table'
import { useMemo } from 'react'

// Astryx 표 칸의 좌우 여백(8 + 8)에 반올림 여유를 더한 값. 표 양 끝 칸은 바깥 여백 16이 더 붙는다
const CELL_PADDING = 20
const EDGE_PADDING = 16
// 상태 점과 글자 사이, 작은 버튼의 좌우 여백
const EXTRA = { text: 0, status: 16, button: 32 }

export type FitColumn<T> = TableColumn<T & Record<string, unknown>> & {
  fit?: (row: T) => string
  fitAs?: keyof typeof EXTRA
}

let context: CanvasRenderingContext2D | null = null

function tableFont(): string {
  const probe = document.createElement('span')
  probe.style.font = '600 var(--font-size-base) var(--font-family-body, inherit)'
  document.body.append(probe)
  const style = getComputedStyle(probe)
  const font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`
  probe.remove()
  return font
}

function textWidth(text: string): number {
  if (!context) {
    context = document.createElement('canvas').getContext('2d')
    if (!context) return text.length * 16
    context.font = tableFont()
  }
  return context.measureText(text).width
}

function cellText<T>(column: FitColumn<T>, row: T): string {
  if (column.fit) return column.fit(row)
  const shown = column.renderCell ? column.renderCell(row as T & Record<string, unknown>) : (row as Record<string, unknown>)[column.key]
  return typeof shown === 'string' || typeof shown === 'number' ? String(shown) : ''
}

export function FitTable<T>({
  data,
  columns,
  ...rest
}: Omit<TableProps<T & Record<string, unknown>>, 'data' | 'columns'> & { data: T[]; columns: FitColumn<T>[] }) {
  const fitted = useMemo(
    () =>
      columns.map((column, index) => {
        if (column.width) return column
        const header = typeof column.header === 'string' ? column.header : ''
        const widest = Math.max(textWidth(header), ...data.map(row => textWidth(cellText(column, row))))
        const edge = index === 0 || index === columns.length - 1 ? EDGE_PADDING : 0
        const width = Math.ceil(widest + CELL_PADDING + edge + EXTRA[column.fitAs ?? 'text'])
        return { ...column, width: proportional(width, { minWidth: width }) }
      }),
    [columns, data],
  )
  return <Table {...rest} data={data as (T & Record<string, unknown>)[]} columns={fitted} />
}

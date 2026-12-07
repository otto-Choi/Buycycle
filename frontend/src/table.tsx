import { proportional, Table, type TableColumn, type TableProps } from '@astryxdesign/core/Table'
import { useMemo, useState } from 'react'

const STATUS_DOT_AND_GAP = 16
const SMALL_BUTTON_PADDING = 24
const SMALL_TOKEN_PADDING = 20
const BUTTON_GAP = 4
const EXTRA = { text: 0, status: STATUS_DOT_AND_GAP, button: SMALL_BUTTON_PADDING, token: SMALL_TOKEN_PADDING }

export type FitColumn<T> = TableColumn<T & Record<string, unknown>> & {
  fit?: (row: T) => string | string[]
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

function cellWidth<T>(column: FitColumn<T>, row: T): number {
  const extra = EXTRA[column.fitAs ?? 'text']
  const texts = column.fit ? [column.fit(row)].flat() : [cellText(column, row)]
  return texts.reduce((sum, text) => sum + textWidth(text) + extra, 0) + BUTTON_GAP * (texts.length - 1)
}

function cellText<T>(column: FitColumn<T>, row: T): string {
  const shown = column.renderCell ? column.renderCell(row as T & Record<string, unknown>) : (row as Record<string, unknown>)[column.key]
  return typeof shown === 'string' || typeof shown === 'number' ? String(shown) : ''
}

export function FitTable<T>({
  data,
  columns,
  ...rest
}: Omit<TableProps<T & Record<string, unknown>>, 'data' | 'columns'> & { data: T[]; columns: FitColumn<T>[] }) {
  const [paddings, setPaddings] = useState<number[] | null>(null)
  const fitted = useMemo(
    () =>
      columns.map((column, index) => {
        if (column.width) return column
        const header = typeof column.header === 'string' ? column.header : ''
        const widest = Math.max(textWidth(header), ...data.map(row => cellWidth(column, row)))
        const width = Math.ceil(widest + (paddings?.[index] ?? 0))
        return { ...column, width: proportional(width, { minWidth: width }) }
      }),
    [columns, data, paddings],
  )
  const measurePaddings = (table: HTMLTableElement | null) => {
    if (!table || paddings) return
    const headers = Array.from(table.querySelectorAll('thead th'), cell => getComputedStyle(cell))
    if (headers.length !== columns.length) return
    setPaddings(headers.map(style => parseFloat(style.paddingLeft) + parseFloat(style.paddingRight)))
  }
  return <Table {...rest} ref={measurePaddings} data={data as (T & Record<string, unknown>)[]} columns={fitted} />
}

const FONTS = { table: '600 var(--font-size-base)', chart: '400 var(--font-size-sm)' }
const contexts: Partial<Record<keyof typeof FONTS, CanvasRenderingContext2D>> = {}

function resolvedFont(font: string): string {
  const probe = document.createElement('span')
  probe.style.font = `${font} var(--font-family-body, inherit)`
  document.body.append(probe)
  const style = getComputedStyle(probe)
  const resolved = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`
  probe.remove()
  return resolved
}

export function textWidth(text: string, kind: keyof typeof FONTS = 'table'): number {
  let context = contexts[kind]
  if (!context) {
    const created = document.createElement('canvas').getContext('2d')
    if (!created) return text.length * 16
    created.font = resolvedFont(FONTS[kind])
    context = contexts[kind] = created
  }
  return context.measureText(text).width
}

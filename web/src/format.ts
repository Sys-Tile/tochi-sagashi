import type { Column } from './types'

export function fmt(col: Column | undefined, raw: number | undefined): string {
  if (!col || raw === undefined) return '—'
  if (col.nodata !== undefined && raw === col.nodata) return 'データなし'
  if (col.options) return col.options.find(o => o.v === raw)?.label ?? String(raw)
  const v = raw / (col.scale ?? 1)
  const s = Number.isInteger(v) ? v.toLocaleString('ja-JP') : v.toLocaleString('ja-JP', { maximumFractionDigits: 1 })
  return `${s}${col.unit ?? ''}`
}

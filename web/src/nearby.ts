import type { Group, Manifest, Query } from './types'

// 「近所にある」をワンタップで足せる施設。近所は徒歩10分以内（約800m）とし、分数は条件の欄で変えられる
export const NEARBY = [
  { key: 'walk_shrine', label: '神社' },
  { key: 'walk_temple', label: '寺' },
  { key: 'walk_cafe', label: '喫茶店' },
  { key: 'walk_book', label: '本屋' },
  { key: 'walk_library', label: '図書館' },
  { key: 'walk_super', label: 'スーパー' },
  { key: 'walk_conv', label: 'コンビニ' },
]
export const NEARBY_MIN = 10

// データが入っている施設だけを出す
export function nearbyOf(m: Manifest) {
  const keys = new Set(m.columns.map(c => c.key))
  return NEARBY.filter(n => keys.has(n.key) && !m.munis.every(x => (x.nodata?.[n.key] ?? 1) > 0.99))
}

export const hasNearby = (g: Group, key: string) => g.conds.some(c => c.key === key)

export function toggleNearby(g: Group, key: string): Group {
  return { ...g, conds: hasNearby(g, key) ? g.conds.filter(c => c.key !== key) : [...g.conds, { key, op: 'le', value: NEARBY_MIN, nodata: 'exclude' }] }
}

// 条件に入れた施設（結果の一覧に徒歩分を出すため）
export function nearbyInQuery(q: Query): string[] {
  return NEARBY.map(n => n.key).filter(k => q.groups.some(g => hasNearby(g, k)))
}

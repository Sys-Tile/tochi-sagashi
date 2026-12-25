import type { Column, Cond, Group, Manifest, Query, SortKey } from './types'

export const DEFAULT_QUERY: Query = {
  op: 'and',
  groups: [
    { op: 'or', conds: [
      { key: 'walk_station', op: 'le', value: 10, nodata: 'exclude' },
      { key: 'station_users', op: 'ge', value: 50000, nodata: 'exclude' },
    ] },
    { op: 'and', conds: [
      { key: 'flood_depth', op: 'le', value: 1, nodata: 'exclude' },
      { key: 'sediment', op: 'le', value: 0, nodata: 'exclude' },
    ] },
  ],
  excludes: {},
  weights: {},
  sort: [{ key: '_score', dir: 'asc' }, { key: 'walk_station', dir: 'asc' }],
  near: false,
}

// URL（?m=市区町村&q=条件）に載せて共有・ブックマークできるようにする
function b64url(s: string) {
  return btoa(String.fromCharCode(...new TextEncoder().encode(s))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}
function unb64url(s: string) {
  const b = atob(s.replace(/-/g, '+').replace(/_/g, '/'))
  return new TextDecoder().decode(Uint8Array.from(b, c => c.charCodeAt(0)))
}

export function encodeState(munis: string[], q: Query): string {
  const p = new URLSearchParams()
  if (munis.length) p.set('m', munis.join(','))
  p.set('q', b64url(JSON.stringify(q)))
  return '?' + p.toString()
}

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)
const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)
const isOp = (v: unknown): v is 'and' | 'or' => v === 'and' || v === 'or'

// 共有URLは誰でも作れるため、件数と長さに上限を設ける（一致数は Uint8 で数えるので、条件の合計は255未満にする）
const MAX_Q_LENGTH = 50000
const MAX_MUNIS = 500
const MAX_GROUPS = 20
const MAX_CONDS = 200
const MAX_VALUES = 100

function cleanCond(v: unknown): Cond | null {
  if (!isObj(v) || typeof v.key !== 'string') return null
  const base = { key: v.key, nodata: v.nodata === 'include' ? 'include' as const : 'exclude' as const }
  if (v.op === 'in') return Array.isArray(v.values) ? { ...base, op: 'in', values: v.values.filter(isNum).slice(0, MAX_VALUES) } : null
  return (v.op === 'le' || v.op === 'ge') && isNum(v.value) ? { ...base, op: v.op, value: v.value } : null
}

// URL から読んだ値を検査し、形の合うものだけで条件を組み立て直す（足りない項目は既定の値）
export function cleanQuery(v: unknown): Query {
  if (!isObj(v)) return DEFAULT_QUERY
  let left = MAX_CONDS
  const groups = Array.isArray(v.groups) ? v.groups.filter(isObj).slice(0, MAX_GROUPS).map((g): Group => {
    const conds = (Array.isArray(g.conds) ? g.conds.slice(0, left) : []).map(cleanCond).filter(c => c !== null)
    left -= conds.length
    return { op: isOp(g.op) ? g.op : 'and', conds }
  }) : DEFAULT_QUERY.groups
  const sort = Array.isArray(v.sort) ? v.sort.filter(isObj).slice(0, 2).flatMap((s): SortKey[] =>
    typeof s.key === 'string' ? [{ key: s.key, dir: s.dir === 'desc' ? 'desc' : 'asc' }] : []) : DEFAULT_QUERY.sort
  return {
    op: isOp(v.op) ? v.op : DEFAULT_QUERY.op,
    groups,
    excludes: Object.fromEntries(Object.entries(isObj(v.excludes) ? v.excludes : {}).filter((e): e is [string, boolean] => typeof e[1] === 'boolean')),
    weights: Object.fromEntries(Object.entries(isObj(v.weights) ? v.weights : {}).filter((e): e is [string, number] => isNum(e[1])).map(([k, w]) => [k, Math.min(3, Math.max(0, w))])),
    sort,
    near: v.near === true,
  }
}

// データに無い列や、列の種類に合わない条件を落とす（列の定義は manifest を読むまで分からないため、別の段階にする）
export function fitQuery(q: Query, m: Manifest): Query {
  const byKey = new Map<string, Column>(m.columns.filter(c => c.kind !== 'id').map(c => [c.key, c]))
  const labels = new Set(m.default_excludes.map(e => e.label))
  const okCond = (c: Cond) => {
    const col = byKey.get(c.key)
    return !!col && col.group !== '除外' && (c.op === 'in') === (col.kind === 'enum')
  }
  return {
    ...q,
    groups: q.groups.map(g => ({ ...g, conds: g.conds.filter(okCond) })),
    excludes: Object.fromEntries(Object.entries(q.excludes).filter(([k]) => labels.has(k))),
    weights: Object.fromEntries(Object.entries(q.weights).filter(([k]) => byKey.has(k))),
    sort: q.sort.filter(s => s.key === '_score' || s.key === '_matches' || byKey.has(s.key)),
  }
}

export function decodeState(search: string): { munis: string[]; query: Query } {
  const p = new URLSearchParams(search)
  const munis = [...new Set((p.get('m') ?? '').split(',').filter(c => /^[0-9]{5}$/.test(c)))].slice(0, MAX_MUNIS)
  let query = DEFAULT_QUERY
  const q = p.get('q')
  if (q && q.length <= MAX_Q_LENGTH) {
    try { query = cleanQuery(JSON.parse(unb64url(q))) } catch { /* 壊れたURLは既定に戻す */ }
  }
  return { munis, query }
}

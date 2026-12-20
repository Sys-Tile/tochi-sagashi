// 絞り込み・並べ替えの本体。純粋関数なので Web Worker からもテストからも呼べる。
import type { Column, Cond, Query, Store, TypedCol } from './types'

export interface EngineResult {
  order: Uint32Array // 並べ替え済みの行番号（一致した行のみ）
  full: Uint8Array // 行ごと: 1=全条件一致 0=一部一致（near のとき）
  matches: Uint8Array // 行ごとの条件一致数
  score: Float32Array // 行ごとのハザードスコア
  condCount: number
  excluded: number
}

type Pred = (i: number) => boolean

function predicate(c: Cond, col: Column | undefined, data: TypedCol | undefined): Pred {
  if (!col || !data) return () => false
  const nd = col.nodata
  const incl = c.nodata === 'include'
  const scale = col.scale ?? 1
  if (c.op === 'in') {
    const set = new Set(c.values ?? [])
    return i => (data[i] === nd ? incl : set.has(data[i]))
  }
  const v = (c.value ?? 0) * scale
  if (c.op === 'le') return i => (data[i] === nd ? incl : data[i] <= v)
  return i => (data[i] === nd ? incl : data[i] >= v)
}

export function hazardScore(columns: Column[], store: Store, weights: Record<string, number>): Float32Array {
  const s = new Float32Array(store.rows)
  for (const col of columns) {
    if (!col.points) continue
    const w = weights[col.key] ?? 1
    const d = store.cols[col.key]
    if (!w || !d) continue
    const pts = col.points
    for (let i = 0; i < store.rows; i++) {
      const p = pts[d[i]]
      if (p !== undefined) s[i] += p * w
    }
  }
  return s
}

export function run(columns: Column[], excludesDef: { key: string; values: number[]; label: string }[], store: Store, q: Query): EngineResult {
  const byKey = Object.fromEntries(columns.map(c => [c.key, c]))
  const n = store.rows
  const groups = q.groups
    .map(g => ({ op: g.op, preds: g.conds.map(c => predicate(c, byKey[c.key], store.cols[c.key])) }))
    .filter(g => g.preds.length > 0)
  const condCount = groups.reduce((a, g) => a + g.preds.length, 0)
  const ex = excludesDef
    .filter(e => q.excludes[e.label] ?? true)
    .map(e => ({ d: store.cols[e.key], set: new Set(e.values) }))
    .filter(e => e.d)
  const score = hazardScore(columns, store, q.weights)
  const matches = new Uint8Array(n)
  const full = new Uint8Array(n)
  const keep: number[] = []
  let excluded = 0
  for (let i = 0; i < n; i++) {
    let skip = false
    for (const e of ex) if (e.set.has(e.d![i])) { skip = true; break }
    if (skip) { excluded++; continue }
    let m = 0
    let top = q.op === 'and'
    for (const g of groups) {
      let gm = 0
      for (const p of g.preds) if (p(i)) gm++
      m += gm
      const ok = g.op === 'and' ? gm === g.preds.length : gm > 0
      top = q.op === 'and' ? top && ok : top || ok
    }
    if (groups.length === 0) top = true
    matches[i] = m
    full[i] = top ? 1 : 0
    if (top || (q.near && m > 0)) keep.push(i)
  }
  const keys = q.sort.map(s => {
    const dir = s.dir === 'asc' ? 1 : -1
    if (s.key === '_score') return { get: (i: number) => score[i], nd: undefined as number | undefined, dir }
    if (s.key === '_matches') return { get: (i: number) => matches[i], nd: undefined, dir }
    const d = store.cols[s.key]
    const nd = byKey[s.key]?.nodata
    return { get: d ? (i: number) => d[i] : () => 0, nd, dir }
  })
  if (q.near) keys.unshift({ get: (i: number) => full[i], nd: undefined, dir: -1 })
  const order = Uint32Array.from(keep)
  order.sort((a, b) => {
    for (const k of keys) {
      const va = k.get(a), vb = k.get(b)
      if (va === vb) continue
      if (k.nd !== undefined) {
        if (va === k.nd) return 1 // データなしは常に最後
        if (vb === k.nd) return -1
      }
      return (va - vb) * k.dir
    }
    return a - b
  })
  return { order, full, matches, score, condCount, excluded }
}

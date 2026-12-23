// 選んだ市区町村の .arrow.gz を読み込み、絞り込み・並べ替えを画面と別スレッドで行う。
import { tableFromIPC } from 'apache-arrow'
import { run } from './engine'
import { meshBounds } from './mesh'
import type { Column, Manifest, Query, Store, TypedCol } from './types'

export type Req =
  | { type: 'init'; base: string; manifest: Manifest }
  | { type: 'load'; munis: string[]; key: string }
  | { type: 'query'; query: Query; limit: number }
  | { type: 'row'; index: number }

let manifest: Manifest
let base = ''
let store: Store = { rows: 0, cols: {} }
let rowMuni: string[] = [] // 行範囲 → 市区町村コード
let rowStart: number[] = []
const cache = new Map<string, Record<string, TypedCol>>()

async function readAll(stream: ReadableStream<Uint8Array>, onBytes?: (n: number) => void) {
  const reader = stream.getReader()
  const parts: Uint8Array[] = []
  let total = 0
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    parts.push(value); total += value.length; onBytes?.(value.length)
  }
  const buf = new Uint8Array(total)
  let o = 0
  for (const p of parts) { buf.set(p, o); o += p.length }
  return buf
}

async function fetchArrow(url: string, onBytes: (n: number) => void) {
  const res = await fetch(url)
  if (!res.ok || !res.body) throw new Error(`${url}: ${res.status}`)
  let buf = await readAll(res.body, onBytes)
  // 配信側が Content-Encoding: gzip を付けるとブラウザが展開済みで渡すため、gzip の先頭2バイトを見て判断する
  if (buf[0] === 0x1f && buf[1] === 0x8b) {
    buf = await readAll(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip')))
  }
  const t = tableFromIPC(buf)
  const out: Record<string, TypedCol> = {}
  for (const f of t.schema.fields) out[f.name] = t.getChild(f.name)!.toArray() as TypedCol
  return out
}

async function loadMuni(code: string, onBytes: (n: number) => void) {
  if (!manifest.munis.some(m => m.code === code)) throw new Error('対象外の市区町村です')
  const hit = cache.get(code)
  if (hit) return hit
  const [a, b] = await Promise.all([
    fetchArrow(`${base}/${manifest.base}/mesh/${code}.arrow.gz`, onBytes),
    fetchArrow(`${base}/${manifest.base}/osm/${code}.arrow.gz`, onBytes),
  ])
  const cols = { ...b, ...a }
  cache.set(code, cols)
  return cols
}

function concat(columns: Column[], parts: Record<string, TypedCol>[]): Store {
  const rows = parts.reduce((a, p) => a + (p.mesh?.length ?? 0), 0)
  const cols: Record<string, TypedCol> = {}
  const ctor = { uint8: Uint8Array, uint16: Uint16Array, uint32: Uint32Array, float64: Float64Array }
  for (const c of columns) {
    const arr = new ctor[c.type](rows)
    let o = 0
    for (const p of parts) {
      const src = p[c.key]
      const len = p.mesh.length
      if (src) arr.set(src as never, o)
      else if (c.nodata !== undefined) arr.fill(c.nodata, o, o + len)
      o += len
    }
    cols[c.key] = arr
  }
  return { rows, cols }
}

function rowValues(i: number) {
  const v: Record<string, number> = {}
  for (const k in store.cols) v[k] = store.cols[k][i]
  let m = 0
  while (m + 1 < rowStart.length && rowStart[m + 1] <= i) m++
  return { index: i, muni: rowMuni[m], values: v }
}

self.onmessage = async (e: MessageEvent<Req>) => {
  const msg = e.data
  try {
    if (msg.type === 'init') {
      manifest = msg.manifest; base = msg.base
      postMessage({ type: 'ready' })
    } else if (msg.type === 'load') {
      let got = 0
      const parts = []
      for (const code of msg.munis) {
        parts.push(await loadMuni(code, n => { got += n; postMessage({ type: 'progress', bytes: got }) }))
      }
      rowMuni = msg.munis
      rowStart = []
      let s = 0
      for (const p of parts) { rowStart.push(s); s += p.mesh.length }
      store = concat(manifest.columns, parts)
      postMessage({ type: 'loaded', rows: store.rows, key: msg.key })
    } else if (msg.type === 'query') {
      const t0 = performance.now()
      const r = run(manifest.columns, manifest.default_excludes, store, msg.query)
      const ms = performance.now() - t0
      const mesh = store.cols.mesh as Float64Array
      const features = Array.from(r.order, i => {
        const [s, w, n, ee] = meshBounds(mesh[i])
        return {
          type: 'Feature' as const, id: i,
          properties: { i, score: r.score[i], full: r.full[i], m: r.matches[i] },
          geometry: { type: 'Polygon' as const, coordinates: [[[w, s], [ee, s], [ee, n], [w, n], [w, s]]] },
        }
      })
      const top = Array.from(r.order.subarray(0, msg.limit), i => ({
        ...rowValues(i), score: r.score[i], matches: r.matches[i], full: r.full[i],
      }))
      postMessage({
        type: 'result', ms, total: store.rows, count: r.order.length,
        fullCount: r.order.reduce((a, i) => a + r.full[i], 0), excluded: r.excluded, condCount: r.condCount,
        geojson: { type: 'FeatureCollection', features }, top,
      })
    } else if (msg.type === 'row') {
      postMessage({ type: 'row', row: rowValues(msg.index) })
    }
  } catch (err) {
    postMessage({ type: 'error', message: String(err) })
  }
}

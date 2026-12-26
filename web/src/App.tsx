import { useEffect, useMemo, useRef, useState } from 'react'
import { CondBuilder } from './CondBuilder'
import { Detail, type Row } from './Detail'
import { fmt } from './format'
import { HAZARD_LAYERS, MapView } from './MapView'
import { About, Terms } from './Pages'
import { nearbyInQuery } from './nearby'
import { decodeState, encodeState, fitQuery } from './query'
import { MuniPicker } from './MuniPicker'
import { areaOf, defaultQueryFor, sameQuery } from './regions'
import type { Manifest, Query } from './types'

const DATA = `${import.meta.env.BASE_URL}data`
const MAX_ROWS = 50000
const LIMIT = 200

type Sheet = 'munis' | 'cond' | 'list' | 'detail' | null
interface Result { ms: number; total: number; count: number; fullCount: number; excluded: number; condCount: number; geojson: GeoJSON.FeatureCollection; top: Row[] }

// 一覧で同じ町丁目が続かないよう、町丁目ごとに最上位の1か所だけを出し、残りは件数で示す
function groupByTown(rows: Row[]): { r: Row; more: number }[] {
  const out: { r: Row; more: number }[] = []
  const at = new Map<string, number>()
  for (const r of rows) {
    const k = `${r.muni}:${r.values.town ?? ''}`
    const i = r.values.town ? at.get(k) : undefined
    if (i === undefined) { at.set(k, out.length); out.push({ r, more: 0 }) } else out[i].more++
  }
  return out
}

// 選んだ市区町村の表示（多いときは「ほかN」にまとめる）
function munisLabel(names: string[]) {
  if (!names.length) return '市区町村を選ぶ'
  return names.length <= 2 ? names.join('・') : `${names.slice(0, 2).join('・')} ほか${names.length - 2}`
}

function usePage() {
  const [h, setH] = useState(location.hash)
  useEffect(() => { const f = () => setH(location.hash); addEventListener('hashchange', f); return () => removeEventListener('hashchange', f) }, [])
  return h
}

export default function App() {
  const page = usePage()
  const init = useMemo(() => decodeState(location.search), [])
  const [manifest, setManifest] = useState<Manifest | null>(null)
  const [error, setError] = useState('')
  const [munis, setMunis] = useState<string[]>(init.munis)
  const [query, setQuery] = useState<Query>(init.query)
  const [loaded, setLoaded] = useState<string>('') // 読み込み済みの市区町村（カンマ区切り）
  const [progress, setProgress] = useState(0)
  const [result, setResult] = useState<Result | null>(null)
  const [sheet, setSheet] = useState<Sheet>(init.munis.length ? 'list' : 'munis')
  const [row, setRow] = useState<Row | null>(null)
  const [hazard, setHazard] = useState<string | null>(null)
  const [focus, setFocus] = useState<{ bbox: [number, number, number, number]; key: string } | null>(null)
  const [extra, setExtra] = useState<Record<string, { poi: any; area: any[] }>>({})
  const worker = useRef<Worker | null>(null)

  useEffect(() => {
    const w = new Worker(new URL('./worker.ts', import.meta.url), { type: 'module' })
    worker.current = w
    fetch(`${DATA}/manifest.json`, { cache: 'no-cache' })
      .then(r => { if (!r.ok) throw new Error(String(r.status)); return r.json() })
      .then((m: Manifest) => {
        // 共有URLの条件と市区町村を、実際にあるものだけにする
        setQuery(q => fitQuery(q, m))
        setMunis(ms => ms.filter(c => m.munis.some(x => x.code === c)))
        // 徒歩分（OSM）がまだ入っていないデータでは、既定の条件を直線距離に置き換える
        if (!new URLSearchParams(location.search).get('q') && m.munis.every(x => (x.nodata?.walk_station ?? 0) > 0.99)) {
          setQuery(q => ({ ...q, groups: q.groups.map(g => ({ ...g, conds: g.conds.map(c => c.key === 'walk_station' ? { ...c, key: 'station_m', value: 800 } : c) })),
            sort: q.sort.map(k => k.key === 'walk_station' ? { ...k, key: 'station_m' } : k) }))
        }
        // URL に条件が無く、長野だけが選ばれていれば長野向けの初期条件にする
        if (!new URLSearchParams(location.search).get('q') && areaOf(m.munis.filter(x => init.munis.includes(x.code))) === 'rural') setQuery(defaultQueryFor('rural'))
        setManifest(m); w.postMessage({ type: 'init', base: new URL(DATA, location.href).href, manifest: m }) })
      .catch(e => setError(`データ一覧を読み込めませんでした（${e.message}）`))
    w.onmessage = e => {
      const d = e.data
      if (d.type === 'progress') setProgress(d.bytes)
      else if (d.type === 'loaded') setLoaded(d.key)
      else if (d.type === 'result') setResult(d)
      else if (d.type === 'row') setRow(r => ({ ...r, ...d.row }))
      else if (d.type === 'error') setError(d.message)
    }
    return () => w.terminate()
  }, [])

  const selectedRows = manifest ? manifest.munis.filter(m => munis.includes(m.code)).reduce((a, m) => a + m.rows, 0) : 0
  const key = munis.join(',')

  // 市区町村が変わったら読み込む
  useEffect(() => {
    if (!manifest || !munis.length || selectedRows > MAX_ROWS) return
    setProgress(0); setResult(null); setLoaded('')
    worker.current!.postMessage({ type: 'load', munis, key })
    const ms = manifest.munis.filter(m => munis.includes(m.code))
    const b = ms.reduce((a, m) => [Math.min(a[0], m.bbox[0]), Math.min(a[1], m.bbox[1]), Math.max(a[2], m.bbox[2]), Math.max(a[3], m.bbox[3])] as [number, number, number, number], [90, 180, -90, -180] as [number, number, number, number])
    setFocus({ bbox: b, key })
    for (const m of ms) {
      if (extra[m.code]) continue
      Promise.all(['poi', 'area'].map(k => fetch(`${DATA}/${manifest.base}/${k}/${m.code}.json`).then(r => r.json())))
        .then(([poi, area]) => setExtra(x => ({ ...x, [m.code]: { poi, area } })))
        .catch(() => {})
    }
  }, [manifest, key])

  // 条件が変わったら再計算（入力中の連続変更はまとめる）
  useEffect(() => {
    if (loaded !== key || !key) return
    const t = setTimeout(() => worker.current!.postMessage({ type: 'query', query, limit: LIMIT }), 120)
    history.replaceState(null, '', encodeState(munis, query) + location.hash)
    return () => clearTimeout(t)
  }, [query, loaded, key])

  // 東京と長野で初期条件を変える（条件を自分で変えていたら、そのまま残す）
  const changeMunis = (next: string[]) => {
    if (manifest) {
      const before = areaOf(manifest.munis.filter(m => munis.includes(m.code)))
      const after = areaOf(manifest.munis.filter(m => next.includes(m.code)))
      if (before !== after && sameQuery(query, defaultQueryFor(before))) setQuery(defaultQueryFor(after))
    }
    setMunis(next)
  }

  const pick = (index: number) => {
    const fromTop = result?.top.find(r => r.index === index)
    setRow(fromTop ?? null)
    worker.current!.postMessage({ type: 'row', index })
    setSheet('detail')
  }

  if (error && !manifest) return <div className="page"><h1>読み込みエラー</h1><p>{error}</p></div>
  if (!manifest) return <div className="page"><p>読み込み中…</p></div>
  if (page === '#about') return <About manifest={manifest} />
  if (page === '#terms') return <Terms />

  const byKey = Object.fromEntries(manifest.columns.map(c => [c.key, c]))
  const sortCol = query.sort[0]?.key
  // 並べ替えの2番目のキー（1番目がスコアのとき）も一覧に出す。例: 長野の初期条件の「スーパーまで徒歩」
  const sub = sortCol === '_score' ? query.sort[1]?.key : undefined

  // 条件に入れた近所の施設までの徒歩分も一覧に出す（並べ替えで出るものは除く）
  const near = nearbyInQuery(query).filter(k => k !== sub && k !== sortCol && byKey[k])

  return (
    <div className="app">
      <header className="top">
        <strong className="brand">土地探し</strong>
        {manifest.demo && <span className="demo" title="値はすべて架空です">デモデータ</span>}
        <button type="button" onClick={() => setSheet(sheet === 'munis' ? null : 'munis')}>
          {munisLabel(manifest.munis.filter(m => munis.includes(m.code)).map(m => m.name))}
        </button>
        <select aria-label="ハザードマップを重ねる" value={hazard ?? ''} onChange={e => setHazard(e.target.value || null)}>
          <option value="">ハザード表示なし</option>
          {HAZARD_LAYERS.map(h => <option key={h.id} value={h.id}>{h.label}</option>)}
        </select>
      </header>

      {error && <p className="warn errbar" role="alert">{error}</p>}
      <MapView geojson={result?.geojson ?? null} hazard={hazard} focus={focus} selected={row?.index ?? null} munis={manifest.munis} onPick={pick} />

      <nav className="tabs">
        <button type="button" className={sheet === 'cond' ? 'on' : ''} onClick={() => setSheet(sheet === 'cond' ? null : 'cond')}>条件</button>
        <button type="button" className={sheet === 'list' ? 'on' : ''} onClick={() => setSheet(sheet === 'list' ? null : 'list')}>
          結果{result ? ` ${result.count.toLocaleString()}件` : ''}
        </button>
        <a href="#about">出典・免責</a>
      </nav>

      {sheet && (
        <section className={`sheet ${sheet === 'list' ? 'half' : 'full'}`} aria-label="パネル">
          <button type="button" className="close" aria-label="閉じる" onClick={() => setSheet(null)}>×</button>
          {sheet === 'munis' && (
            <MuniPicker manifest={manifest} munis={munis} onChange={changeMunis} max={MAX_ROWS} selectedRows={selectedRows}
              loading={munis.length > 0 && loaded !== key && selectedRows <= MAX_ROWS ? progress : null}
              onSearch={() => setSheet('list')} />
          )}
          {sheet === 'cond' && <CondBuilder manifest={manifest} query={query} onChange={setQuery} />}
          {sheet === 'list' && (
            <div>
              {!munis.length ? <p>まず市区町村を選んでください。</p> : !result ? <p>計算中…</p> : (
                <>
                  <p><strong>{result.fullCount.toLocaleString()}</strong> 件が全条件に一致{query.near ? `（惜しい場所 ${(result.count - result.fullCount).toLocaleString()} 件を含め ${result.count.toLocaleString()} 件）` : ''}
                    <span className="small"> ／ 対象 {result.total.toLocaleString()} メッシュ・除外 {result.excluded.toLocaleString()}・{result.ms.toFixed(0)}ms</span></p>
                  <ol className="list">
                    {groupByTown(result.top).map(({ r, more }) => (
                      <li key={r.index}>
                        <button type="button" onClick={() => { const c = r.values.mesh; pick(r.index); import('./mesh').then(({ meshBounds }) => setFocus({ bbox: meshBounds(c), key: String(r.index) })) }}>
                          <span className="nm">{extra[r.muni]?.area?.find((a: any) => a.id === r.values.town)?.name ?? manifest.munis.find(m => m.code === r.muni)?.name}{!r.full && <em> 惜しい</em>}</span>
                          <span className="kv">{extra[r.muni]?.poi?.stations?.find((x: any) => x.id === r.values.station)?.name ?? '最寄駅'}{r.values.walk_station !== byKey.walk_station?.nodata
                            ? ` 徒歩 ${fmt(byKey.walk_station, r.values.walk_station)}` : ` 直線 ${fmt(byKey.station_m, r.values.station_m)}`}</span>
                          {sub && sub !== 'walk_station' && byKey[sub] && <span className="kv">{byKey[sub].label} {fmt(byKey[sub], r.values[sub])}</span>}
                          {near.map(k => <span key={k} className="kv">{byKey[k].label} {fmt(byKey[k], r.values[k])}</span>)}
                          <span className="kv">スコア {r.score}</span>
                          {more > 0 && <span className="kv">同じ町丁目にあと{more}か所</span>}
                          {!r.full && <span className="kv">条件 {r.matches}/{result.condCount} 一致</span>}
                          {sortCol && byKey[sortCol] && sortCol !== 'walk_station' && <span className="kv">{byKey[sortCol].label} {fmt(byKey[sortCol], r.values[sortCol])}</span>}
                        </button>
                      </li>
                    ))}
                  </ol>
                  {result.count > LIMIT && <p className="small">上位{LIMIT}か所を、町丁目ごとにまとめて表示しています。地図にはすべて表示しています。</p>}
                </>
              )}
            </div>
          )}
          {sheet === 'detail' && row && <Detail manifest={manifest} row={row} query={query} poi={extra[row.muni]?.poi} area={extra[row.muni]?.area} />}
        </section>
      )}
      <footer className="legal">
        ハザード情報は参考であり重要事項説明の代わりになりません。データの正確性は保証しません。データ作成 {manifest.created.slice(0, 10)}
        {' ・ '}<a href="#about">出典</a>{' ・ '}<a href="#terms">規約</a>{' ・ '}© OpenStreetMap contributors
      </footer>
    </div>
  )
}

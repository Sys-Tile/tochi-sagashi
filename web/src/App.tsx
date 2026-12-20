import { useEffect, useMemo, useRef, useState } from 'react'
import { CondBuilder } from './CondBuilder'
import { Detail, type Row } from './Detail'
import { fmt } from './format'
import { HAZARD_LAYERS, MapView } from './MapView'
import { About, Terms } from './Pages'
import { decodeState, encodeState } from './query'
import type { Manifest, Query } from './types'

const DATA = `${import.meta.env.BASE_URL}data`
const MAX_ROWS = 50000
const LIMIT = 200

type Sheet = 'munis' | 'cond' | 'list' | 'detail' | null
interface Result { ms: number; total: number; count: number; fullCount: number; excluded: number; condCount: number; geojson: GeoJSON.FeatureCollection; top: Row[] }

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
        // 徒歩分（OSM）がまだ入っていないデータでは、既定の条件を直線距離に置き換える
        if (!new URLSearchParams(location.search).get('q') && m.munis.every(x => (x.nodata?.walk_station ?? 0) > 0.99)) {
          setQuery(q => ({ ...q, groups: q.groups.map(g => ({ ...g, conds: g.conds.map(c => c.key === 'walk_station' ? { ...c, key: 'station_m', value: 800 } : c) })),
            sort: q.sort.map(k => k.key === 'walk_station' ? { ...k, key: 'station_m' } : k) }))
        }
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
  const prefs = [...new Set(manifest.munis.map(m => m.pref))]
  const sortCol = query.sort[0]?.key

  return (
    <div className="app">
      <header className="top">
        <strong className="brand">土地探し</strong>
        {manifest.demo && <span className="demo" title="値はすべて架空です">デモデータ</span>}
        <button type="button" onClick={() => setSheet(sheet === 'munis' ? null : 'munis')}>
          {munis.length ? manifest.munis.filter(m => munis.includes(m.code)).map(m => m.name).join('・') : '市区町村を選ぶ'}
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
            <div>
              <h2>市区町村を選ぶ</h2>
              <p className="small">複数選べます（合計5万メッシュまで）。選択中: {selectedRows.toLocaleString()} メッシュ</p>
              {selectedRows > MAX_ROWS && <p className="warn">5万メッシュを超えています。選ぶ数を減らしてください。</p>}
              {prefs.map(p => (
                <fieldset key={p} className="group"><legend>{p}</legend>
                  {manifest.munis.filter(m => m.pref === p).map(m => (
                    <label key={m.code} className="check">
                      <input type="checkbox" checked={munis.includes(m.code)} onChange={e => setMunis(e.target.checked ? [...munis, m.code] : munis.filter(c => c !== m.code))} />
                      {m.name} <span className="small">{m.rows.toLocaleString()}メッシュ・{Math.round(m.bytes / 1024)}KB</span>
                    </label>
                  ))}
                </fieldset>
              ))}
              {munis.length > 0 && loaded !== key && selectedRows <= MAX_ROWS && <p className="small">読み込み中… {Math.round(progress / 1024)}KB</p>}
              <button type="button" disabled={!munis.length || selectedRows > MAX_ROWS} onClick={() => setSheet('list')}>この範囲で探す</button>
            </div>
          )}
          {sheet === 'cond' && <CondBuilder manifest={manifest} query={query} onChange={setQuery} />}
          {sheet === 'list' && (
            <div>
              {!munis.length ? <p>まず市区町村を選んでください。</p> : !result ? <p>計算中…</p> : (
                <>
                  <p><strong>{result.fullCount.toLocaleString()}</strong> 件が全条件に一致{query.near ? `（惜しい場所 ${(result.count - result.fullCount).toLocaleString()} 件を含め ${result.count.toLocaleString()} 件）` : ''}
                    <span className="small"> ／ 対象 {result.total.toLocaleString()} メッシュ・除外 {result.excluded.toLocaleString()}・{result.ms.toFixed(0)}ms</span></p>
                  <ol className="list">
                    {result.top.map(r => (
                      <li key={r.index}>
                        <button type="button" onClick={() => { const c = r.values.mesh; pick(r.index); import('./mesh').then(({ meshBounds }) => setFocus({ bbox: meshBounds(c), key: String(r.index) })) }}>
                          <span className="nm">{extra[r.muni]?.area?.find((a: any) => a.id === r.values.town)?.name ?? manifest.munis.find(m => m.code === r.muni)?.name}{!r.full && <em> 惜しい</em>}</span>
                          <span className="kv">{extra[r.muni]?.poi?.stations?.find((x: any) => x.id === r.values.station)?.name ?? '最寄駅'}{r.values.walk_station !== byKey.walk_station?.nodata
                            ? ` 徒歩 ${fmt(byKey.walk_station, r.values.walk_station)}` : ` 直線 ${fmt(byKey.station_m, r.values.station_m)}`}</span>
                          <span className="kv">スコア {r.score}</span>
                          <span className="kv">一致 {r.matches}/{result.condCount}</span>
                          {sortCol && byKey[sortCol] && sortCol !== 'walk_station' && <span className="kv">{byKey[sortCol].label} {fmt(byKey[sortCol], r.values[sortCol])}</span>}
                        </button>
                      </li>
                    ))}
                  </ol>
                  {result.count > LIMIT && <p className="small">上位{LIMIT}件を表示しています。地図にはすべて表示しています。</p>}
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

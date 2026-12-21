import { useState } from 'react'
import { regionOf, regionRank } from './regions'
import type { Manifest } from './types'

interface Props {
  manifest: Manifest
  munis: string[]
  onChange: (next: string[]) => void
  max: number
  selectedRows: number
  loading: number | null // 読み込み中のバイト数（読み込み中でなければ null）
  onSearch: () => void
}

// 市区町村を地域のまとまりごとに選ぶ。名前で絞り込み、まとまりごとに一括で選べる
export function MuniPicker({ manifest, munis, onChange, max, selectedRows, loading, onSearch }: Props) {
  const [filter, setFilter] = useState('')
  const regions: string[] = []
  for (const m of manifest.munis) {
    const r = regionOf(m)
    if (!regions.includes(r)) regions.push(r)
  }
  regions.sort((a, b) => regionRank(a) - regionRank(b))
  const shown = manifest.munis.filter(m => !filter || m.name.includes(filter) || regionOf(m).includes(filter))
  const toggle = (code: string, on: boolean) => onChange(on ? [...munis, code] : munis.filter(c => c !== code))

  return (
    <div>
      <h2>市区町村を選ぶ</h2>
      <p className="small">複数選べます（合計{(max / 10000).toFixed(0)}万メッシュまで）。選択中: {selectedRows.toLocaleString()} メッシュ</p>
      {selectedRows > max && <p className="warn">{(max / 10000).toFixed(0)}万メッシュを超えています。選ぶ数を減らしてください。</p>}
      <div className="pickbar">
        <input type="search" placeholder="名前で絞り込む（例: 世田谷、多摩、諏訪）" aria-label="市区町村を名前で絞り込む"
          value={filter} onChange={e => setFilter(e.target.value)} />
        {munis.length > 0 && <button type="button" className="sub" onClick={() => onChange([])}>選択を外す</button>}
      </div>
      {regions.map(r => {
        const ms = shown.filter(m => regionOf(m) === r)
        if (!ms.length) return null
        const all = manifest.munis.filter(m => regionOf(m) === r)
        const on = all.filter(m => munis.includes(m.code)).length
        const rows = all.reduce((a, m) => a + m.rows, 0)
        const rest = all.filter(m => !munis.includes(m.code)).reduce((a, m) => a + m.rows, 0)
        const canAll = selectedRows + rest <= max
        return (
          <details key={r} className="group" open={!!filter || on > 0}>
            <summary>
              <strong>{r}</strong> <span className="small">{all.length}か所・{rows.toLocaleString()}メッシュ{on ? `・${on}か所選択中` : ''}</span>
            </summary>
            <div className="pickbar">
              {on < all.length && (
                <button type="button" className="sub" disabled={!canAll} onClick={() => onChange([...munis, ...all.filter(m => !munis.includes(m.code)).map(m => m.code)])}>
                  まとめて選ぶ
                </button>
              )}
              {on > 0 && <button type="button" className="sub" onClick={() => onChange(munis.filter(c => !all.some(m => m.code === c)))}>まとめて外す</button>}
              {on < all.length && !canAll && <span className="small">合わせると{(max / 10000).toFixed(0)}万メッシュを超えるため、まとめては選べません</span>}
            </div>
            {ms.map(m => (
              <label key={m.code} className="check">
                <input type="checkbox" checked={munis.includes(m.code)} onChange={e => toggle(m.code, e.target.checked)} />
                {m.name} <span className="small">{m.rows.toLocaleString()}メッシュ</span>
              </label>
            ))}
          </details>
        )
      })}
      {loading !== null && <p className="small">読み込み中… {Math.round(loading / 1024)}KB</p>}
      <button type="button" className="go" disabled={!munis.length || selectedRows > max} onClick={onSearch}>この範囲で探す</button>
    </div>
  )
}

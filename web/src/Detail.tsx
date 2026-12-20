import { fmt } from './format'
import { meshCenter } from './mesh'
import type { Manifest, Query } from './types'

export interface Row { index: number; muni: string; values: Record<string, number>; score?: number; matches?: number; full?: number }

export function Detail({ manifest, row, query, poi, area }: { manifest: Manifest; row: Row; query: Query; poi: any; area: any[] }) {
  const byKey = Object.fromEntries(manifest.columns.map(c => [c.key, c]))
  const muni = manifest.munis.find(m => m.code === row.muni)
  const [lat, lon] = meshCenter(row.values.mesh)
  const station = poi?.stations?.find((s: any) => s.id === row.values.station)
  const town = area?.find((a: any) => a.id === row.values.town)
  const groups = [...new Set(manifest.columns.filter(c => c.kind !== 'id').map(c => c.group))]
  const condKeys = new Set(query.groups.flatMap(g => g.conds.map(c => c.key)))
  return (
    <div className="detail">
      <p className="warn">売出中ではありません。売却意思は不明です。空き地かどうかは判定していません。</p>
      <h2>{muni?.pref} {muni?.name} {town?.name ?? ''}</h2>
      <p className="small">100mメッシュ {String(Math.round(row.values.mesh))}（中心 北緯{lat.toFixed(5)} 東経{lon.toFixed(5)}）{town && ` ・ 集落の単位: ${town.kind}`}</p>
      {station && <p>最寄駅: {station.name}（徒歩 {fmt(byKey.walk_station, row.values.walk_station)}、直線 {fmt(byKey.station_m, row.values.station_m)}）</p>}
      {row.score !== undefined && <p>ハザードスコア <strong>{row.score}</strong> ・ 条件一致 {row.matches} 件{row.full ? '（全条件を満たす）' : '（一部のみ）'}</p>}
      {groups.map(g => (
        <section key={g}>
          <h3>{g}</h3>
          {g === '治安' && muni?.pref === '長野県' && <p className="small">長野県は乗り物盗・街頭犯罪の7罪種のみで、東京都とは指標が異なります。</p>}
          <dl>
            {manifest.columns.filter(c => c.group === g && c.kind !== 'id').map(c => (
              <div key={c.key} className={condKeys.has(c.key) ? 'hl' : ''}>
                <dt>{c.label}</dt>
                <dd>{fmt(c, row.values[c.key])}<span className="src">{manifest.sources[c.source ?? ''] ?? ''}</span></dd>
              </div>
            ))}
          </dl>
        </section>
      ))}
      <p className="small">徒歩分は100m区画の中心から道路距離80m＝1分で推計した値です。ハザード情報は参考であり、重要事項説明の代わりにはなりません。</p>
      <div className="row">
        <button type="button" onClick={() => window.print()}>印刷</button>
        <button type="button" onClick={async () => {
          const url = location.href
          try { if (navigator.share) await navigator.share({ title: '候補エリア', url }); else await navigator.clipboard.writeText(url) } catch { /* 取り消し */ }
        }}>共有</button>
      </div>
    </div>
  )
}

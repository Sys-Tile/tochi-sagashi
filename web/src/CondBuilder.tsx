import { hasNearby, nearbyOf, NEARBY_MIN, toggleNearby } from './nearby'
import type { Column, Cond, Group, Manifest, Query } from './types'

interface Props { manifest: Manifest; query: Query; onChange: (q: Query) => void }

const usable = (c: Column) => c.kind !== 'id' && c.group !== '除外'

function defaultCond(col: Column): Cond {
  if (col.kind === 'enum') return { key: col.key, op: 'in', values: [col.options![1]?.v ?? 0], nodata: 'exclude' }
  if (col.kind === 'rank' || col.kind === 'flag') return { key: col.key, op: 'le', value: 0, nodata: 'exclude' }
  return { key: col.key, op: col.better === 'high' ? 'ge' : 'le', value: col.unit === '分' ? 10 : 0, nodata: 'exclude' }
}

function CondRow({ cond, cols, empty, onChange, onRemove }: { cond: Cond; cols: Column[]; empty: Set<string>; onChange: (c: Cond) => void; onRemove: () => void }) {
  const col = cols.find(c => c.key === cond.key)!
  return (
    <div className="cond">
      <select aria-label="項目" value={cond.key} onChange={e => onChange(defaultCond(cols.find(c => c.key === e.target.value)!))}>
        {[...new Set(cols.map(c => c.group))].map(g => (
          <optgroup key={g} label={g}>{cols.filter(c => c.group === g).map(c => <option key={c.key} value={c.key}>{c.label}{empty.has(c.key) ? '（データ未整備）' : ''}</option>)}</optgroup>
        ))}
      </select>
      <div className="cond-val">
        {col.kind === 'enum' ? (
          <div className="chips">
            {col.options!.map(o => {
              const on = cond.values?.includes(o.v)
              return <button type="button" key={o.v} className={on ? 'chip on' : 'chip'} aria-pressed={on}
                onClick={() => onChange({ ...cond, values: on ? cond.values!.filter(v => v !== o.v) : [...(cond.values ?? []), o.v] })}>{o.label}</button>
            })}
          </div>
        ) : col.kind === 'rank' || col.kind === 'flag' ? (
          <select aria-label="値" value={`${cond.op}:${cond.value}`} onChange={e => { const [op, v] = e.target.value.split(':'); onChange({ ...cond, op: op as Cond['op'], value: Number(v) }) }}>
            {col.options!.map(o => <option key={`le${o.v}`} value={`le:${o.v}`}>{o.v === 0 ? o.label : `${o.label}まで`}</option>)}
            {col.options!.slice(1).map(o => <option key={`ge${o.v}`} value={`ge:${o.v}`}>{o.label}以上（該当を探す）</option>)}
          </select>
        ) : (
          <>
            <input aria-label="数値" type="number" inputMode="numeric" value={cond.value ?? 0} onChange={e => onChange({ ...cond, value: Number(e.target.value) })} />
            <span className="unit">{col.unit}</span>
            <select aria-label="以下・以上" value={cond.op} onChange={e => onChange({ ...cond, op: e.target.value as Cond['op'] })}>
              <option value="le">以下</option><option value="ge">以上</option>
            </select>
          </>
        )}
      </div>
      <div className="cond-foot">
        <label className="small"><input type="checkbox" checked={cond.nodata === 'include'} onChange={e => onChange({ ...cond, nodata: e.target.checked ? 'include' : 'exclude' })} /> データなしも含める</label>
        <button type="button" className="link" onClick={onRemove}>この条件を削除</button>
      </div>
    </div>
  )
}

function Op({ value, onChange, label }: { value: 'and' | 'or'; onChange: (v: 'and' | 'or') => void; label: string }) {
  return (
    <div className="seg" role="radiogroup" aria-label={label}>
      <button type="button" role="radio" aria-checked={value === 'and'} className={value === 'and' ? 'on' : ''} onClick={() => onChange('and')}>すべて満たす（AND）</button>
      <button type="button" role="radio" aria-checked={value === 'or'} className={value === 'or' ? 'on' : ''} onClick={() => onChange('or')}>どれかを満たす（OR）</button>
    </div>
  )
}

export function CondBuilder({ manifest, query, onChange }: Props) {
  const cols = manifest.columns.filter(usable)
  // 選べる全市区町村で「データなし」の列（まだデータを入れていない項目）
  const empty = new Set(cols.filter(c => manifest.munis.length > 0 && manifest.munis.every(m => (m.nodata?.[c.key] ?? 0) > 0.99)).map(c => c.key))
  const setGroup = (i: number, g: Group) => onChange({ ...query, groups: query.groups.map((x, j) => (j === i ? g : x)) })
  const sortable = [{ key: '_score', label: 'ハザードスコア' }, { key: '_matches', label: '条件一致数' }, ...cols.filter(c => c.kind === 'number' || c.kind === 'rank').map(c => ({ key: c.key, label: c.label }))]
  const nearby = nearbyOf(manifest)
  const hazards = manifest.columns.filter(c => c.points)
  return (
    <div className="builder">
      <h3>グループ同士のつなぎ方</h3>
      <Op label="グループ同士" value={query.op} onChange={op => onChange({ ...query, op })} />
      {query.groups.map((g, i) => (
        <fieldset key={i} className="group">
          <legend>グループ {i + 1}</legend>
          <Op label={`グループ${i + 1}の中`} value={g.op} onChange={op => setGroup(i, { ...g, op })} />
          {g.conds.map((c, j) => (
            <CondRow key={j} cond={c} cols={cols} empty={empty}
              onChange={nc => setGroup(i, { ...g, conds: g.conds.map((x, k) => (k === j ? nc : x)) })}
              onRemove={() => setGroup(i, { ...g, conds: g.conds.filter((_, k) => k !== j) })} />
          ))}
          {nearby.length > 0 && (
            <div className="nearby" role="group" aria-label={`グループ${i + 1}に近所の施設を追加`}>
              <span className="small">近所にほしい施設（徒歩{NEARBY_MIN}分以内）</span>
              <div className="chips">
                {nearby.map(n => {
                  const on = hasNearby(g, n.key)
                  return <button type="button" key={n.key} className={on ? 'chip on' : 'chip'} aria-pressed={on} onClick={() => setGroup(i, toggleNearby(g, n.key))}>{n.label}</button>
                })}
              </div>
            </div>
          )}
          <div className="row">
            <button type="button" onClick={() => setGroup(i, { ...g, conds: [...g.conds, defaultCond(cols.find(c => c.key === 'flood_depth') ?? cols[0])] })}>＋ 条件を追加</button>
            <button type="button" className="link" onClick={() => onChange({ ...query, groups: query.groups.filter((_, k) => k !== i) })}>グループを削除</button>
          </div>
        </fieldset>
      ))}
      <button type="button" onClick={() => onChange({ ...query, groups: [...query.groups, { op: 'and', conds: [] }] })}>＋ グループを追加</button>

      <h3>除外する土地（既定でオン）</h3>
      {manifest.default_excludes.map(e => (
        <label key={e.label} className="check"><input type="checkbox" checked={query.excludes[e.label] ?? true}
          onChange={ev => onChange({ ...query, excludes: { ...query.excludes, [e.label]: ev.target.checked } })} /> {e.label}</label>
      ))}

      <h3>並べ替え</h3>
      {[0, 1].map(k => {
        const s = query.sort[k]
        return (
          <div className="row" key={k}>
            <span className="small">第{k + 1}キー</span>
            <select aria-label={`第${k + 1}キー`} value={s?.key ?? ''} onChange={e => {
              const sort = [...query.sort]
              if (e.target.value) sort[k] = { key: e.target.value, dir: s?.dir ?? (e.target.value === '_matches' ? 'desc' : 'asc') }
              else sort.splice(k, 1)
              onChange({ ...query, sort: sort.filter(Boolean) })
            }}>
              {k > 0 && <option value="">なし</option>}
              {sortable.map(o => <option key={o.key} value={o.key}>{o.label}</option>)}
            </select>
            {s && <select aria-label="向き" value={s.dir} onChange={e => onChange({ ...query, sort: query.sort.map((x, j) => (j === k ? { ...x, dir: e.target.value as 'asc' | 'desc' } : x)) })}>
              <option value="asc">小さい順</option><option value="desc">大きい順</option>
            </select>}
          </div>
        )
      })}
      <label className="check"><input type="checkbox" checked={query.near} onChange={e => onChange({ ...query, near: e.target.checked })} /> 全部は満たさないが惜しい場所も表示する（地図では斜線）</label>

      <details>
        <summary>ハザードスコアの重み</summary>
        <p className="small">各項目をランクに応じて0〜3点に換算し、重みを掛けて合計します。独自の目安であり、安全性を保証するものではありません。</p>
        {hazards.map(h => (
          <label key={h.key} className="weight">{h.label}
            <input type="range" min={0} max={3} step={0.5} value={query.weights[h.key] ?? 1}
              onChange={e => onChange({ ...query, weights: { ...query.weights, [h.key]: Number(e.target.value) } })} />
            <span>×{query.weights[h.key] ?? 1}</span>
          </label>
        ))}
      </details>
    </div>
  )
}

import { describe, expect, it } from 'vitest'
import manifestJson from '../public/data/manifest.json'
import { cleanQuery, decodeState, DEFAULT_QUERY, encodeState, fitQuery } from './query'
import { RURAL_QUERY } from './regions'
import type { Manifest } from './types'

const manifest = manifestJson as unknown as Manifest
const url = (q: unknown, m = '13112') => `?m=${encodeURIComponent(m)}&q=${btoa(JSON.stringify(q)).replace(/\+/g, '-').replace(/\//g, '_')}`

describe('共有URL', () => {
  it('正しい条件はそのまま往復する', () => {
    for (const q of [DEFAULT_QUERY, RURAL_QUERY, { ...DEFAULT_QUERY, near: true, weights: { flood_depth: 2.5 }, excludes: { [manifest.default_excludes[0].label]: false },
      groups: [{ op: 'and' as const, conds: [{ key: 'zoning', op: 'in' as const, values: [1, 2], nodata: 'include' as const }] }] }]) {
      const d = decodeState(encodeState(['13112', '13101'], q))
      expect(d.munis).toEqual(['13112', '13101'])
      expect(fitQuery(d.query, manifest)).toEqual(q)
    }
  })
  it('市区町村コード以外の文字列と重複を捨てる', () => {
    expect(decodeState('?m=13112,13112,../../x,1311,131122,%0a13101').munis).toEqual(['13112'])
  })
  it('壊れた形は既定に戻すか捨てる', () => {
    for (const q of [null, 1, 'x', []]) expect(decodeState(url(q)).query).toEqual(DEFAULT_QUERY)
    expect(decodeState('?q=%%%').query).toEqual(DEFAULT_QUERY)
    const q = decodeState(url({ groups: [null, { conds: null }, { op: 'x', conds: [null, { key: 'flood_depth' }, { key: 'flood_depth', op: 'le', value: '1' }] }], sort: null, weights: { flood_depth: 1e9 }, excludes: 3 })).query
    expect(q.groups).toEqual([{ op: 'and', conds: [] }, { op: 'and', conds: [] }])
    expect(q.sort).toEqual(DEFAULT_QUERY.sort)
    expect(q.weights).toEqual({ flood_depth: 3 })
    expect(q.excludes).toEqual({})
  })
  it('条件の数に上限がある', () => {
    const conds = Array.from({ length: 150 }, () => ({ key: 'flood_depth', op: 'le', value: 1 }))
    const q = cleanQuery({ groups: Array.from({ length: 50 }, () => ({ op: 'and', conds })) })
    expect(q.groups.length).toBe(20)
    expect(q.groups.reduce((a, g) => a + g.conds.length, 0)).toBe(200)
  })
  it('データに無い列や種類の合わない条件を捨てる', () => {
    const c = (key: string, op = 'le') => ({ key, op, value: 1, values: [1] })
    const q = fitQuery(cleanQuery({ groups: [{ op: 'and', conds: [c('constructor'), c('nope'), c('mesh'), c('zoning'), c('flood_depth', 'in'), c('flood_depth')] }],
      sort: [{ key: '__proto__' }, { key: '_score' }], weights: { toString: 1 }, excludes: { x: true } }), manifest)
    expect(q.groups[0].conds.map(x => x.key)).toEqual(['flood_depth'])
    expect(q.sort.map(s => s.key)).toEqual(['_score'])
    expect(q.weights).toEqual({})
    expect(q.excludes).toEqual({})
  })
})

import { describe, expect, it } from 'vitest'
import { run } from './engine'
import { meshBounds } from './mesh'
import type { Column, Query, Store } from './types'

const cols: Column[] = [
  { key: 'mesh', label: '', group: 'id', file: 'mesh', type: 'float64', kind: 'id' },
  { key: 'walk', label: '', group: '', file: 'osm', type: 'uint8', kind: 'number', nodata: 255 },
  { key: 'flood', label: '', group: '', file: 'mesh', type: 'uint8', kind: 'rank', nodata: 255, points: [0, 1, 2, 3, 3] },
  { key: 'park', label: '', group: '', file: 'osm', type: 'uint8', kind: 'flag', nodata: 255 },
]
const store: Store = {
  rows: 5,
  cols: {
    mesh: new Float64Array([1, 2, 3, 4, 5]),
    walk: Uint8Array.from([5, 12, 8, 255, 3]),
    flood: Uint8Array.from([0, 0, 3, 0, 255]),
    park: Uint8Array.from([0, 0, 0, 0, 1]),
  },
}
const ex = [{ key: 'park', values: [1], label: '公園' }]
const q = (over: Partial<Query>): Query => ({ op: 'and', groups: [], excludes: {}, weights: {}, sort: [], near: false, ...over })

describe('engine', () => {
  it('AND across groups, nodata excluded by default, park excluded', () => {
    const r = run(cols, ex, store, q({
      groups: [
        { op: 'and', conds: [{ key: 'walk', op: 'le', value: 10, nodata: 'exclude' }] },
        { op: 'and', conds: [{ key: 'flood', op: 'le', value: 1, nodata: 'exclude' }] },
      ],
    }))
    expect(Array.from(r.order)).toEqual([0])
    expect(r.excluded).toBe(1)
  })
  it('OR group and nodata include', () => {
    const r = run(cols, ex, store, q({
      excludes: { 公園: false },
      groups: [{ op: 'or', conds: [
        { key: 'walk', op: 'le', value: 6, nodata: 'exclude' },
        { key: 'flood', op: 'ge', value: 3, nodata: 'include' },
      ] }],
    }))
    expect(Array.from(r.order).sort()).toEqual([0, 2, 4])
  })
  it('near mode keeps partial matches after full ones, sort with nodata last', () => {
    const r = run(cols, ex, store, q({
      near: true,
      groups: [{ op: 'and', conds: [
        { key: 'walk', op: 'le', value: 10, nodata: 'exclude' },
        { key: 'flood', op: 'le', value: 0, nodata: 'exclude' },
      ] }],
      sort: [{ key: 'walk', dir: 'asc' }],
    }))
    expect(Array.from(r.order)).toEqual([0, 2, 1, 3])
    expect(r.full[0]).toBe(1)
    expect(r.full[2]).toBe(0)
  })
  it('hazard score with weights', () => {
    const r = run(cols, [], store, q({ weights: { flood: 2 }, sort: [{ key: '_score', dir: 'desc' }] }))
    expect(r.score[2]).toBe(6)
    expect(r.order[0]).toBe(2)
  })
})

describe('mesh', () => {
  it('matches python (Tokyo station 5339461173)', () => {
    const [s, w, n, e] = meshBounds(5339461173)
    expect(s <= 35.681236 && 35.681236 < n).toBe(true)
    expect(w <= 139.767125 && 139.767125 < e).toBe(true)
  })
})

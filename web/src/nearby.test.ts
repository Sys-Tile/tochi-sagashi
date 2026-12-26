import { describe, expect, it } from 'vitest'
import { hasNearby, nearbyInQuery, nearbyOf, toggleNearby } from './nearby'
import { DEFAULT_QUERY } from './query'
import type { Manifest } from './types'

describe('近所の施設', () => {
  it('押すと徒歩10分以内の条件が入り、もう一度押すと外れる', () => {
    const g = DEFAULT_QUERY.groups[1]
    const on = toggleNearby(g, 'walk_shrine')
    expect(on.conds.at(-1)).toEqual({ key: 'walk_shrine', op: 'le', value: 10, nodata: 'exclude' })
    expect(on.conds.length).toBe(g.conds.length + 1)
    expect(hasNearby(on, 'walk_shrine')).toBe(true)
    expect(toggleNearby(on, 'walk_shrine')).toEqual(g)
    expect(nearbyInQuery({ ...DEFAULT_QUERY, groups: [on] })).toEqual(['walk_shrine'])
  })
  it('列が無い施設と、データが入っていない施設は出さない', () => {
    const m = { columns: [{ key: 'walk_shrine' }, { key: 'walk_cafe' }], munis: [{ nodata: { walk_shrine: 0.1, walk_cafe: 1 } }] } as unknown as Manifest
    expect(nearbyOf(m).map(n => n.key)).toEqual(['walk_shrine'])
  })
})

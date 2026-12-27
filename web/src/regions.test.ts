import { describe, expect, it } from 'vitest'
import manifest from '../public/data/manifest.json'
import { regionOf } from './regions'

describe('regionOf', () => {
  it('政令市の区は市のまとまりに入る', () => {
    expect(regionOf({ code: '14104', pref: '神奈川県', name: '横浜市中区' })).toBe('神奈川県 横浜市')
    expect(regionOf({ code: '11107', pref: '埼玉県', name: 'さいたま市浦和区' })).toBe('埼玉県 さいたま市')
  })
  it('県が違う同名・似た名前は混ざらない', () => {
    expect(regionOf({ code: '20364', pref: '長野県', name: '富士見町' })).toBe('長野県')
    expect(regionOf({ code: '13206', pref: '東京都', name: '府中市' })).toBe('東京都 北多摩')
  })
  it('公開データの神奈川県・埼玉県はすべて地域に入る', () => {
    const left = manifest.munis.filter(m => (m.pref === '神奈川県' || m.pref === '埼玉県') && regionOf(m) === m.pref)
    expect(left.map(m => m.name)).toEqual([])
  })
})

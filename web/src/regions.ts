import type { Query } from './types'
import { DEFAULT_QUERY } from './query'

// 市区町村を選ぶ画面のまとまり（不動産でよく使う地域区分）。ここに無い市区町村は都道府県名のまとまりに入る
const REGIONS: { name: string; codes: string[] }[] = [
  { name: '東京都 都心', codes: ['13101', '13102', '13103', '13104', '13105', '13113'] },
  { name: '東京都 城南', codes: ['13109', '13110', '13111', '13112'] },
  { name: '東京都 城西', codes: ['13114', '13115', '13120'] },
  { name: '東京都 城北', codes: ['13116', '13117', '13119'] },
  { name: '東京都 城東', codes: ['13106', '13107', '13108', '13118', '13121', '13122', '13123'] },
  { name: '東京都 北多摩', codes: ['13202', '13203', '13204', '13206', '13207', '13208', '13210', '13211', '13213', '13214', '13215', '13219', '13220', '13221', '13222', '13223', '13229'] },
  { name: '東京都 南多摩', codes: ['13201', '13209', '13212', '13224', '13225'] },
  { name: '東京都 西多摩', codes: ['13205', '13218', '13227', '13228', '13303', '13305', '13307', '13308'] },
  { name: '長野県 諏訪', codes: ['20204', '20206', '20214', '20361', '20362', '20363'] },
  { name: '長野県 上伊那', codes: ['20209', '20210', '20382', '20383', '20384', '20385', '20386', '20388'] },
]

export function regionRank(name: string): number {
  const i = REGIONS.findIndex(r => r.name === name)
  return i < 0 ? REGIONS.length : i
}

export function regionOf(m: { code: string; pref: string }): string {
  return REGIONS.find(r => r.codes.includes(m.code))?.name ?? m.pref
}

// 「長野だけ」を選んだときは、駅から遠い場所が多いので初期条件を変える
export type Area = 'city' | 'rural'
export function areaOf(munis: { code: string; pref: string }[]): Area {
  return munis.length > 0 && munis.every(m => m.pref === '長野県') ? 'rural' : 'city'
}

export const RURAL_QUERY: Query = {
  ...DEFAULT_QUERY,
  groups: [
    { op: 'or', conds: [
      { key: 'walk_station', op: 'le', value: 20, nodata: 'exclude' },
      { key: 'walk_super', op: 'le', value: 15, nodata: 'exclude' },
    ] },
    DEFAULT_QUERY.groups[1],
  ],
  sort: [{ key: '_score', dir: 'asc' }, { key: 'walk_super', dir: 'asc' }],
}

export function defaultQueryFor(area: Area): Query {
  return area === 'rural' ? RURAL_QUERY : DEFAULT_QUERY
}

export function sameQuery(a: Query, b: Query): boolean {
  return JSON.stringify(a) === JSON.stringify(b)
}

import type { Query } from './types'
import { DEFAULT_QUERY } from './query'

// 市区町村を選ぶ画面のまとまり（不動産でよく使う地域区分）。ここに無い市区町村は都道府県名のまとまりに入る
// codes はコードで、names は名前（政令市は「横浜市」のように市の名前で区をまとめる）で指定する
const REGIONS: { name: string; codes?: string[]; names?: string[] }[] = [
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
  { name: '埼玉県 さいたま市', names: ['さいたま市'] },
  { name: '埼玉県 県南', names: ['川口市', '蕨市', '戸田市', '朝霞市', '志木市', '和光市', '新座市', '富士見市', 'ふじみ野市', '三芳町'] },
  { name: '埼玉県 東部', names: ['草加市', '越谷市', '八潮市', '三郷市', '吉川市', '松伏町', '春日部市', '杉戸町', '宮代町', '久喜市', '幸手市', '蓮田市', '白岡市', '加須市', '羽生市'] },
  { name: '埼玉県 県央', names: ['上尾市', '桶川市', '北本市', '鴻巣市', '伊奈町'] },
  { name: '埼玉県 西部', names: ['川越市', '所沢市', '狭山市', '入間市', '飯能市', '日高市', '坂戸市', '鶴ヶ島市', '毛呂山町', '越生町'] },
  { name: '埼玉県 比企', names: ['東松山市', '滑川町', '嵐山町', '小川町', '川島町', '吉見町', '鳩山町', 'ときがわ町', '東秩父村'] },
  { name: '埼玉県 北部', names: ['熊谷市', '行田市', '本庄市', '深谷市', '美里町', '神川町', '上里町', '寄居町'] },
  { name: '埼玉県 秩父', names: ['秩父市', '横瀬町', '皆野町', '長瀞町', '小鹿野町'] },
  { name: '神奈川県 横浜市', names: ['横浜市'] },
  { name: '神奈川県 川崎市', names: ['川崎市'] },
  { name: '神奈川県 相模原市', names: ['相模原市'] },
  { name: '神奈川県 横須賀・三浦', names: ['横須賀市', '鎌倉市', '逗子市', '三浦市', '葉山町'] },
  { name: '神奈川県 湘南', names: ['藤沢市', '茅ヶ崎市', '平塚市', '寒川町', '大磯町', '二宮町'] },
  { name: '神奈川県 県央', names: ['厚木市', '大和市', '海老名市', '座間市', '綾瀬市', '愛川町', '清川村'] },
  { name: '神奈川県 県西', names: ['小田原市', '秦野市', '伊勢原市', '南足柄市', '中井町', '大井町', '松田町', '山北町', '開成町', '箱根町', '真鶴町', '湯河原町'] },
]

export function regionRank(name: string): number {
  const i = REGIONS.findIndex(r => r.name === name)
  return i < 0 ? REGIONS.length : i
}

// 政令市の区は「横浜市中区」のような名前なので、市の名前で始まるかで判定する
const norm = (s: string) => s.replace(/ケ/g, 'ヶ')
export function regionOf(m: { code: string; pref: string; name?: string }): string {
  const n = norm(m.name ?? '')
  return REGIONS.find(r => r.codes?.includes(m.code)
    || (n !== '' && r.name.startsWith(m.pref) && r.names?.some(x => n === norm(x) || (x.endsWith('市') && n.startsWith(norm(x))))))?.name ?? m.pref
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

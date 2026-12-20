import type { Query } from './types'

export const DEFAULT_QUERY: Query = {
  op: 'and',
  groups: [
    { op: 'or', conds: [
      { key: 'walk_station', op: 'le', value: 10, nodata: 'exclude' },
      { key: 'station_users', op: 'ge', value: 50000, nodata: 'exclude' },
    ] },
    { op: 'and', conds: [
      { key: 'flood_depth', op: 'le', value: 1, nodata: 'exclude' },
      { key: 'sediment', op: 'le', value: 0, nodata: 'exclude' },
    ] },
  ],
  excludes: {},
  weights: {},
  sort: [{ key: '_score', dir: 'asc' }, { key: 'walk_station', dir: 'asc' }],
  near: false,
}

// URL（?m=市区町村&q=条件）に載せて共有・ブックマークできるようにする
function b64url(s: string) {
  return btoa(String.fromCharCode(...new TextEncoder().encode(s))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}
function unb64url(s: string) {
  const b = atob(s.replace(/-/g, '+').replace(/_/g, '/'))
  return new TextDecoder().decode(Uint8Array.from(b, c => c.charCodeAt(0)))
}

export function encodeState(munis: string[], q: Query): string {
  const p = new URLSearchParams()
  if (munis.length) p.set('m', munis.join(','))
  p.set('q', b64url(JSON.stringify(q)))
  return '?' + p.toString()
}

export function decodeState(search: string): { munis: string[]; query: Query } {
  const p = new URLSearchParams(search)
  const munis = (p.get('m') ?? '').split(',').filter(Boolean)
  let query = DEFAULT_QUERY
  const q = p.get('q')
  if (q) {
    try { query = { ...DEFAULT_QUERY, ...JSON.parse(unb64url(q)) } } catch { /* 壊れたURLは既定に戻す */ }
  }
  return { munis, query }
}

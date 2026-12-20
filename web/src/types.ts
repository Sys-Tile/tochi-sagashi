export type ColType = 'uint8' | 'uint16' | 'uint32' | 'float64'
export type Kind = 'id' | 'rank' | 'flag' | 'enum' | 'number'

export interface Option { v: number; label: string }

export interface Column {
  key: string
  label: string
  group: string
  file: 'mesh' | 'osm'
  type: ColType
  kind: Kind
  nodata?: number
  options?: Option[]
  points?: number[]
  unit?: string
  scale?: number
  better?: 'low' | 'high'
  source?: string
}

export interface MuniEntry {
  code: string
  name: string
  pref: string
  rows: number
  bbox: [number, number, number, number] // south, west, north, east
  bytes: number
  nodata: Record<string, number>
}

export interface Manifest {
  version: string
  created: string
  demo: boolean
  base: string
  columns: Column[]
  default_excludes: { key: string; values: number[]; label: string }[]
  sources: Record<string, string>
  data_dates: Record<string, string>
  munis: MuniEntry[]
}

export type CondOp = 'le' | 'ge' | 'in'

export interface Cond {
  key: string
  op: CondOp
  value?: number // 表示単位（scale 適用前）
  values?: number[]
  nodata: 'exclude' | 'include'
}

export interface Group { op: 'and' | 'or'; conds: Cond[] }

export interface SortKey { key: string; dir: 'asc' | 'desc' } // key: 列名 | _score | _matches

export interface Query {
  op: 'and' | 'or'
  groups: Group[]
  excludes: Record<string, boolean> // default_excludes の label → 有効か
  weights: Record<string, number> // ハザード列の重み（既定1）
  sort: SortKey[]
  near: boolean // 全部は満たさないが1つ以上満たすメッシュも出す
}

export type TypedCol = Uint8Array | Uint16Array | Uint32Array | Float64Array

export interface Store {
  rows: number
  cols: Record<string, TypedCol>
}

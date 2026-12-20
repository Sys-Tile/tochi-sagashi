// 100mメッシュコード（10桁）→ 範囲。batch/landbatch/mesh.py と同じ計算。
export function meshBounds(code: number): [number, number, number, number] {
  const t = Math.round(code).toString().padStart(10, '0')
  const d = (a: number, b: number) => Number(t.slice(a, b))
  const row = d(0, 2) * 800 + d(4, 5) * 100 + d(6, 7) * 10 + d(8, 9)
  const col = d(2, 4) * 800 + d(5, 6) * 100 + d(7, 8) * 10 + d(9, 10)
  const s = row / 1200, w = 100 + col / 800
  return [s, w, s + 1 / 1200, w + 1 / 800] // south, west, north, east
}

export function meshCenter(code: number): [number, number] {
  const [s, w, n, e] = meshBounds(code)
  return [(s + n) / 2, (w + e) / 2]
}

import * as maplibregl from 'maplibre-gl'
import type { GeoJSONSource, Map as MLMap, MapLayerMouseEvent } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import mlWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import { useEffect, useRef } from 'react'
import type { MuniEntry } from './types'

// ハザードマップポータルのオープンデータタイル（提供元から直接読む）
// 出典: https://disaportal.gsi.go.jp/hazardmapportal/hazardmap/copyright/opendata.html
export const HAZARD_LAYERS = [
  { id: 'flood', label: '洪水（想定最大）', url: 'https://disaportaldata.gsi.go.jp/raster/01_flood_l2_shinsuishin_data/{z}/{x}/{y}.png' },
  { id: 'dosha1', label: '土石流', url: 'https://disaportaldata.gsi.go.jp/raster/05_dosekiryukeikaikuiki/{z}/{x}/{y}.png' },
  { id: 'dosha2', label: '急傾斜地', url: 'https://disaportaldata.gsi.go.jp/raster/05_kyukeishakeikaikuiki/{z}/{x}/{y}.png' },
  { id: 'dosha3', label: '地すべり', url: 'https://disaportaldata.gsi.go.jp/raster/05_jisuberikeikaikuiki/{z}/{x}/{y}.png' },
  { id: 'tsunami', label: '津波', url: 'https://disaportaldata.gsi.go.jp/raster/04_tsunami_newlegend_data/{z}/{x}/{y}.png' },
  { id: 'takashio', label: '高潮', url: 'https://disaportaldata.gsi.go.jp/raster/03_hightide_l2_shinsuishin_data/{z}/{x}/{y}.png' },
]

// バンドル後も地図の描画用ワーカーを読めるように URL を明示する
maplibregl.setWorkerUrl(mlWorkerUrl)

const EMPTY = { type: 'FeatureCollection', features: [] } as GeoJSON.FeatureCollection

function hatch(): ImageData {
  const s = 8, c = document.createElement('canvas')
  c.width = c.height = s
  const g = c.getContext('2d')!
  g.strokeStyle = '#e8590c'; g.lineWidth = 2
  g.beginPath(); g.moveTo(0, s); g.lineTo(s, 0); g.moveTo(-2, 2); g.lineTo(2, -2); g.moveTo(s - 2, s + 2); g.lineTo(s + 2, s - 2); g.stroke()
  return g.getImageData(0, 0, s, s)
}

interface Props {
  geojson: GeoJSON.FeatureCollection | null
  hazard: string | null
  focus: { bbox: [number, number, number, number]; key: string } | null
  selected: number | null
  munis: MuniEntry[]
  onPick: (index: number) => void
}

export function MapView({ geojson, hazard, focus, selected, onPick }: Props) {
  const el = useRef<HTMLDivElement>(null)
  const map = useRef<MLMap | null>(null)
  const ready = useRef(false)
  const pending = useRef<() => void>(() => {})
  const pickRef = useRef(onPick)
  pickRef.current = onPick

  useEffect(() => {
    const m = new maplibregl.Map({
      container: el.current!,
      style: {
        version: 8,
        sources: {
          gsi: {
            type: 'raster', tileSize: 256, maxzoom: 18,
            tiles: ['https://cyberjapandata.gsi.go.jp/xyz/pale/{z}/{x}/{y}.png'],
            attribution: '<a href="https://maps.gsi.go.jp/development/ichiran.html" target="_blank" rel="noopener">地理院タイル</a>に候補エリアを追記して掲載',
          },
          ...Object.fromEntries(HAZARD_LAYERS.map(h => [h.id, {
            type: 'raster' as const, tileSize: 256, maxzoom: 17, tiles: [h.url],
            attribution: '<a href="https://disaportal.gsi.go.jp/" target="_blank" rel="noopener">ハザードマップポータルサイト</a>',
          }])),
          cells: { type: 'geojson', data: EMPTY },
        },
        layers: [
          // 背景は白黒にして、高速道路などの緑色と候補の色が重ならないようにする
          { id: 'gsi', type: 'raster', source: 'gsi', paint: { 'raster-saturation': -1, 'raster-contrast': -0.15 } },
          ...HAZARD_LAYERS.map(h => ({ id: h.id, type: 'raster' as const, source: h.id, paint: { 'raster-opacity': 0.7 }, layout: { visibility: 'none' as const } })),
        ],
      },
      center: [139.64, 35.64], zoom: 11, attributionControl: { compact: true },
    })
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right')
    m.addControl(new maplibregl.GeolocateControl({}), 'top-right')
    m.on('load', () => {
      m.addImage('hatch', hatch())
      m.addLayer({
        id: 'cells-full', type: 'fill', source: 'cells', filter: ['==', ['get', 'full'], 1],
        paint: {
          // ハザードスコアが低い（良い）ほど濃い青
          'fill-color': ['interpolate', ['linear'], ['get', 'score'], 0, '#0b3d91', 3, '#3d7fd6', 8, '#9ec5f0'],
          'fill-opacity': 0.75,
        },
      })
      m.addLayer({ id: 'cells-near', type: 'fill', source: 'cells', filter: ['==', ['get', 'full'], 0], paint: { 'fill-pattern': 'hatch', 'fill-opacity': 0.9 } })
      // 寄ったときはメッシュの境目を白線で区切る
      m.addLayer({
        id: 'cells-edge', type: 'line', source: 'cells', minzoom: 14,
        paint: { 'line-color': '#fff', 'line-width': 0.6, 'line-opacity': 0.8 },
      })
      m.addLayer({
        id: 'cells-sel', type: 'line', source: 'cells', filter: ['==', ['get', 'i'], -1],
        paint: { 'line-color': '#111', 'line-width': 3 },
      })
      for (const id of ['cells-full', 'cells-near']) {
        m.on('click', id, (e: MapLayerMouseEvent) => { const f = e.features?.[0]; if (f) pickRef.current(f.properties!.i as number) })
        m.on('mouseenter', id, () => { m.getCanvas().style.cursor = 'pointer' })
        m.on('mouseleave', id, () => { m.getCanvas().style.cursor = '' })
      }
      ready.current = true
      pending.current()
    })
    map.current = m
    return () => m.remove()
  }, [])

  const whenReady = (f: () => void) => { if (ready.current) f(); else { const prev = pending.current; pending.current = () => { prev(); f() } } }

  useEffect(() => whenReady(() => (map.current!.getSource('cells') as GeoJSONSource).setData(geojson ?? EMPTY)), [geojson])
  useEffect(() => whenReady(() => {
    for (const h of HAZARD_LAYERS) map.current!.setLayoutProperty(h.id, 'visibility', h.id === hazard ? 'visible' : 'none')
  }), [hazard])
  useEffect(() => {
    if (!focus) return
    const [s, w, n, e] = focus.bbox
    whenReady(() => map.current!.fitBounds([[w, s], [e, n]], { padding: 40, maxZoom: 16, duration: 600 }))
  }, [focus?.key])
  useEffect(() => whenReady(() => map.current!.setFilter('cells-sel', ['==', ['get', 'i'], selected ?? -1])), [selected])

  return (
    <div className="map">
      <div ref={el} className="mapcanvas" />
      <div className="maplegend" aria-label="地図の凡例">
        <span><i className="sw full" />条件に一致</span>
        <span><i className="sw near" />惜しい場所</span>
      </div>
    </div>
  )
}

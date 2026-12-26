export function drawChart(canvas, rows, index, j) {
  if (!canvas) return
  const w = canvas.clientWidth,
    h = canvas.clientHeight,
    dpr = Math.min(2, window.devicePixelRatio || 1)
  if (!w || !h) return
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr)
    canvas.height = Math.round(h * dpr)
  }
  const c = canvas.getContext('2d', { willReadFrequently: true })
  c.setTransform(dpr, 0, 0, dpr, 0, 0)
  c.clearRect(0, 0, w, h)
  const series = ['q', 'target'].map((k) =>
    rows.map((f) => (Number.isFinite(f[k]?.[j]) ? (f[k][j] * 180) / Math.PI : null)),
  )
  const points = series.flat().filter(Number.isFinite)
  c.font = '600 11px "DM Sans", sans-serif'
  c.textAlign = 'center'
  c.fillStyle = '#68686e'
  if (!points.length) {
    c.fillText('暂无有效角度', w / 2, h / 2)
    return
  }
  const min = Math.min(0, ...points),
    max = Math.max(0, ...points)
  const step = Math.max(0.1, Math.ceil(((max - min) * 10) / 3) / 10)
  const low = min,
    high = low + 3 * step
  const x = (i) => 37 + ((w - 51) * i) / Math.max(1, rows.length - 1)
  const y = (v) => h - 21 - ((h - 33) * (v - low)) / (high - low)
  c.lineWidth = 1
  c.strokeStyle = '#dddcd5'
  for (let i = 0; i <= 3; i++) {
    const n = low + i * step,
      b = y(n)
    c.textAlign = 'end'
    c.fillText(n.toFixed(step > 2 ? 0 : 1) + '°', 30, b + 4)
    c.beginPath()
    c.moveTo(37, b)
    c.lineTo(w - 13, b)
    c.stroke()
  }
  c.textAlign = 'center'
  for (let i = 0; i <= 4; i++) {
    const idx = Math.round((i * (rows.length - 1)) / 4)
    c.fillText(rows[idx].frame, x(idx), h - 3)
  }
  const shade = c.createLinearGradient(0, 0, 0, h)
  shade.addColorStop(0, '#2ed6ce60')
  shade.addColorStop(1, '#2ed6ce05')
  series.forEach((a, k) => {
    const color = k ? '#f46016' : '#008e91'
    const trace = new Path2D()
    let prev = null,
      area
    a.forEach((v, i) => {
      if (v !== null) {
        if (prev === null) {
          trace.moveTo(x(i), y(v))
          area = new Path2D()
          area.moveTo(x(i), h - 21)
        } else trace.lineTo(x(i), y(v))
        area.lineTo(x(i), y(v))
        if (!k && a[i + 1] == null) {
          area.lineTo(x(i), h - 21)
          c.fillStyle = shade
          c.fill(area)
        }
      }
      prev = v
    })
    c.strokeStyle = color
    c.lineWidth = k ? 2 : 2.4
    c.setLineDash(k ? [5, 4] : [])
    c.stroke(trace)
  })
  c.setLineDash([3, 3])
  c.lineWidth = 1.3
  c.strokeStyle = '#171720'
  c.beginPath()
  c.moveTo(x(index), 6)
  c.lineTo(x(index), h - 18)
  c.stroke()
  c.setLineDash([])
  const v = series[0][index]
  if (v !== null) {
    c.beginPath()
    c.arc(x(index), y(v), 4.5, 0, Math.PI * 2)
    c.fillStyle = '#ffd23f'
    c.fill()
    c.stroke()
  }
}

import { renderer } from './mesh.js'

let draw, canvas
self.onmessage = ({ data }) => {
  if (data.bytes) {
    canvas = data.surface
    draw = renderer(canvas, data.bytes)
    if (!draw) postMessage({ error: 'WebGL unavailable' })
    return
  }
  if (!draw) return
  const { rows, factor, hit, selected, ratio, width, height } = data
  if (canvas.width !== width) canvas.width = width
  if (canvas.height !== height) canvas.height = height
  const index = draw(rows, factor, hit, selected, ratio)
  if (hit) draw(rows, factor, null, selected, ratio)
  postMessage({ index, frame: data.frame })
}

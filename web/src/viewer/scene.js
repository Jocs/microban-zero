// CAD link transforms use the same torso-zero origins, hinge axes and order as mb.assembly.
import { label } from '../core'

import { apply, cross, mul, sub, transpose, transform } from './kinematics.js'
import { renderer } from './mesh.js'

let asset
async function fetchMesh() {
  const response = await fetch('/mesh')
  if (!response.ok) throw Error((await response.json()).error)
  return response.arrayBuffer()
}

/** @param {{moved:(a:number[])=>void,skeleton?:object[]}|null} [options] */
export function createScene(canvas, floorCanvas, overlay, joints, onSelect, onStatus, options = null) {
  let active = 0,
    worker,
    disposed = false
  function painted(frame) {
    if (!frame || disposed) return
    canvas.dataset.sampleTime = String(frame.time)
    canvas.dataset.sampleSeq = String(frame.seq)
  }
  // Keep SwiftShader / slow GPUs off the input thread. When busy, retain only the newest pose.
  function prepareMesh(canvas, bytes) {
    if (!window.OffscreenCanvas || !window.Worker || !canvas.transferControlToOffscreen) {
      const draw = renderer(canvas, bytes)
      return draw && ((rows, factor, hit) => draw(rows, factor, hit, active, ratio))
    }
    worker = new Worker(new URL('./render.js', import.meta.url), { type: 'module' })
    let busy = false,
      latest,
      click
    function send(data) {
      busy = true
      worker.postMessage(data)
    }
    function fallback() {
      worker.terminate()
      mesh = null
      canvas.style.opacity = '0'
      schedule()
    }
    worker.onerror = fallback
    worker.onmessage = (e) => {
      if (e.data.error) {
        fallback()
        return
      }
      const { index } = e.data
      onStatus('cad')
      painted(e.data.frame)
      if (index >= 0 && index < 19) onSelect(index)
      busy = false
      if (click) {
        send(click)
        click = null
      } else if (latest) {
        send(latest)
        latest = null
      }
    }
    const surface = canvas.transferControlToOffscreen()
    worker.postMessage({ bytes, surface }, [bytes.buffer, surface])
    return (rows, factor, hit) => {
      const data = {
        rows: rows.map(({ r, loc, start, count, index }) => ({ r, loc, start, count, index })),
        factor,
        frame: world?.sample,
        hit,
        selected: active,
        ratio,
        width: Math.round(width * ratio),
        height: Math.round(height * ratio),
      }
      if (!busy) send(data)
      else if (hit) click = data
      else latest = data
      return -1
    }
  }

  let orbit = -0.55,
    elevation = 0.22,
    zoom = 1,
    ratio = 1,
    width = 0,
    height = 0,
    factor = 1
  let links = [],
    mesh,
    angles = null,
    gravity = null,
    world = null,
    focus = [0, 0, 0],
    scale = 1,
    view,
    pending = 0,
    cameraDrawn = ''
  function project([x, y, z]) {
    const k = (height * 0.5 * factor) / (1 - z / 0.94)
    return [width / 2 + x * k, height / 2 - y * k]
  }
  function resize(canvas, w, h) {
    if (canvas.width !== Math.round(w * ratio) || canvas.height !== Math.round(h * ratio)) {
      canvas.width = Math.round(w * ratio)
      canvas.height = Math.round(h * ratio)
    }
  }
  function ctx(id) {
    const canvas = id === '#floor' ? floorCanvas : overlay
    resize(canvas, width, height)
    const c = canvas.getContext('2d', { willReadFrequently: true })
    c.setTransform(ratio, 0, 0, ratio, 0, 0)
    c.clearRect(0, 0, width, height)
    return c
  }
  function line(c, from, to, color, w = 1) {
    c.strokeStyle = color
    c.lineWidth = w
    c.beginPath()
    c.moveTo(...from)
    c.lineTo(...to)
    c.stroke()
  }
  function circle(c, x, y, r, color) {
    c.fillStyle = color
    c.beginPath()
    c.arc(x, y, r, 0, 2 * Math.PI)
    c.fill()
  }
  const cameraPoint = (p) => apply(view, sub(p, focus)).map((n) => n * scale)
  function floor(z) {
    const key = [width, height, orbit, elevation, factor, z.toFixed(3), ...focus, scale].join('/')
    if (cameraDrawn === key) return
    cameraDrawn = key
    const c = ctx('#floor')
    const p = (x, y) => project(cameraPoint([x, y, z]))
    const grid = c.createLinearGradient(0, height * 0.28, 0, height)
    grid.addColorStop(0, '#aaaade00')
    grid.addColorStop(1, '#b3bade43')
    if (world) {
      const step = scale < 0.4 ? 0.1 : 0.05
      const x0 = Math.round(focus[0] / step) * step
      const y0 = Math.round(focus[1] / step) * step
      const n = Math.ceil(0.58 / (step * scale))
      for (let i = -n; i <= n; i++) {
        const x = x0 + i * step,
          y = y0 + i * step
        line(c, p(x, y0 - n * step), p(x, y0 + n * step), grid, 1)
        line(c, p(x0 - n * step, y), p(x0 + n * step, y), grid, 1)
      }
      circle(c, ...p(0, 0), 5, '#ffd23f')
      c.font = 'bold 11px system-ui'
      c.fillText('起点', p(0, 0)[0] - 12, p(0, 0)[1] + 19)
      return
    }
    for (let i = -24; i <= 24; i++) {
      const x = i * 0.026
      line(c, p(x, -0.625), p(x, 0.625), grid, 0.75)
      line(c, p(-0.625, x), p(0.625, x), grid, 0.75)
    }
    const [x, y] = p(0, 0)
    const radius = height * 0.39 * zoom
    c.save()
    c.translate(x, y)
    c.scale(1, Math.max(0.15, Math.sin(elevation) + 0.11))
    const fog = c.createRadialGradient(0, 0, 0, 0, 0, radius)
    fog.addColorStop(0, '#030309ee')
    fog.addColorStop(0.62, '#090913aa')
    fog.addColorStop(1, '#09091300')
    circle(c, 0, 0, radius, fog)
    c.restore()
    c.beginPath()
    for (let i = 0; i <= 180; i++) {
      const a = (i * Math.PI) / 90
      c.lineTo(...p(0.119 * Math.cos(a), 0.119 * Math.sin(a)))
    }
    c.fillStyle = '#0e0f1e77'
    c.fill()
    c.strokeStyle = '#ffd23fac'
    c.lineWidth = 1.1
    c.stroke()
  }
  function trace(c) {
    const point = (x, y) => project(cameraPoint([x, y, 0]))
    c.beginPath()
    for (const pos of world.path || []) {
      if (pos) c.lineTo(...point(...pos))
      else c.moveTo(...point(...world.root_xyz_m))
    }
    c.strokeStyle = '#ffd23f'
    c.lineWidth = 2
    c.stroke()
    const [x, y] = world.root_xyz_m
    const [u, v] = point(x, y)
    const yaw = Math.atan2(links[0].turn[1][0], links[0].turn[0][0])
    function arrow(a, length, color, dashed) {
      const [r, s] = point(x + length * Math.cos(a), y + length * Math.sin(a))
      const b = Math.atan2(s - v, r - u)
      if (dashed) c.setLineDash([5, 4])
      line(c, [u, v], [r, s], color, 2)
      c.setLineDash([])
      for (const d of [-0.52, 0.52])
        line(c, [r, s], [r - 8 * Math.cos(b + d), s - 8 * Math.sin(b + d)], color, 2)
    }
    arrow(yaw, 0.105, '#42f0e7', false)
    const [vx, vy, w] = world.command || [0, 0, 0]
    if (vx || vy || w) arrow(yaw + (vx || vy ? Math.atan2(vy, vx) : 0) + w, 0.155, '#ff864f', true)
  }
  function gizmo(c) {
    const x = 37,
      y = height - 41
    c.font = 'bold 10px monospace'
    c.textAlign = 'center'
    transpose(view).forEach(([a, b], i) => {
      const color = ['#ff864f', '#46e6b5', '#7db0ff'][i]
      line(c, [x, y], [x + a * 20, y - b * 20], color, 2)
      c.fillStyle = color
      c.fillText('XYZ'[i], x + a * 28, y - b * 28 + 3)
    })
    circle(c, x, y, 3, '#fffcf5')
  }
  function marker(c, link) {
    const [x, y] = project(link.loc)
    const narrow = width < 465
    const text = `${label(joints[active])}  ·  ${joints[active].id}`
    c.font = 'bold 12px "DM Sans", system-ui'
    const w = c.measureText(text).width + 22
    const dir = x < width / 2 ? -1 : 1
    const a = Math.max(
      9,
      Math.min(width - w - 8, x + dir * (narrow ? 36 : Math.max(96, width * 0.19)) - (dir < 0 ? w : 0)),
    )
    const b = Math.max(54, Math.min(height - 68, y - 36))
    if (x < 0 || x > width || y < 0 || y > height) return
    c.shadowBlur = 9
    c.shadowColor = '#0c1420'
    line(c, [x, y], [x + dir * 22, b + 14], '#47ede7', 1.5)
    line(c, [x + dir * 22, b + 14], [a + w / 2, b + 14], '#47ede7', 1.5)
    circle(c, x, y, 8, '#101018')
    circle(c, x, y, 6, '#2ff0e6')
    circle(c, x, y, 3, '#101018')
    c.fillStyle = '#2ff0e6'
    c.beginPath()
    c.roundRect(a, b, w, 28, 5)
    c.fill()
    c.lineWidth = 1.5
    c.strokeStyle = '#101018'
    c.stroke()
    c.shadowBlur = 0
    c.fillStyle = '#101018'
    c.textAlign = 'center'
    c.fillText(text, a + w / 2, b + 18)
  }
  function draw() {
    pending = 0
    width = canvas.clientWidth
    height = canvas.clientHeight
    if (!links.length || !width || !height) return
    ratio = Math.min(window.devicePixelRatio || 1, 2)
    factor = 4.86 * zoom * Math.min(1, width / (height * 0.81))
    if (!worker) resize(canvas, width, height)
    const forward = [
      Math.cos(orbit) * Math.cos(elevation),
      Math.sin(orbit) * Math.cos(elevation),
      Math.sin(elevation),
    ]
    const right = [-Math.sin(orbit), Math.cos(orbit), 0]
    view = [right, cross(forward, right), forward]
    const ground = transform(links, angles, gravity, world)
    focus = !world
      ? [0, 0, 0]
      : world.follow
        ? [world.root_xyz_m[0], world.root_xyz_m[1], 0.155]
        : [0, 0, 0.155]
    scale = world && !world.follow ? world.scale || 1 : 1
    for (const l of links) {
      l.loc = cameraPoint(l.world)
      l.r = mul(view, l.turn).map((row) => row.map((n) => n * scale))
    }
    floor(ground)
    const c = ctx('#labels')
    if (world) trace(c)
    if (mesh) mesh(links, factor)
    else {
      // Interactive projection of all 19 axes for browsers with no hardware acceleration.
      c.lineCap = 'round'
      for (const l of [...links].sort((a, b) => a.loc[2] - b.loc[2])) {
        const [x, y] = project(l.loc)
        if (l.parent) line(c, project(l.parent.loc), [x, y], '#e6e5e1', 9)
        else line(c, project(links.find((l) => l.name === 'head').loc), [x, y], '#f5f3ed', 24)
        circle(c, x, y, 8, '#101018')
        circle(c, x, y, 5, l.index === active ? '#2ff0e6' : '#ff7a2f')
      }
    }
    gizmo(c)
    if (active >= 0) marker(c, links[active + 1])
    if (!mesh || !worker) {
      onStatus(mesh ? 'cad' : 'skeleton')
      painted(world?.sample)
    }
  }
  function schedule() {
    if (!pending && !disposed && !document.hidden) pending = requestAnimationFrame(draw)
  }
  let drawnJoint = -1
  function unchanged(next, previous) {
    if (next === previous) return true
    return next?.length === previous?.length && next?.every((v, i) => Math.abs(v - previous[i]) < 0.0005)
  }
  /** @param {object|null} [nextWorld] */
  function setPose(q, g, index, nextWorld = null) {
    active = index
    if (!world && !nextWorld && drawnJoint === active && unchanged(q, angles) && unchanged(g, gravity)) return
    drawnJoint = active
    world = nextWorld
    angles = q
    gravity = g
    schedule()
  }
  function moved() {
    options?.moved?.([orbit, elevation, zoom])
    schedule()
  }
  function setCamera(camera) {
    if (!camera) return
    ;[orbit, elevation, zoom] = camera
    schedule()
  }
  function resetCamera() {
    orbit = -0.55
    elevation = 0.22
    zoom = 1
    moved()
  }
  function magnify(n) {
    zoom = Math.max(0.5, Math.min(3.4, zoom * n))
    moved()
  }
  function pick(x, y) {
    const list = links
      .slice(1)
      .map((l) => [Math.hypot(...sub(project(l.loc), [x, y])), l.index])
      .sort((a, b) => a[0] - b[0])
    let index = mesh ? mesh(links, factor, [x, y]) : -1
    if ((index < 0 || !mesh) && list[0]?.[0] < 20) index = list[0][1]
    if (index >= 0 && index < 19) onSelect(index)
    schedule()
  }
  let drag
  canvas.onpointerdown = (e) => {
    if (e.button !== 0) return
    canvas.setPointerCapture(e.pointerId)
    drag = [e.clientX, e.clientY, orbit, elevation]
  }
  canvas.onpointermove = (e) => {
    if (!drag) return
    orbit = drag[2] - (e.clientX - drag[0]) * 0.009
    elevation = Math.max(-0.55, Math.min(1.35, drag[3] + (e.clientY - drag[1]) * 0.008))
    moved()
  }
  canvas.onpointerup = (e) => {
    if (links[0]?.loc && drag && Math.hypot(e.clientX - drag[0], e.clientY - drag[1]) < 4 && links.length) {
      const rect = canvas.getBoundingClientRect()
      pick(e.clientX - rect.left, e.clientY - rect.top)
    }
    drag = null
  }
  canvas.onlostpointercapture = () => (drag = null)
  canvas.onwheel = (e) => {
    e.preventDefault()
    magnify(Math.exp(-0.001 * e.deltaY))
  }
  canvas.onkeydown = (e) => {
    if (options) return
    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
      orbit += e.key === 'ArrowRight' ? 0.12 : -0.12
      e.preventDefault()
      schedule()
    }
  }
  const observer = new ResizeObserver(schedule)
  observer.observe(canvas)
  document.addEventListener('visibilitychange', schedule)
  function bindLinks(data) {
    if (data.length !== joints.length + 1 || data[0].name !== 'torso') throw Error('骨架尺寸不匹配')
    const table = new Map(data.map((l) => [l.name, l]))
    data.forEach((l, i) => {
      if (i && (l.name !== joints[i - 1].name || !table.has(l.parent))) throw Error('关节表与模型不匹配')
      l.index = i - 1
      l.parent = table.get(l.parent)
    })
    links = data
  }
  async function initScene() {
    try {
      asset ??= fetchMesh()
      const bytes = await asset
      if (disposed) return
      const size = new DataView(bytes).getUint32(0, true)
      const data = JSON.parse(new TextDecoder().decode(new Uint8Array(bytes, 4, size)))
      bindLinks(data)
      const init = () => {
        mesh = prepareMesh(canvas, new Uint8Array(bytes.slice(4 + size)))
        schedule()
      }
      canvas.addEventListener('webglcontextlost', (e) => {
        e.preventDefault()
        mesh = null
        schedule()
      })
      canvas.addEventListener('webglcontextrestored', init)
      init()
    } catch (err) {
      asset = null
      if (disposed) return
      if (options?.skeleton) {
        // Each viewport owns its mutable transforms, even in A/B playback.
        try {
          bindLinks(options.skeleton.map((link) => ({ ...link })))
          mesh = null
          schedule()
          return
        } catch {
          onStatus('骨架与关节表不匹配，无法显示')
          return
        }
      }
      onStatus('CAD 加载失败 · ' + err.message)
    }
  }
  initScene()
  return {
    setPose,
    setCamera,
    resetCamera,
    magnify,
    destroy() {
      disposed = true
      observer.disconnect()
      document.removeEventListener('visibilitychange', schedule)
      worker?.terminate()
      cancelAnimationFrame(pending)
      canvas.onpointerdown =
        canvas.onpointerup =
        canvas.onpointermove =
        canvas.onkeydown =
        canvas.onlostpointercapture =
        canvas.onwheel =
          null
    },
  }
}

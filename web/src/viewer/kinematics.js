const add = (a, b) => a.map((x, i) => x + b[i])
const sub = (a, b) => a.map((x, i) => x - b[i])
const dot = (a, b) => a.reduce((s, v, i) => s + v * b[i], 0)
const cross = ([a, b, c], [d, e, f]) => [b * f - c * e, c * d - a * f, a * e - b * d]
const apply = (r, v) => r.map((row) => dot(row, v))
const transpose = (r) => r.map((_, i) => r.map((row) => row[i]))
const mul = (a, b) => a.map((row) => apply(transpose(b), row))
const identity = [
  [1, 0, 0],
  [0, 1, 0],
  [0, 0, 1],
]
function rotation([x, y, z], a) {
  const s = Math.sin(a),
    c = Math.cos(a),
    t = 1 - c
  return [
    [t * x * x + c, t * x * y - s * z, t * x * z + s * y],
    [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
    [t * x * z - s * y, t * y * z + s * x, t * z * z + c],
  ]
}
function attitude(g) {
  if (!g || g.length !== 3 || !g.every(Number.isFinite)) return identity
  // The measured gravity direction constrains roll and pitch only.
  const [x, y, z] = g
  return mul(rotation([0, 1, 0], Math.atan2(x, Math.hypot(y, z))), rotation([1, 0, 0], Math.atan2(-y, -z)))
}

export { apply, cross, mul, sub, transpose }

// MuJoCo uses right-handed rotations and scalar-first quaternions.
export function quaternion([w, x, y, z]) {
  const norm = Math.hypot(w, x, y, z)
  if (!Number.isFinite(norm) || norm < 1e-8) throw Error('无效的世界姿态')
  const t = 2 / (norm * norm)
  return [
    [1 - t * (y * y + z * z), t * (x * y - w * z), t * (x * z + w * y)],
    [t * (x * y + w * z), 1 - t * (x * x + z * z), t * (y * z - w * x)],
    [t * (x * z - w * y), t * (y * z + w * x), 1 - t * (x * x + y * y)],
  ]
}

export function transform(links, angles, gravity, world) {
  const root = world ? quaternion(world.root_quat_wxyz) : attitude(gravity)
  let ground = 0
  for (const link of links) {
    const p = link.parent
    link.world = p
      ? add(p.world, apply(p.turn, sub(link.origin, p.origin)))
      : world
        ? world.root_xyz_m
        : [0, 0, 0]
    link.turn = p ? mul(p.turn, rotation(link.axis, angles?.[link.index] || 0)) : root
    if (world) continue
    // Old logs only constrain roll and pitch. Keep their original turntable.
    if (link.name.endsWith('ankle_roll')) {
      for (const x of [-0.017, 0.075])
        for (const y of [-0.022, 0.022]) {
          ground = Math.min(ground, add(link.world, apply(link.turn, [x, y, -0.023]))[2])
        }
    }
    ground = Math.min(ground, link.world[2] - 0.012)
  }
  return ground
}

export type Page = 'overview' | 'bench' | 'control' | 'logs' | 'lab'
export const titles = {
  overview: '机器人总览',
  bench: '台架与标定',
  control: '仿真操控',
  logs: '日志与回放',
  lab: '训练',
}
export const scopeNames = { left_ankle: '左踝', left_leg: '左腿', legs: '双腿', all: '整机' }
export type Scope = keyof typeof scopeNames
export const scopes = Object.keys(scopeNames) as Scope[]
export interface Joint {
  id: number
  index: number | null
  name: string
  lower: number
  upper: number
  rate: number
}
export interface Run {
  id: string
  name: string
  run_id: string | null
  scenario: string | null
  backend: string | null
  policy: string | null
  version: string | null
  timebase: string | null
  result: string | null
  changed: number
  reason: string | null
  error: string | null
}
export interface Config {
  joints: Joint[]
  runs: Run[]
  scopes: Record<Scope, number[]>
  poses: string[]
  lab: boolean
  read_only: boolean
  bench: boolean
  units: string[]
  running: boolean
}
export interface EventRow {
  frame: number
  ms: number
  code: string
  module: string
  level: string
  ids: number[]
}
type Vector = number[] | null
export interface Sample {
  frame: number
  ms: number
  wall?: number
  q: Vector
  dq: Vector
  target: Vector
  ticks: Vector
  state: string
  reason?: string
  imu: {
    gravity?: Vector
    gyro?: Vector
    accel?: Vector
    seq?: number
    valid?: boolean
    sample_ms?: number
    receive_ms?: number
    received_ns?: number
  }
  age?: number
  fresh?: boolean
  source: string
  bad?: number[]
  feedback_error?: string
  bus: number
  work?: number
  infer?: number
  velocity?: Vector
  req?: { mode: string; command: number[]; depth: number }
  enabled?: boolean
  contacts?: number
  dropped?: number
  packet?: unknown
  devices?: Device[]
}
type Metric = { p99: number; worst: number }
export interface Stats {
  hz?: number
  new_hz?: number
  work?: Metric
  infer?: Metric
  age?: Metric
  bus?: number
  overrun?: number
  missed?: number
  dropped?: number
}
export interface Device {
  id: number
  firmware: string
  model_code: string
  mode: number
  offset?: number
  torque?: number
  candidate_feedback?: {
    tick: number
    voltage_v: number
    temperature_c: number
    current_ma: number
    status: number
  }
}
export interface History {
  item: Run
  frames: Sample[]
  events: EventRow[]
  stats: Stats
  error?: string
  recompute: boolean
  offset: number
  next: number | null
  page_size: number
  details?: {
    actual: Device[] | Record<string, unknown>
    ids?: number[]
    binding?: { error?: string; hash?: string }
  }
  packets: unknown[]
  raw_count: number
}
export type Fields = Record<string, unknown>
export interface Calibration extends Fields {
  joints: Record<string, Fields>
  imu: Fields
  bus: string | null
  port: string | null
  table: string
}
export interface Profile {
  unit: string
  record: Calibration
  revision: string
  audits: Record<Scope, { checked: number; issues: string[] }>
  saved: boolean
  verified: number[]
  poses: string[]
  signed: Scope[]
  history: { revision: string; changed: number }[]
}
export interface Policy {
  id: string
  name: string
  kind: string
  hash: string
  schema: string
  count: number
  max_error: number
  torch_error?: number
  shadow_candidate: boolean
  error?: string
}
export interface Matrix {
  name: string
  kind: string
  hash: string
  short: boolean
  completed: number
  attempted: number
  cycle_checks: boolean
  total: number
  eligible: boolean
  passed: number
  error?: string
  cases: {
    passed: boolean
    frames: number
    complete: boolean
    limits: string[]
    seed: number
    delay: number
    backlash: number
    fault?: string
    failed: string[]
    walk_m: number
  }[]
}
export interface Evidence {
  policies: Policy[]
  matrices: Matrix[]
  zero: { name: string; hash: string; drift_m: number; calls: number; passed: boolean; error?: string }[]
  bench: { name: string }[]
  identity: Fields
  error?: string
}
export interface Snapshot {
  running: boolean
  now: number
  run: string
  run_id: string
  owned: boolean
  busy: boolean
  frames: Sample[]
  events: EventRow[]
  fault?: number
  action: string
  error?: string
}

export const states: Record<string, string> = {
  DISARMED: '未使能',
  HOLD: '保持',
  NEUTRAL: '归中',
  STAND: '站立',
  SQUAT: '浅蹲',
  WALK: '行走请求',
  STOPPING: '停步中',
  FAULT: '故障锁定',
  SHADOW: '影子推理',
  CAPTURED: '已采集',
  STOP: '停步',
  CENTER: '回中',
  SIM_ARM: '仿真使能',
  DISARM: '卸力',
}
const parts: Record<string, string> = {
  shoulder_pitch: '肩俯仰',
  shoulder_roll: '肩横滚',
  elbow: '肘',
  hip_yaw: '髋偏航',
  hip_roll: '髋横滚',
  hip_pitch: '髋俯仰',
  knee: '膝',
  ankle_pitch: '踝俯仰',
  ankle_roll: '踝横滚',
}
export function label(j: Joint) {
  if (j.name === 'head') return '头部'
  return (j.name.startsWith('left') ? '左' : '右') + parts[j.name.slice(j.name.indexOf('_') + 1)]
}
export function source(r: Run) {
  return r.scenario === 'shadow'
    ? 'SHADOW'
    : r.backend === 'hardware-diagnostic'
      ? '实机诊断'
      : r.backend?.startsWith('MuJoCo')
        ? 'MuJoCo'
        : r.backend || '未知来源'
}
const scenarios: Record<string, string> = {
  imu_freeze: 'IMU 冻结',
  console: '手动操控',
  shadow: '影子推理',
  bus: '舵机检查',
  imu: 'IMU 采集',
}
export const scenario = (r: Run) => scenarios[r.scenario || ''] || '待核验'
export const runName = (r: Run) => `${source(r)} · ${scenario(r)} · ${(r.run_id || r.id).slice(0, 7)}`
export const fmt = (n: unknown, d = 2, u = '') =>
  typeof n === 'number' && Number.isFinite(n) ? n.toFixed(d) + u : '—'
export const deg = (n: unknown, d = 1) => (typeof n === 'number' ? fmt((n * 180) / Math.PI, d, '°') : '—')
export const triple = (a?: Vector, d = 2) =>
  Array.isArray(a) && a.length === 3 ? a.map((n) => fmt(n, d)).join('  ') : '—'
export const date = (s: number) => new Date(s * 1000).toLocaleString('zh-CN', { hour12: false })
export const message = (error: unknown) => (error instanceof Error ? error.message : '操作失败')

let token = ''
export const csrfToken = () => token
export async function connect() {
  const response = await fetch('/session', { headers: { 'X-MB-Client': 'console' } })
  if (!response.ok) throw Error('无法连接本地服务，请用 ./mb console 启动服务。')
  token = (await response.json()).token
  return api<Config>('config')
}
export async function api<T = Fields>(op: string, params: object = {}, opts: RequestInit = {}): Promise<T> {
  const response = await fetch('/api/' + op, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-MB-Token': token },
    body: JSON.stringify(params),
    ...opts,
  })
  if (response.ok && op === 'download') return (await response.blob()) as T
  const data = await response.json()
  if (!response.ok) throw Error(data.error || '操作失败')
  return data
}
export function saveBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 5000)
}

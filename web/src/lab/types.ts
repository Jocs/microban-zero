export const taskNames = {
  stand: '零速站立',
  velocity: '慢走与转向',
  track: '动作跟踪',
  trial: '物理试跑',
  bench: '本机测速',
  retest: '同条件复测',
  export: '标准导出',
  zero: '独立零速测试',
  short: '短矩阵',
  full: '完整矩阵',
  baseline: '原机模型自检',
  weights: '官方策略核对',
  original: '原机独立回放',
}
export type Task = keyof typeof taskNames
export type Training = 'stand' | 'velocity' | 'track'
export const states = {
  queued: '排队中',
  starting: '初始化',
  running: '运行中',
  pausing: '本轮后暂停',
  paused: '已暂停',
  stopping: '正在保存并停止',
  stopped: '已停止',
  completed: '计算完成',
  failed: '运行失败',
  interrupted: '已中断',
}
export type State = keyof typeof states
export const finished = (s: State) => ['stopped', 'completed', 'failed', 'interrupted'].includes(s)
export const isTraining = (t: Task): t is Training => ['stand', 'velocity', 'track'].includes(t)
export const isOriginal = (t: Task) => ['baseline', 'weights', 'original'].includes(t)
export const sourceNames: Record<string, string> = {
  neutral: '中立保持',
  reference: '无学习修正',
  policy: '策略修正',
  sample: '实时采样',
  onnx: '标准策略',
}
export const eventNames: Record<string, string> = {
  contact: '接触变化',
  command: '指令变化',
  target_limit: '目标限幅',
  rate_limit: '目标限速',
  feedback_limit: '反馈越限',
  collision: '碰撞',
  fall: '跌倒',
  saturation: '力矩饱和',
  end: '回合结束',
  controller: '控制故障',
}
export const fault = (c: string) => ['feedback_limit', 'controller', 'collision', 'fall'].includes(c)
export const budgets = { quick: 96, first: 98304, long: 999936 }
export type Options = {
  seed: number
  envs: number
  workers: number
  budget: keyof typeof budgets
  lr: number
  save_every: number
  domain: 'random' | 'nominal' | 'delay'
}
export type Physics = {
  model: string
  asset_sha256: string
  cad_sha256: string
  joint_sha256: string
  xml_sha256: string
}
export type Key = { frame: number; q_rad: number[] }
export type Clip = {
  schema: 'mb.lab.clip.v1'
  joint_order: string[]
  physics: Physics
  name: string
  hz: 50
  end_frame: number
  interpolation: 'linear'
  keys: Key[]
}
export type ClipId = { id: string; version: number }
export type Frozen = ClipId & { name: string; sha256: string; end_frame: number }
export type Stored = ClipId & {
  latest: number
  expected: string
  updated: number
  compatible: boolean
  draft: boolean
  unseen_draft?: boolean
  sha256: string
  parent?: ClipId | null
  clip: Clip
}
export type ClipItem = Omit<Stored, 'clip'> & Frozen & { trial?: string }
export type Parent = { run_id: string; checkpoint: number }
export type Start = { task: Task; options?: Options; clip?: Frozen; parent?: Parent }
export type Spec = {
  run_id: string
  task: Task
  recipe: Task
  options: Options & { samples: number; iterations: number }
  created: number
  parent: Parent | null
  clip: Frozen | null
  physics: Physics
  actuator_sha256: string
  interface: string
  backend: string
  estimated_bytes: number
}
export type Job = {
  run_id: string
  state: State
  phase: string
  revision: number
  updated: number
  iteration: number
  total_samples: number
  elapsed_s?: number
  checkpoint: number | null
  best: number | null
  reason?: string
  complete_evidence: boolean
}
export type Item = Spec &
  Job & {
    compatible: boolean
    episodes: number
    assessment?: { complete: number; count: number; conclusion: string }
  }
export type Info = {
  skeleton: { name: string; origin: number[]; parent: string | null; axis: number[] }[]
  issue?: string
  identification?: unknown[]
  enabled: boolean
  training: boolean
  active: Item | null
  physics: Physics
  template: Stored
  actuator: { motor: Record<string, string>; passive: Record<string, string>; voltage_v: number }
  mass_kg: number
  imu_m: number[]
  free_bytes: number
  original: Record<string, string | boolean>
}
export type Page<T> = { total: number; items: T[] }
export type FrameEvent = {
  code: string
  id?: number
  value?: number
  bounds?: number[]
  tolerance_rad?: number
  feet?: boolean[]
  command?: number[]
  reason?: string
}
export type Frame = {
  source: string
  run_id: string
  eval_id?: string
  checkpoint_id?: number
  seq: number
  iteration: number
  total_samples: number
  env_id: number
  episode_id: number
  frame: number
  sim_ms: number
  age_ms: number | null
  root_xyz_m: number[] | null
  root_quat_wxyz: number[] | null
  q_rad: number[]
  dq_rad_s: number[]
  gyro: number[]
  gravity: number[]
  target_rad: number[] | null
  desired_rad: number[] | null
  applied_rad: number[] | null
  ref_rad: number[] | null
  feet: boolean[]
  command: number[]
  flags: string[]
  events: FrameEvent[]
  stable: boolean
  touchdown_n?: number | null
  slip_m: number | null
  saturation: number | null
}
export type Metrics = {
  planned_frames: number
  frames: number
  complete: boolean
  first_fault: { frame: number; events: FrameEvent[] } | null
  max_touchdown_n?: number | null
  key_poses?: { frame: number; mae_rad: number | null }[]
  fall: number
  limit: number
  collision: number
  both_feet: number
  active_ids: number[]
  active_mae_rad: number | null
  slip_mm: number
  peak_drift_mm: number
  drop_mm: number
  drop_25_to_75_mm?: number
  dx_m: number
  dy_m: number
  yaw_deg: number
  saturation_ratio: number | null
  stable_last_25: number
  velocity_mae_m_s: number
  yaw_mae_rad_s: number
}
export type Meta = {
  source: string
  run_id: string
  eval_id: string
  iteration: number
  total_samples: number
  recorded_at?: number
  conditions: {
    seed: number
    domain: { delay: number; backlash: number }
    task: Task
    plan: number
    rules: string
  }
  metrics: Metrics
}
export type Episode = { meta: Meta; frames: Frame[]; total: number }
export type Incident = {
  env_id: number
  episode_id: number
  frame: number
  total_samples: number
  iteration: number
  events: FrameEvent[]
}
export type Status = Job & {
  first_fault?: Incident
  recent?: Incident[]
  weights_updated?: boolean
  eta_s?: number
  evaluated?: number[]
  compatible: boolean
  manifest: Spec
  evaluations: string[]
  checkpoints: number[]
  latest?: Row
  evaluation?: Score
  evaluating?: number
  pending?: number
  weight_delta?: number
}
export type Report = Status & {
  episodes: Meta[]
  total: number
  result?: Record<string, unknown>
  clip?: Clip
  environment?: Record<string, unknown>
}
export type Row = {
  checkpoint?: boolean
  iteration: number
  total_samples: number
  throughput: number
  reward: number
  terms: Record<string, number>
  coverage: Record<string, number>
  longest: number
  episodes: number
  falls: number
  completed: number
  slip_mm: number
  drift_mm: number
  mae_rad: number | null
  velocity_mae_m_s: number
  yaw_mae_rad_s: number
  max_touchdown_n?: number | null
  touchdowns?: number
  limits: number
  collisions: number
  saturation: number
  weight_delta: number
  loss: number
}
export type Score = {
  common: number
  improvement: number | null
  distinct_domains: number
  drift_change_mm: number | null
  first_fault?: { frame: number; eval_id: string; events: FrameEvent[] }
  iteration: number
  episodes: Record<string, string[]>
  conclusion: string
  groups: Record<
    string,
    {
      complete: number
      count: number
      mae_rad: number | null
      drift_mm: number
      slip_mm: number
      stable_last_25: number
      saturation_ratio: number | null
      falls: number
      limits: number
      collisions: number
    }
  >
}
export const clipId = ({ id, version }: ClipId) => ({ id, version })
export const frozen = (r: Stored): Frozen => ({
  ...clipId(r),
  name: r.clip.name,
  end_frame: r.clip.end_frame,
  sha256: r.sha256,
})
export const number = (n: number) => n.toLocaleString('zh-CN')
export const atTime = (k: number) => (k / 50).toFixed(2) + ' s'
export const uid = () => crypto.randomUUID().replaceAll('-', '')

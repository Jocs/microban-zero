import { useEffect, useRef, useState } from 'react'
import { ArrowRight, Check, ChevronRight, Folder, Layers, LockKeyhole, Save } from 'lucide-react'
import {
  api,
  date,
  fmt,
  label,
  message,
  scopeNames,
  scopes,
  type Evidence,
  type Fields,
  type Profile,
  type Scope,
  type Device,
  type Policy,
} from './core'
import { Button, Facts, JointSelect, Panel, Raw, Tag, useFeedback } from './ui'
import { useStation } from './station'
import { useLab, useRead } from './lab/context'
import { Dropdown } from './Dropdown'
import { Viewer } from './viewer/Viewer'

const pages = { axis: '逐轴标定', identity: '板卡与设备', imu: 'IMU 台架', audit: '审计与版本' }
type Step = keyof typeof pages
const poses: Record<string, string> = {
  posx: 'X 正端向上',
  posy: 'Y 正端向上',
  posz: 'Z 正端向上 · 直立',
  negx: 'X 负端向上',
  negy: 'Y 负端向上',
  negz: 'Z 负端向上',
  tiltx: 'X + Z 方向 45°',
  tilty: 'Y + Z 方向 45°',
  turnx: '绕 X 轴 +90°',
  turny: '绕 Y 轴 +90°',
  turnz: '绕 Z 轴 +90°',
}
const keys: Record<string, string> = {
  id: '实读主 ID',
  model: '实物型号',
  firmware: '固件版本',
  model_code: '型号代码',
  mode: '位置模式',
  offset: '位置偏移 · tick',
  sign: '正方向',
  zero_tick: '零位 · tick',
  fixture_rad: '夹具角 · rad',
  fixture_tick: '夹具读数 · tick',
  lower_rad: '下限 · rad',
  upper_rad: '上限 · rad',
  max_rate_rad_s: '限速 · rad/s',
  verified_by: '复核人',
  calibration_version: '标定版本',
  hat_unit: '实物板号',
  bus: 'I²C 节点',
  port: '串口节点',
  hat_board: '板卡记录路径',
  hat_evidence: '双读证据路径',
  hat_evidence_sha256: '双读文件 SHA-256',
  sync_read_verified: '已逐颗核对唯一 ID 和全身同步读能力',
  source: '档案仅使用本机实测数据，标记为 measured',
  map_verified: '已核对本批内存表和真实型号',
  rotation_body_from_imu: '传感器到机身的旋转矩阵',
  gyro_bias_rad_s: '陀螺零偏 · rad/s',
  accel_offset_g: '加速度偏移 · g',
  accel_scale: '加速度比例',
  driver: '驱动',
}
const numeric = new Set([
  'id',
  'mode',
  'offset',
  'sign',
  'zero_tick',
  'fixture_rad',
  'fixture_tick',
  'lower_rad',
  'upper_rad',
  'max_rate_rad_s',
])
const vectors = ['rotation_body_from_imu', 'gyro_bias_rad_s', 'accel_offset_g', 'accel_scale']
const describe = (v: unknown) =>
  v === null
    ? '未填'
    : typeof v === 'boolean'
      ? v
        ? '是'
        : '否'
      : typeof v === 'object'
        ? JSON.stringify(v)
        : String(v)
const base = (p: Profile) => ({ unit: p.unit, expected: p.revision })
function parseFields(fields: Fields) {
  const result: Fields = {}
  for (const [key, value] of Object.entries(fields)) {
    if (typeof value !== 'string') {
      result[key] = value
      continue
    }
    const s = value.trim()
    if (!s) result[key] = null
    else if (numeric.has(key)) result[key] = Number(s)
    else if (vectors.includes(key)) {
      try {
        result[key] = JSON.parse(s)
      } catch {
        throw Error(keys[key] + ' 应按 JSON 数组填写')
      }
    } else result[key] = s
  }
  return result
}
function useScope() {
  const { config, setScope, select, joint } = useStation()
  return (scope: Scope) => {
    const ids = config.scopes[scope]
    setScope(scope)
    if (!ids.includes(joint.id)) select(config.joints.findIndex((j) => j.id === ids[0]))
  }
}
function useBenchBlocked() {
  const { config, live } = useStation()
  const { active } = useLab()
  return !!(config.running || live || active)
}
export function BenchTools() {
  const { config, scope, setScope, profile, setProfile, drafts, saveDrafts, joint } = useStation()
  useEffect(() => {
    if (!config.scopes[scope].includes(joint.id)) {
      setScope(scopes.find((k) => config.scopes[k].includes(joint.id)) ?? 'all')
    }
  }, [config.scopes, scope, setScope, joint])
  const pickScope = useScope()
  const [unit, setUnit] = useState(profile?.unit ?? 'robot-01')
  const { notify, show } = useFeedback()
  const { data: units, error } = useRead<string[]>(
    config.bench ? 'units' : '',
    {},
    profile?.saved ? profile.unit : '',
  )
  async function load() {
    if (
      Object.keys(drafts).length &&
      !(await show('重新打开档案', '本窗口仍有未保存的测量。继续将丢弃这些修改。', '丢弃并打开', true))
    )
      return
    const next = await api<Profile>('profile', { unit: unit.trim() })
    saveDrafts({})
    setProfile(next)
    notify(next.saved ? '已打开本机草稿' : '已打开模板，保存时创建草稿')
  }
  if (config.read_only) return <Tag>只读</Tag>
  if (!config.bench) return <Tag>仅仿真</Tag>
  return (
    <>
      {error && <Tag tone="warn">{error}</Tag>}
      <Dropdown
        id="unit"
        label="档案名称"
        value={unit}
        input={{ maxLength: 48, onChange: setUnit }}
        onChange={setUnit}
        options={(units ?? []).map((name) => ({ value: name, label: name }))}
      />
      <Button id="open-profile" className="primary" icon={Folder} onClick={load}>
        新建或打开
      </Button>
      <Dropdown
        id="scope"
        label="装配范围"
        value={scope}
        onChange={pickScope}
        options={scopes.map((s) => ({
          value: s,
          label: scopeNames[s],
          hint: config.scopes[s].length + ' 轴',
        }))}
      />
    </>
  )
}

function Stages({ p, go }: { p: Profile; go: (to: Step) => void }) {
  const { config, scope } = useStation()
  const pickScope = useScope()
  return (
    <Panel
      title="分段审计"
      icon={Layers}
      extra={
        <Button icon={ArrowRight} id="issues" className="small quiet reverse" onClick={() => go('audit')}>
          查看缺项
        </Button>
      }
    >
      <div className="stages">
        {scopes.map((k) => {
          const done = config.scopes[k].filter((id) => p.verified.includes(id)).length
          const { checked, issues } = p.audits[k]
          return (
            <button
              key={k}
              data-scope={k}
              className={scope === k ? 'selected' : ''}
              onClick={() => pickScope(k)}
            >
              <b>{scopeNames[k]}</b>
              <span>
                {done} / {checked} 轴
              </span>
              <Tag tone={issues.length ? '' : 'good'}>
                {issues.length ? '缺 ' + issues.length + ' 项' : '通过'}
              </Tag>
            </button>
          )
        })}
      </div>
      <div className="foot">
        <small>已核对 {p.verified.length} / 19 轴。分段通过只覆盖当前范围，实机运动保持禁用。</small>
      </div>
    </Panel>
  )
}
function Fixture({ data }: { data: Fields }) {
  const [q, sign, zero, tick] = ['fixture_rad', 'sign', 'zero_tick', 'fixture_tick'].map((k) =>
    data[k] == null || data[k] === '' ? NaN : Number(data[k]),
  )
  const delta = (sign * (tick - zero) * 2 * Math.PI) / 4096
  const error = (Math.abs(q - delta) * 4096) / (2 * Math.PI)
  if (!Number.isFinite(error))
    return (
      <p id="fixture-check" className="muted">
        用非零夹具复核方向，允许误差不超过 1 tick。
      </p>
    )
  const ok =
    [tick, zero].every((t) => Number.isInteger(t) && t >= 0 && t <= 4095) &&
    Math.abs(tick - zero) >= 2 &&
    error <= 1
  return (
    <p id="fixture-check" className={ok ? 'text-emerald-800' : 'invalid'} role="status">
      换算 {fmt(delta, 5)} rad · 误差 {fmt(error, 3)} tick ·{' '}
      {ok ? '方向与夹具相符' : '请检查方向、零位和夹具'}
    </p>
  )
}

type Edit = (section: string, fields: Fields | string, review?: boolean) => Promise<void>
function Audit({ p, go, edit }: { p: Profile; go: (k: Step) => void; edit: Edit }) {
  const { config, scope, select, setProfile } = useStation()
  const blocked = useBenchBlocked()
  const { show, notify } = useFeedback()
  const pickScope = useScope()
  const a = p.audits[scope],
    next = scopes[scopes.indexOf(scope) + 1]
  const [version, setVersion] = useState('')
  const checked = p.signed.includes(scope) && !a.issues.length
  async function sign() {
    if (
      await show(
        '保存复核版',
        <p>
          本次复核仅针对 {p.unit} 的{scopeNames[scope]}。留存当前快照，实机运动保持禁用。
        </p>,
        '确认已人工复核',
      )
    ) {
      const reviewed = await api<Profile>('sign', { ...base(p), scope })
      setProfile((old) => (old === p ? reviewed : old))
      notify('复核版已单独保存')
    }
  }
  return (
    <>
      <div className="bar form-title">
        <h2>
          {scopeNames[scope]} · {a.checked} 轴审计
        </h2>
        <Tag tone={a.issues.length ? 'warn' : 'good'}>
          {a.issues.length ? '缺 ' + a.issues.length + ' 项' : '通过'}
        </Tag>
      </div>
      <div className="issues">
        {a.issues.length ? (
          a.issues.map((t) => {
            const [key, ...why] = t.split(': ')
            const i = config.joints.findIndex((j) => j.name === key)
            return (
              <button
                key={key}
                onClick={() => {
                  if (i >= 0) select(i)
                  go(i >= 0 ? 'axis' : key === 'imu' ? 'imu' : 'identity')
                }}
              >
                <span>{i >= 0 ? label(config.joints[i]) + ' · ' + why.join(' ') : t}</span>
                <ChevronRight size={16} />
              </button>
            )
          })
        ) : (
          <p className="empty">当前范围审计通过。请人工复核，实机运动保持禁用。</p>
        )}
      </div>
      <div className="actions">
        <Button
          id="sign"
          className="primary"
          onClick={sign}
          disabled={blocked || !!a.issues.length || checked}
        >
          {checked ? '已存复核版' : '保存本级复核版'}
        </Button>
        {next && (
          <button data-scope={next} onClick={() => pickScope(next)}>
            下一段 · {scopeNames[next]} 缺 {p.audits[next].issues.length} 项
          </button>
        )}
      </div>
      <h3>档案版本</h3>
      <p className="muted">
        当前摘要 {p.revision.slice(0, 12)} · 运动禁用。恢复会先展示差异，保存后按四个范围重审。
      </p>
      {p.history.length ? (
        <div className="actions">
          <Dropdown
            id="revision"
            label="历史版本"
            value={version || p.history[0].revision}
            onChange={setVersion}
            options={p.history.map((r) => ({
              value: r.revision,
              label: date(r.changed),
              hint: r.revision.slice(0, 8),
            }))}
          />
          <Button
            id="restore"
            disabled={blocked}
            onClick={() => edit('restore', version || p.history[0].revision)}
          >
            对比并恢复
          </Button>
        </div>
      ) : (
        <p className="empty">尚无旧版本</p>
      )}
      <Raw value={p.audits} title="查看全部审计明细" />
      <Raw value={p.record} title="当前标定档案" />
    </>
  )
}

type SetFields = (update: Fields) => void
function Form({
  p,
  section,
  changes,
  update,
  edit,
}: {
  p: Profile
  section: Step
  changes: Fields
  update: SetFields
  edit: Edit
}) {
  const { joint: j, config, index, select } = useStation()
  const blocked = useBenchBlocked()
  const r = p.record
  const data = { ...(section === 'axis' ? r.joints[j.name] : section === 'imu' ? r.imu : r), ...changes }
  const [review, setReview] = useState(false)
  function field(k: string, hint = '', choices?: [string | number, string][]) {
    const v = data[k]
    const value = v == null ? '' : Array.isArray(v) ? JSON.stringify(v) : String(v)
    const id = 'cal-' + k
    const change = (text: string) => update({ [k]: text })
    return (
      <label
        className={'field ' + (k.endsWith('sha256') || vectors.includes(k) ? 'wide' : '')}
        key={k}
        htmlFor={id}
      >
        <span>{keys[k]}</span>
        {choices ? (
          <Dropdown
            id={id}
            label={keys[k]}
            value={value}
            onChange={change}
            options={[
              { value: '', label: '待核对' },
              ...choices.map(([v, label]) => ({ value: String(v), label })),
            ]}
          />
        ) : (
          <input
            id={id}
            name={k}
            value={value}
            onChange={(e) => change(e.target.value)}
            autoComplete="off"
            step="any"
            type={numeric.has(k) ? 'number' : 'text'}
            placeholder={hint}
          />
        )}
      </label>
    )
  }
  function check(k: string) {
    return (
      <label className="check wide">
        <input
          type="checkbox"
          id={'cal-' + k}
          name={k}
          checked={!!data[k]}
          onChange={(e) =>
            update({ [k]: k === 'source' ? (e.target.checked ? 'measured' : null) : e.target.checked })
          }
        />
        {keys[k]}
      </label>
    )
  }
  const signoff = (
    <>
      {field('verified_by', '人工签核')}
      <label className="check wide">
        <input id="review" type="checkbox" checked={review} onChange={(e) => setReview(e.target.checked)} />
        本次已人工复核，保存签核。未勾选时，修改测量会清除旧签核。
      </label>
    </>
  )
  const title = section === 'axis' ? '保存当前轴' : section === 'identity' ? '保存档案信息' : '保存 IMU 实测'
  const submit = (
    <div className="actions save-row">
      <Button
        id="save"
        disabled={blocked}
        icon={Save}
        className="primary"
        onClick={() => edit(section === 'axis' ? j.name : section, parseFields(changes), review)}
      >
        {title}
      </Button>
      <small>保存前预览差异 · 不写设备</small>
    </div>
  )
  return (
    <form id="form" onSubmit={(e) => e.preventDefault()} autoComplete="off">
      {section === 'axis' && (
        <>
          <div className="bar form-title">
            <div>
              <h2>
                {label(j)} <Tag tone="warn">ID {j.id}</Tag>
              </h2>
              <small>
                {j.name} · {j.index === null ? '独立保持' : '步态索引 ' + j.index}
              </small>
            </div>
            <JointSelect joints={config.joints} index={index} select={select} bench />
          </div>
          <fieldset>
            <legend>舵机身份</legend>
            <div className="fields">
              {field('id')}
              {field('model', '', [['HD-1910-C001', 'HD-1910-C001']])}
              {field('firmware', '实读版本')}
              {field('model_code', '实读代码')}
              {field('mode', '', [
                [0, '0'],
                [4, '4'],
              ])}
              {field('offset')}
              {check('map_verified')}
            </div>
            <small>候选内存表 · {r.table}</small>
          </fieldset>
          <fieldset>
            <legend>零位与夹具</legend>
            <div className="fields">
              {field('zero_tick', '0 – 4095')}
              {field('sign', '', [
                [1, '+1 · 同向'],
                [-1, '−1 · 反向'],
              ])}
              {field('fixture_rad', '已知非零角')}
              {field('fixture_tick', '0 – 4095')}
            </div>
            <Fixture data={data} />
          </fieldset>
          <fieldset>
            <legend>安全范围与复核</legend>
            <div className="fields">
              {field('lower_rad')}
              {field('upper_rad')}
              {field('max_rate_rad_s')}
              {signoff}
            </div>
          </fieldset>
          {submit}
          <div className="step-note">请根据实测填写。禁止从三维示意、仿真限位或合成数据填入实物档案。</div>
        </>
      )}
      {section === 'identity' && (
        <>
          <h2>档案与节点</h2>
          <p className="muted">
            下方路径相对于 local/{p.unit}/。先保存本机信息，再按指定节点检查。不会扫描设备。
          </p>
          <div className="fields">
            {field('calibration_version')}
            {field('hat_unit')}
            {field('bus', '/dev/i2c-…')}
            {field('port', '/dev/tty…')}
            {field('hat_board', 'hat/board.json')}
            {field('hat_evidence', 'hat/id.json')}
            {field('hat_evidence_sha256')}
            {check('sync_read_verified')}
            {check('source')}
          </div>
          {submit}
          <Diagnostics p={p} update={update} />
        </>
      )}
      {section === 'imu' && (
        <>
          <Diagnostics p={p} update={update} sensor />
          <fieldset>
            <legend>实测安装参数</legend>
            <div className="fields">
              {vectors.map((k) =>
                field(k, k.startsWith('rotation') ? '3 × 3 JSON 矩阵' : '3 个分量的 JSON 数组'),
              )}
              {field('driver', '', [['bmi088', 'BMI088']])}
              {signoff}
            </div>
          </fieldset>
          {submit}
        </>
      )}
    </form>
  )
}

type Outcome = {
  result?: string
  actual?: Device[]
  file?: string
  chip_ids?: Record<string, string>
  pose_rms_g?: number[]
  turn_error_deg?: number[]
  within_budget?: boolean
  issues?: string[]
  matches_bmi088?: boolean
  candidate?: Fields
  hat_evidence?: string
  hat_evidence_sha256?: string
  hat_board?: string
  hat_unit?: string
}
function Diagnostics({ p, sensor = false, update }: { p: Profile; sensor?: boolean; update: SetFields }) {
  const { config, joint, setProfile, refreshList, drafts } = useStation()
  const blocked = useBenchBlocked()
  const pending = useRef<AbortController | null>(null)
  useEffect(() => {
    function hide() {
      if (document.hidden) pending.current?.abort()
    }
    document.addEventListener('visibilitychange', hide)
    return () => {
      document.removeEventListener('visibilitychange', hide)
      pending.current?.abort()
    }
  }, [p, blocked, drafts.identity])
  const { show, close } = useFeedback()
  const [ids, setIds] = useState(''),
    [unique, setUnique] = useState(false)
  const [pose, setPose] = useState(() => config.poses.find((k) => !p.poses.includes(k)) || 'posx')
  const [policies, setPolicies] = useState<Policy[]>([]),
    [policy, setPolicy] = useState(''),
    [frames, setFrames] = useState(50)
  const [running, setRunning] = useState(false),
    [error, setError] = useState(''),
    [out, result] = useState<Outcome>()
  const eligible = sensor && p.signed.includes('all') && !p.audits.all.issues.length
  useEffect(() => {
    if (eligible)
      api<Evidence>('evidence')
        .then((r) => setPolicies(r.policies.filter((p) => p.shadow_candidate)))
        .catch((e) => setError(message(e)))
  }, [eligible])
  async function task(key: string, title: string, device: boolean) {
    const args: Fields = { ...base(p), task: key }
    if (key === 'inspect') {
      if (!/^\d{1,3}(,\s*\d{1,3})*$/.test(ids.trim())) throw Error('只接受已知 ID，多个用逗号分隔')
      args.ids = ids.split(',').map(Number)
      args.unique = unique
    }
    if (key === 'shadow') {
      const selected = policies.find((entry) => entry.id === policy)
      if (!selected) throw Error('请重新选择兼容的 PPO 导出')
      args.policy = policy
      args.model_sha256 = selected.hash
      args.frames = frames
    }
    if (key === 'pose') args.pose = pose
    if (device) {
      if (pending.current) return
      const controller = new AbortController()
      pending.current = controller
      try {
        const { ticket, expires_in } = await api<{ ticket: string; expires_in: number }>(
          'benchprepare',
          args,
          { signal: controller.signal },
        )
        if (controller.signal.aborted || document.hidden || document.querySelector('dialog[open]')) return
        controller.signal.addEventListener('abort', close, { once: true })
        const confirmed = await confirmDevice(key, title, args, expires_in)
        if (!confirmed || controller.signal.aborted || document.hidden) return
        args.ticket = ticket
        args.confirm = true
      } catch (e) {
        if (!controller.signal.aborted) throw e
        return
      } finally {
        pending.current = null
      }
    }
    setRunning(true)
    setError('')
    result(undefined)
    try {
      const response = await api<Outcome>('bench', args)
      result(response)
      if (key === 'pose' && response.result === 'CAPTURED') {
        const record = await api<Profile>('profile', { unit: p.unit })
        setProfile((old) => (old?.unit === p.unit ? record : old))
        setPose(config.poses.find((k) => !record.poses.includes(k)) || pose)
      }
      if (key === 'template') update({ hat_board: response.file })
    } catch (e) {
      setError(message(e))
    } finally {
      setRunning(false)
      if (device) await refreshList()
    }
  }
  function confirmDevice(key: string, title: string, args: Fields, seconds: number) {
    const init = key === 'static' || key === 'pose'
    const targets: [string, string | number | null][] = [['档案', p.unit]]
    if (key !== 'inspect') targets.push(['I²C', p.record.bus])
    if (key === 'inspect' || key === 'shadow') targets.push(['串口', p.record.port])
    if (key === 'inspect') targets.push(['只读 ID', ids])
    if (key === 'shadow') targets.push(['策略摘要', String(args.model_sha256).slice(0, 12)], ['帧数', frames])
    const detail = init
      ? '这会在验证证据后初始化 BMI088 易失寄存器。'
      : key === 'shadow'
        ? '仅零速影子推理。请确认整机已断扭矩、有支撑并已完成独立 IMU 初始化。'
        : '本次只读指定设备。'
    return show(
      key === 'pose' ? `采集 ${pose} · ${poses[pose]}` : title,
      <>
        <p>{detail}请核实逻辑供电、线路、夹具和独占访问，确认没有其他总线进程。</p>
        <Facts rows={targets} />
        <p>请在 {seconds} 秒内确认。授权仅限本次操作，实机运动保持禁用。</p>
      </>,
      init ? '确认初始化并采集' : '确认本次访问',
      true,
    )
  }
  const missingNode = (key: string) =>
    (key !== 'inspect' && !p.record.bus) || (['inspect', 'shadow'].includes(key) && !p.record.port)
  const btn = (key: string, title: string, device = false) => (
    <Button
      className="small"
      data-task={key}
      onClick={() => task(key, title, device)}
      disabled={
        blocked ||
        running ||
        (device && (!!drafts.identity || missingNode(key))) ||
        (key === 'shadow' && !policy)
      }
    >
      {title}
    </Button>
  )
  const failed =
    out?.within_budget === false ||
    out?.result === 'BLOCKED' ||
    out?.matches_bmi088 === false ||
    !!out?.issues?.length ||
    out?.result === 'FAIL'
  const good = out?.within_budget === true || out?.result === 'MATCH' || out?.matches_bmi088 === true
  async function adopt() {
    if (!out || !good) return
    if (
      !(await show(
        '人工复核',
        <p>确认候选来自本机实物及当前安装，不使用合成、仿真或其他机器的数据。填入后仍需签核并保存。</p>,
        '确认实测来源',
      ))
    )
      return
    if (out.candidate) update({ ...out.candidate, driver: 'bmi088', verified_by: null })
    else if (out.hat_evidence)
      update({
        hat_board: out.hat_board,
        hat_unit: out.hat_unit,
        hat_evidence: out.hat_evidence,
        hat_evidence_sha256: out.hat_evidence_sha256,
      })
  }
  return (
    <>
      <div className="step-note device-access">
        <LockKeyhole size={16} aria-hidden />
        <div>
          <strong>{running ? '正在执行台架任务' : '设备已锁定'}</strong>
          <div>
            {drafts.identity
              ? '请先保存档案信息，再选择设备诊断。'
              : sensor && !p.record.bus
                ? '请先在「板卡与设备」保存 I²C 节点。'
                : '保存对应的 I²C 或串口节点后，选择诊断并单次确认。实机运动禁用。'}
          </div>
        </div>
      </div>
      {sensor ? (
        <>
          <h2>躯干 IMU · BMI088</h2>
          <p className="muted">
            先完成 C1 双读和附件复核。静态采样 60 秒，每组姿态采样 4 秒，至少取得 100
            个新样本。按静止比力标记，直立重力投影约为 [0, 0, −1]。
          </p>
          <div className="actions">
            {btn('static', '静态采样 60 秒', true)}
            {btn('verify', '离线复核 11 组')}
          </div>
          <h3>六面拟合与独立复查</h3>
          <p className="muted">
            从 local/{p.unit}/poses/ 读取同名 JSONL。X 朝前，Y 朝左，Z
            朝上。转动从静止开始，按右手方向缓转并停稳。
          </p>
          <div className="poses">
            {config.poses.map((k) => (
              <button
                type="button"
                disabled={running}
                key={k}
                onClick={() => setPose(k)}
                data-pose={k}
                className={pose === k ? 'selected' : ''}
              >
                {p.poses.includes(k) && <Check size={14} />}
                {k}
              </button>
            ))}
          </div>
          <div className="bar">
            <span id="pose-step">{poses[pose]}</span>
            {btn('pose', '采集本组', true)}
          </div>
          <h3>零速影子推理</h3>
          <p className="muted">
            需整机审计和复核版、兼容的 PPO 导出、实机断扭矩与独立 IMU 初始化。候选输出不下发。
          </p>
          {eligible && (
            <div className="actions">
              <Dropdown
                id="policy"
                label="选择 PPO 导出"
                value={policy}
                onChange={setPolicy}
                options={[
                  { value: '', label: '选择兼容 PPO' },
                  ...policies.map((v) => ({ value: v.id, label: v.hash.slice(0, 12) })),
                ]}
              />
              <Dropdown
                id="frames"
                label="采集帧数"
                value={frames}
                onChange={setFrames}
                options={[
                  { value: 50, label: '50 帧' },
                  { value: 30001, label: '30,001 帧' },
                ]}
              />
              {btn('shadow', '开始影子采集', true)}
            </div>
          )}
        </>
      ) : (
        <>
          <h3>1. 核对 Pollen C1</h3>
          <p className="muted">
            断电核对 ASE01187-C1、U11 顶标、BOM、板照和排针。模板保存在 hat/board.json，须在本机填写附件。D1
            不支持。
          </p>
          <div className="actions">
            {btn('template', '新建板卡模板')}
            {btn('doctor', '环境和权限')}
            {btn('board', '复核已有证据')}
          </div>
          <h3>2. 双地址身份</h3>
          <p className="muted">
            加速度计 0x19 预期 0x1E，陀螺仪 0x68 预期 0x0F。仅探测不能代替绑定实物的双读采证。
          </p>
          <div className="actions">
            {btn('probe', '只读探测', true)}
            {btn('identify', '逐板采证', true)}
          </div>
          <h3>3. 指定 ID 只读核对</h3>
          <label className="field">
            已知主 ID，多个用逗号分隔
            <input
              id="inspect-ids"
              placeholder="逐颗核实后填写"
              value={ids}
              onChange={(e) => setIds(e.target.value)}
            />
          </label>
          <label className="check">
            <input
              type="checkbox"
              id="unique"
              checked={unique}
              onChange={(e) => setUnique(e.target.checked)}
            />
            已逐颗核验唯一 ID，并确认同步读支持
          </label>
          <div className="actions">{btn('inspect', '只读检查舵机', true)}</div>
        </>
      )}
      <div id="task-result" role="status">
        {running && <p className="notice">任务执行中，请保持设备连接…</p>}
        {error && <p className="notice bad">{error}</p>}
        {out && (
          <>
            <div className={'notice ' + (failed ? 'bad' : '')}>
              {failed
                ? '检查受阻'
                : good
                  ? '核验相符'
                  : out.result === 'CAPTURED'
                    ? '已采集 · 未验收'
                    : '请核对结果'}
            </div>
            {out.chip_ids && (
              <Facts
                rows={[
                  ['0x19 · 预期 0x1E', out.chip_ids['0x19']],
                  ['0x68 · 预期 0x0F', out.chip_ids['0x68']],
                ]}
              />
            )}
            {out.matches_bmi088 && <p className="muted">仅探测芯片 ID，仍需逐板采证。</p>}
            {Array.isArray(out.actual) &&
              out.actual.map((row) => (
                <article key={row.id}>
                  <b>
                    预期 ID {joint.id} · 实读 ID {row.id}
                  </b>
                  <Tag tone="warn">{joint.id === row.id ? '需人工核实' : '与所选轴不符'}</Tag>
                  <Facts
                    rows={[
                      ['固件', row.firmware],
                      ['型号代码', row.model_code],
                      ['模式 / 偏移', `${row.mode} / ${row.offset ?? '—'}`],
                      ['扭矩回读', row.torque],
                      ['位置 tick', row.candidate_feedback?.tick],
                    ]}
                  />
                </article>
              ))}
            {out.pose_rms_g && (
              <Facts
                rows={config.poses.map((k, i) => [
                  k,
                  i < 8 ? fmt(out.pose_rms_g?.[i], 5, ' g') : fmt(out.turn_error_deg?.[i - 8], 2, '°'),
                ])}
              />
            )}
            <Raw value={out} title="查看任务结果" open={!out.chip_ids} />
            {good && (out.hat_evidence || out.candidate) && (
              <Button id="adopt" onClick={adopt}>
                复核后填入候选
              </Button>
            )}
          </>
        )}
      </div>
    </>
  )
}
type Diff = {
  diff: { field: string; old: unknown; new: unknown }[]
  revision: string
  audits: Profile['audits']
  reset_imu: boolean
}
function Editor({ p }: { p: Profile }) {
  const { joint, scope, setProfile, isCurrentProfile, drafts, saveDrafts: save } = useStation()
  const { notify, show } = useFeedback()
  const [step, go] = useState<Step>('axis')
  const key = step === 'axis' ? joint.name : step
  const update = (fields: Fields) => save((d) => ({ ...d, [key]: { ...d[key], ...fields } }))
  const edit: Edit = async (section, fields, review = false) => {
    const req = { ...base(p), section, fields, review }
    const preview = await api<Diff>('edit', req)
    if (!isCurrentProfile(p)) return
    if (!preview.diff.length && p.saved) {
      save((d) => {
        const next = { ...d }
        if (d[section] === drafts[section]) delete next[section]
        return next
      })
      notify('档案未变化')
      return
    }
    const restoring = section === 'restore'
    const summary = (
      <>
        <p>
          本机 {p.unit} · {scopeNames[scope]}仍缺 {preview.audits[scope].issues.length}{' '}
          项。新版本只写入本机档案。
        </p>
        {restoring && (
          <p className="notice bad">
            恢复后需重新复核。{Object.keys(drafts).length > 0 && '恢复会清除本窗口尚未保存的测量。'}
          </p>
        )}
        {preview.reset_imu && (
          <p className="notice bad">
            板卡或总线信息变更会清除本机 IMU 参数和未保存的 IMU 测量。旧夹具记录按原板卡留存。
          </p>
        )}
        <table className="diff">
          <thead>
            <tr>
              <th>改动字段</th>
              <th>旧值</th>
              <th>新值</th>
            </tr>
          </thead>
          <tbody>
            {preview.diff.map((d) => (
              <tr key={d.field}>
                <td>
                  {keys[d.field.split('.').at(-1)!] || d.field}
                  <small>{d.field}</small>
                </td>
                <td>{describe(d.old)}</td>
                <td>{describe(d.new)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </>
    )
    if (
      !(await show(restoring ? '确认恢复旧版本' : '保存前核对', summary, restoring ? '确认恢复' : '确认保存'))
    )
      return
    if (!isCurrentProfile(p)) return
    const updated = await api<Profile>('edit', { ...req, commit: true })
    if (updated.revision !== preview.revision) throw Error('保存后摘要与预览不符，请重新核对')
    if (!isCurrentProfile(p)) return
    save((d) => {
      if (restoring) return {}
      const next = { ...d }
      if (d[section] === drafts[section]) delete next[section]
      if (preview.reset_imu) delete next.imu
      return next
    })
    setProfile(updated)
    const next = updated.audits[scope].issues[0]
    notify(next ? '草稿已保存 · 下一项 ' + next : '草稿已保存，本级审计通过')
  }
  return (
    <div className="layout calibration">
      <div className="stack">
        <Viewer />
        <Stages p={p} go={go} />
        <section className="panel pad profile-summary">
          <h3>
            <Folder size={17} /> {p.unit}{' '}
            <Tag>{Object.keys(drafts).length ? '有未保存的修改' : p.saved ? '草稿已保存' : '未保存草稿'}</Tag>
          </h3>
          <p>local/{p.unit}/draft.json</p>
          <small>可在该目录放入已有 v2 calibration.json 和相对路径附件作为初始档案，原文件保持不变。</small>
        </section>
      </div>
      <section className="panel">
        <div className="segments" id="steps">
          {(Object.keys(pages) as Step[]).map((k) => (
            <button key={k} data-tab={k} className={k === step ? 'active' : ''} onClick={() => go(k)}>
              {pages[k]}
            </button>
          ))}
        </div>
        <div id="worksheet">
          {step === 'audit' ? (
            <Audit key={p.revision} p={p} go={go} edit={edit} />
          ) : (
            <Form
              key={key + p.revision}
              p={p}
              section={step}
              changes={drafts[key] || {}}
              update={update}
              edit={edit}
            />
          )}
        </div>
      </section>
    </div>
  )
}
export function Bench() {
  const { config, profile, setProfile } = useStation()
  const [error, setError] = useState('')
  useEffect(() => {
    if (profile || !config.bench) return
    const controller = new AbortController()
    api<Profile>('profile', { unit: 'robot-01' }, { signal: controller.signal })
      .then((record) => setProfile((old) => old ?? record))
      .catch((e) => {
        if (!controller.signal.aborted) setError(message(e))
      })
    return () => controller.abort()
  }, [profile, setProfile, config.bench])
  if (config.read_only) return <div className="notice">只读模式不读取或修改逐机档案。</div>
  if (!config.bench)
    return (
      <div className="notice">仿真专用模式不读取或修改逐机档案。请使用 make console 打开完整中控台。</div>
    )
  return profile ? (
    <Editor key={profile.unit} p={profile} />
  ) : (
    <div className="notice">{error || '读取本机审计结果…'}</div>
  )
}

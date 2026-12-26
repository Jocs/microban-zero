import { createRoot } from 'react-dom/client'
import {
  Box,
  ChevronRight,
  CircleHelp,
  Cpu,
  Gamepad2,
  HeartPulse,
  Layers,
  LayoutGrid,
  LockKeyhole,
  OctagonX,
  Radio,
  ScrollText,
  SlidersHorizontal,
  TriangleAlert,
} from 'lucide-react'
import {
  api,
  connect,
  fmt,
  message,
  scopeNames,
  source,
  titles,
  type Config,
  type Evidence,
  type Matrix,
  type Page,
} from './core'
import { Button, Facts, FeedbackProvider, Raw, Tag, useFeedback } from './ui'
import { Station, useStation } from './station'
import { Bench, BenchTools } from './Bench'
import { Control, ControlTools } from './Control'
import { Downloads, Highlights, Logs, RunMenu, hints, LiveEvents } from './Logs'
import { Health, JointTable, JointTrend, Timing } from './Monitor'
import { Viewer } from './viewer/Viewer'
import { sim } from './simulation'
import './index.css'

const nav = [
  ['overview', '总览', LayoutGrid],
  ['bench', '台架与标定', SlidersHorizontal],
  ['control', '操控', Gamepad2],
  ['logs', '日志与回放', ScrollText],
] as const
const checkNames: Record<string, string> = {
  distance: '前进距离',
  left: '左转',
  right: '右转',
  stand: '站立',
  stop: '停步',
  upright: '直立',
  no_collision: '碰撞',
  no_limit: '限位',
  controller: '控制器',
}
function MatrixResult({ m }: { m: Matrix }) {
  const failures = m.cases.filter((c) =>
    m.short ? !c.complete || c.fault || c.failed.some((k) => k !== 'complete') : !c.passed,
  )
  const count = m.short ? m.completed : m.passed
  const ok = m.short ? m.cycle_checks : m.passed === m.total
  return (
    <article>
      <strong>
        {m.kind} · {m.short ? '短测' : '完整动作矩阵'}
      </strong>
      <Tag tone={ok ? 'good' : 'bad'}>
        {count}/{m.total} · {m.short ? '完成' : '通过'}
      </Tag>
      <p>
        模型 {m.hash.slice(0, 12)} · 中止 {m.attempted - m.completed} 组 · 未跑 {m.total - m.attempted} 组
      </p>
      <p>
        {m.short
          ? '仅检查仿真流程，不评定步态。'
          : m.eligible
            ? '仿真验收达标，实机仍需独立核验。'
            : '未放行。'}
      </p>
      <small>{m.name}</small>
      {failures.length > 0 && (
        <details>
          <summary>失败用例 · {failures.length}</summary>
          {failures.map((c, i) => (
            <p key={i}>
              种子 {c.seed} · 延迟 {c.delay} 帧 · 回差 {c.backlash} rad ·{' '}
              {c.fault || c.failed.map((k) => checkNames[k] || k).join(' / ')}
              {c.limits.length > 0 ? ' · ' + c.limits.join(' / ') : ''}
              {!c.complete ? ' · 仅运行 ' + c.frames + ' 帧' : ''}
              {!m.short ? ' · 起步与前进 ' + fmt(c.walk_m, 4, ' m') : ''}
            </p>
          ))}
        </details>
      )}
    </article>
  )
}
function EvidenceView({ data: r }: { data: Evidence }) {
  const matrices = r.matrices.filter((m) => !m.error)
  const policies = r.policies.filter((p) => !p.error)
  const zero = r.zero.filter((z) => !z.error)
  const invalid = [...r.policies, ...r.matrices, ...r.zero].filter((m) => m.error)
  return (
    <>
      <p>兼容性、导出一致性、独立动作验收分别判定。实机运动未开放。</p>
      {r.error}
      <h3>独立仿真</h3>
      {matrices.length ? (
        matrices.map((m) => <MatrixResult key={m.name} m={m} />)
      ) : (
        <p className="empty">未找到匹配的验收矩阵</p>
      )}
      <h3>独立零速测试</h3>
      {zero.length ? (
        zero.map((z) => (
          <article key={z.name}>
            <strong>PPO · {z.hash.slice(0, 12)}</strong>
            <Tag tone={z.passed ? 'good' : 'bad'}>{z.passed ? '通过' : '未通过'}</Tag>
            <p>
              调用 {z.calls.toLocaleString('zh-CN')} 次 · 水平漂移 {fmt(z.drift_m * 1000, 3, ' mm')}
            </p>
            <small>{z.name}</small>
          </article>
        ))
      ) : (
        <p className="empty">没有匹配的零速记录</p>
      )}
      <h3>ONNX 导出一致性</h3>
      {policies.length ? (
        policies.map((p) => (
          <article key={p.id}>
            <strong>
              {p.kind} · {p.hash.slice(0, 12)}
            </strong>
            <Tag>{p.shadow_candidate ? 'PPO 一致' : '仅限仿真'}</Tag>
            <p>
              {p.schema} · {p.count} 组 · 最大误差 {p.max_error} · 训练器误差 {p.torch_error ?? '—'}
            </p>
            <Raw value={p} title="查看清单" />
          </article>
        ))
      ) : (
        <p className="empty">没有兼容策略</p>
      )}
      <h3>台架证据</h3>
      {r.bench.length ? (
        r.bench.map((b) => <Raw key={b.name} value={b} title={b.name} />)
      ) : (
        <p className="empty">未提供台架汇总报告</p>
      )}
      {invalid.length > 0 && <Raw value={invalid} title={`不兼容或缺少证据 · ${invalid.length} 项`} />}
      <Raw value={r.identity} title="当前模型与资产摘要" />
    </>
  )
}
type Doctor = {
  issues: string[]
  system: string
  python: string
  free_bytes: number
  thermal_zone0_c?: number
  memory_available_kib?: number
  load_1m?: number
}
function useChecks() {
  const { config, profile: p, setPlaying } = useStation()
  const { show } = useFeedback()
  return async () => {
    sim.end()
    setPlaying(false)
    const d = await api<Doctor>('doctor')
    const checks = [
      [
        '环境与软件',
        d.issues.length ? '受阻' : '通过',
        d.issues.join(' · ') || `Python ${d.python} · ${d.system}`,
      ],
      ['设备与权限', '未执行', config.bench ? '台架页指定节点后单独核对' : '默认离线，未打开任何设备'],
      ['C1 与实机反馈', '未执行', '需核对板号、双读凭据和逐轴身份'],
      [
        '实测标定',
        !p ? '未读取' : p.audits.all.issues.length ? '受阻' : '通过',
        p ? `${p.unit} · 整机缺 ${p.audits.all.issues.length} 项` : '在台架与标定打开本机档案',
      ],
      ['运动策略', '受阻', '仿真使用 MOCK。策略导出和动作验收见验收记录。'],
      ['现场保护与授权', '受阻', '实机运动接口未开放，仍需独立验证急停、防摔、看门狗及带载时序。'],
    ]
    await show(
      '环境自检',
      <>
        {checks.map(([title, state, why]) => (
          <article key={title}>
            <strong>{title}</strong>
            <Tag tone={state === '通过' ? 'good' : ''}>{state}</Tag>
            <p>{why}</p>
          </article>
        ))}
        <Facts
          rows={[
            ['服务端日志可用空间', fmt(d.free_bytes / 2 ** 30, 1, ' GB')],
            ['热区 0', fmt(d.thermal_zone0_c, 1, ' °C')],
            ['可用内存', fmt((d.memory_available_kib ?? NaN) / 1024, 0, ' MiB')],
            ['1 分钟系统负载', fmt(d.load_1m)],
          ]}
        />
        <Raw value={d} title="软件版本与手工核对项" />
      </>,
    )
  }
}
function Generate({ tools }: { tools: ReturnType<typeof useGeneration> }) {
  const { generate, config, live, task } = tools
  if (config.read_only) return <p>只读模式。用 make demo 或 make simulate 生成记录后刷新。</p>
  if (live) return <p>结束仿真后可创建新的离线演示。</p>
  return (
    <div className="actions">
      <Button id="make-demo" icon={Layers} onClick={() => task(generate(false))}>
        生成 MOCK 演示
      </Button>
      <Button id="make-sim" className="primary" icon={Box} onClick={() => task(generate(true))}>
        生成 MuJoCo 演示
      </Button>
    </div>
  )
}
function useGeneration() {
  const { generate, config, live } = useStation()
  const { close } = useFeedback()
  return {
    generate,
    config,
    live,
    task: async (request: Promise<void>) => {
      close()
      await request
    },
  }
}
function Help({ tools }: { tools: ReturnType<typeof useGeneration> }) {
  return (
    <>
      <h3>回看一次 IMU 故障</h3>
      <p>
        先选演示记录。拖动模型旋转，滚轮缩放，点选关节查看曲线。点击关键事件进入第 400、401、405
        帧。空格播放，方向键逐帧移动。
      </p>
      <h3>操控仿真</h3>
      <p>
        在操控页启动固定基座 MuJoCo，申请控制并单独使能。按住 W 请求前进，A / D 转向，S 浅蹲，C
        回中，松开停步。仿真使用 MOCK，动作请求不能证明步态达标。
      </p>
      <h3>台架与标定</h3>
      <p>
        先结束实时仿真，按实物创建档案。所有资料保存在本机。板卡附件与各组姿态要求见
        docs/diagnostics.md。实机运动未开放。
      </p>
      <h3>创建新记录</h3>
      <Generate tools={tools} />
      <p>每次单独保存在 runs/console/，保留已有记录。</p>
    </>
  )
}
function useBlockDetails() {
  const { frame: f, setPlaying } = useStation()
  const { show } = useFeedback()
  const checks = useChecks()
  const blocked = f?.reason
  return () => {
    sim.end()
    if (!blocked || !f) return checks()
    setPlaying(false)
    const [title, desc] = (Object.hasOwn(hints, blocked) && hints[blocked]) || [
      '控制器阻断',
      '检查原始记录，排除故障后再操作。',
    ]
    return show(
      title,
      <>
        <p>{desc}</p>
        <Facts
          rows={[
            ['原始原因', blocked],
            ['记录帧', f.frame],
            [
              '涉及设备',
              f.bad?.length ? 'ID ' + f.bad.join(', ') : blocked.startsWith('imu') ? '躯干 IMU' : '—',
            ],
            ['反馈核对', f.feedback_error],
            ['IMU 年龄', fmt(f.age, 1, ' ms')],
            ['新目标', f.target ? '已生成' : '无'],
            ['状态', f.state],
          ]}
        />
      </>,
    )
  }
}
function Header() {
  const checks = useChecks()
  const { frame: f, live, data, page, online, owner, config, profile, scope, setPlaying } = useStation()
  const { show } = useFeedback()
  const block = useBlockDetails()
  const tools = useGeneration()
  const item = data?.item,
    cal = page === 'bench',
    idle = page === 'control' && !live
  const who = live ? (owner ? '本窗口' : live.busy ? '其他窗口' : '未接管') : cal ? '禁止运动' : '只读'
  const current = cal
    ? config.read_only
      ? '只读模式'
      : '标定草稿'
    : live
      ? online
        ? '实时仿真'
        : '状态未知'
      : idle
        ? '仿真待机'
        : item
          ? '历史回放'
          : '离线查看'
  const what = cal
    ? profile?.unit
    : live
      ? 'MuJoCo · 固定基座'
      : idle
        ? 'MuJoCo'
        : item
          ? source(item)
          : '本地 CAD'
  const policy = cal
    ? ''
    : live || idle
      ? 'MOCK'
      : item?.scenario === 'shadow'
        ? data?.details?.binding?.hash
          ? 'PPO'
          : '待核验'
        : item?.policy
  const stamp = cal || idle ? '' : live ? live.run_id?.slice(0, 7) : item?.run_id?.slice(0, 7)
  const range = cal ? scope : 'all'
  const inspection = !cal && !live && !idle && item?.scenario === 'bus' && data?.details?.ids
  const axes = inspection
    ? '指定 ' + inspection.length + ' 轴'
    : scopeNames[range] + ' ' + config.scopes[range].length + ' 轴'
  const clock = live
    ? online
      ? `#${f?.frame ?? '—'}`
      : '快照过期'
    : f
      ? fmt(f.ms == null ? null : f.ms / 1000, 2, ' s')
      : ''
  const blocked = f?.reason
  return (
    <header>
      <div className="wrap bar">
        <a className="logo" href="#overview">
          <img src="/robot.svg" width={48} height={46} alt="" />
          Microban<span>Zero</span>
        </a>
        <nav id="nav" aria-label="中控台">
          {nav.map(([k, name, Icon]) => (
            <a key={k} href={'#' + k} aria-current={page === k ? 'page' : undefined}>
              <Icon size={19} />
              {name}
            </a>
          ))}
        </nav>
        <div className="tools">
          <Button id="doctor" icon={HeartPulse} onClick={checks}>
            环境自检
          </Button>
          <button
            id="help"
            aria-label="使用说明"
            title="使用说明"
            onClick={() => {
              sim.end()
              setPlaying(false)
              show('使用说明', <Help tools={tools} />)
            }}
          >
            <CircleHelp size={21} />
          </button>
        </div>
      </div>
      <div id="status">
        <div className="wrap bar" id="strip">
          <div className="bar" id="strip-inner">
            <div className="bar source-info">
              <Radio size={17} />
              <strong>{current}</strong>
              <span className="max-w-[26vw] truncate" title={what}>
                {what}
              </span>
              {policy && <span>策略 {policy}</span>}
              <span>{axes}</span>
              {stamp && <code>#{stamp}</code>}
            </div>
            <div className="bar state-info">
              {clock && <span>{clock}</span>}
              {f && <b>{live && !online ? '未知' : f.state}</b>}
              <span>{who}</span>
              <span>扭矩未知</span>
              <Button className="quiet" id="block" onClick={block}>
                {blocked ? (
                  <>
                    <TriangleAlert size={14} />
                    {hints[blocked]?.[0] || blocked}
                  </>
                ) : (
                  <>
                    <LockKeyhole size={14} />
                    实机未使能
                  </>
                )}
              </Button>
            </div>
          </div>
          {live && owner && (
            <Button id="global-stop" className="danger small" icon={OctagonX} onClick={sim.stop}>
              停步
            </Button>
          )}
        </div>
      </div>
    </header>
  )
}
function Alerts() {
  const block = useBlockDetails()
  const tools = useGeneration()
  const {
    browsing,
    frame: f,
    data: d,
    loading,
    live,
    online,
    candidate,
    setCandidate,
    page,
    config,
  } = useStation()
  if (page === 'bench' && config.running)
    return (
      <div className="notice flex-wrap">
        <TriangleAlert size={18} />
        仍有仿真运行，保存档案和台架任务已暂停。
        <a className="underline" href="#control">
          返回操控，结束仿真
        </a>
      </div>
    )
  if (live && !online)
    return (
      <div className="notice bad">
        <TriangleAlert size={18} />
        连续 500 ms 未收到新快照，状态未知。
      </div>
    )
  if (!browsing) return null
  if (loading) return <div className="notice">读取本地记录…</div>
  if (!d)
    return (
      <section className="notice intro">
        <div>
          <b>还没有运行记录</b>
          <p>make demo 生成模拟总线记录，make simulate 生成自由基座物理仿真。当前显示 CAD 零位。</p>
        </div>
        <Generate tools={tools} />
      </section>
    )
  const error = d.error || d.item.reason
  if (error)
    return (
      <div className="notice bad">
        <TriangleAlert size={18} />
        {error}
      </div>
    )
  if (f?.reason)
    return (
      <button id="fault" className={'notice ' + (f.state === 'FAULT' ? 'bad' : '')} onClick={block}>
        <TriangleAlert size={18} />第 {f.frame} 帧 · {hints[f.reason]?.[0] || f.reason} · {f.reason} ·{' '}
        {f.target ? '有目标' : '无新目标'}
        {f.enabled == null ? '' : f.enabled ? ' · 执行器仍启用' : ' · 执行器已禁用'}
        <ChevronRight size={18} />
      </button>
    )
  if (f?.state === 'SHADOW')
    return (
      <div className="notice flex-wrap">
        零速影子推理 · 接收年龄不能证明采样年龄 · 候选目标未下发
        <button id="candidate" className="small" onClick={() => setCandidate(!candidate)}>
          {candidate ? '查看反馈姿态' : '查看候选姿态'}
        </button>
      </div>
    )
  return null
}

function OverviewTools() {
  const { config, live, setPlaying } = useStation()
  const { show } = useFeedback()
  async function evidence() {
    setPlaying(false)
    const data = await api<Evidence>('evidence')
    await show('策略与验收记录', <EvidenceView data={data} />)
  }
  return (
    <>
      {live ? (
        <Button icon={ScrollText} id="history" onClick={sim.detach}>
          返回回放
        </Button>
      ) : (
        <RunMenu />
      )}
      <Button id="evidence" icon={Cpu} onClick={evidence}>
        验收记录
      </Button>
      {!config.read_only && (
        <Button id="enter" icon={Gamepad2} className="primary" onClick={() => (location.hash = 'control')}>
          {live ? '返回操控' : '仿真操控'}
        </Button>
      )}
    </>
  )
}
function Overview() {
  const { live } = useStation()
  return (
    <div className="layout overview">
      <Viewer />
      <div className="stack side">
        <Health />
        <JointTrend />
      </div>
      <JointTable />
      <div className="stack below">
        {live ? <LiveEvents /> : <Highlights />}
        <Timing />
      </div>
    </div>
  )
}
const views: Record<Page, [React.ComponentType, React.ComponentType]> = {
  overview: [OverviewTools, Overview],
  logs: [Downloads, Logs],
  control: [ControlTools, Control],
  bench: [BenchTools, Bench],
}
function App() {
  const { page } = useStation()
  const [Tools, Page] = views[page]
  return (
    <div data-page={page}>
      <Header />
      <main className="wrap">
        <div className="bar titlebar">
          <h1>{titles[page]}</h1>
          <div id="page-tools" className="bar">
            <Tools />
          </div>
        </div>
        <div id="alerts" role="status">
          <Alerts />
        </div>
        <Page />
      </main>
    </div>
  )
}
const root = createRoot(document.getElementById('root')!)
connect()
  .then((initial: Config) =>
    root.render(
      <FeedbackProvider>
        <Station initial={initial}>
          <App />
        </Station>
      </FeedbackProvider>,
    ),
  )
  .catch((e) =>
    root.render(
      <main className="wrap pt-16">
        <div className="notice bad">中控台初始化失败 · {message(e)}</div>
      </main>,
    ),
  )

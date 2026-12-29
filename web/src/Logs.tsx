import { useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowRight,
  ChevronRight,
  Clock3,
  Download,
  Folder,
  History as HistoryIcon,
  Layers,
  Play,
  Radio,
  RefreshCw,
  ScrollText,
} from 'lucide-react'
import { api, date, fmt, message, runName, saveBlob, states, type EventRow } from './core'
import { requests } from './simulation'
import { useStation } from './station'
import { Button, Panel, Raw, Tag, useFeedback } from './ui'
import { Dropdown } from './Dropdown'
import { Viewer } from './viewer/Viewer'
import { FrameDetail, JointTrend, Timing } from './Monitor'

export const hints: Record<string, [string, string]> = {
  imu_stale: ['IMU 样本过期', '本帧抑制新目标。请检查 IMU 有效位、样本序号和采样时间。'],
  imu_timeout: ['IMU 超时锁定', '连续两轮缺少新样本或年龄达到 40 ms。恢复供数后仍需人工复位。'],
  bus_snapshot: ['总线反馈无效', '核对缺失 ID、重复应答、坏包或非有限值。该轮不展示关节角。'],
  bus_error: ['总线异常', '检查对应原始收发包及校验结果。'],
  feedback_limit: ['反馈越界', '检查轴顺序、零位及安全角域。'],
  attitude: ['姿态越界', '检查躯干重力方向、安装矩阵与有效位。'],
  bad_packet: ['校验失败', '检查包长、应答 ID、串口和校验和。'],
  invalid_sample: ['采样失败', '核对驱动、供电和线路。'],
  recovered: ['IMU 恢复供数', '请核对控制器状态，恢复供数不会自动解锁。'],
}
const names: Record<string, string> = {
  ...states,
  ...requests,
  start: '启动仿真',
  control_timeout: '控制漏周期',
  read_packet: '读取反馈',
  ...Object.fromEntries(Object.entries(hints).map(([k, [title]]) => [k, title])),
}
const modules = { control: '控制器', session: '操控', imu: 'IMU', bus: '总线' }
const tasks: Record<string, string> = {
  doctor: '环境自检',
  profile: '打开档案',
  generate: '生成演示',
  start: '启动或查看仿真',
  edit: '保存标定',
  sign: '保存复核版',
  bench: '台架任务',
  boardstatus: '读取板端状态',
  boardprepare: '核对板端访问',
  boardrun: '板端只读诊断',
  replay: '逐帧复算',
}
type JournalEntry = {
  code: string
  result: string
  time: number
  section?: string
  revision?: string
  run?: string
}

export function RunMenu() {
  const { config, data, openRun } = useStation()
  const options = useMemo(
    () => config.runs.map((r) => ({ value: r.id, label: runName(r), description: date(r.changed) })),
    [config.runs],
  )
  return options.length ? (
    <Dropdown
      id="source"
      label="选择运行记录"
      icon={Layers}
      value={data?.item.id ?? ''}
      placeholder="选择记录"
      onChange={openRun}
      options={options}
    />
  ) : null
}
function eventName(code: string) {
  return Object.hasOwn(names, code) ? names[code] : code
}
function Events({ items, follow = false, id }: { items: EventRow[]; follow?: boolean; id: string }) {
  const { rows, seek, frame } = useStation()
  const list = useRef<HTMLDivElement>(null)
  const n = frame?.frame ?? -1
  const active = items.findLastIndex((e) => e.frame <= n)
  useEffect(() => {
    const target = list.current?.children[active] as HTMLElement | undefined
    if (follow && target) list.current!.scrollTop = Math.max(0, target.offsetTop - 50)
  }, [follow, active])
  return (
    <div className="events" id={id} ref={list}>
      {items.length ? (
        items.map((e, i) => (
          <button
            key={i}
            className={`event ${e.level} ${e.frame === n ? 'current' : ''}`}
            data-frame={e.frame}
            onClick={() => seek(rows.findIndex((f) => f.frame === e.frame))}
          >
            <span className="event-dot" />
            <span>
              {eventName(e.code)}
              {e.ids.length ? ' · ' + e.ids.join(', ') : ''}
              <small>
                {e.code} · {fmt(e.ms == null ? null : e.ms / 1000, 2, ' s')}
              </small>
            </span>
            <code>#{e.frame}</code>
            <ChevronRight size={15} />
          </button>
        ))
      ) : (
        <p className="empty">没有匹配事件</p>
      )}
    </div>
  )
}
export function Highlights() {
  const { data } = useStation()
  const events = data?.events || []
  const important = events.filter((e) => e.level !== 'info' || e.code === 'recovered')
  return (
    <Panel
      icon={Clock3}
      title="关键事件"
      extra={
        <Button
          id="all-events"
          icon={ArrowRight}
          className="quiet small reverse"
          onClick={() => (location.hash = 'logs')}
        >
          全部日志
        </Button>
      }
    >
      <Events id="important" items={(important.length ? important : events).slice(0, 4)} />
    </Panel>
  )
}
export function LiveEvents() {
  const { live } = useStation()
  return (
    <Panel title="实时事件" icon={ScrollText}>
      <div id="live-events">
        {live?.events.length ? (
          live.events
            .slice(-10)
            .reverse()
            .map((e, i) => (
              <div className="bar" key={i}>
                <code>#{e.frame}</code>
                <strong>{eventName(e.code)}</strong>
                <small>{e.code}</small>
              </div>
            ))
        ) : (
          <p className="empty">暂无事件</p>
        )}
      </div>
    </Panel>
  )
}
function Filters() {
  const { data, config, setPlaying } = useStation()
  const { show } = useFeedback()
  const [level, setLevel] = useState(''),
    [module, setModule] = useState(''),
    [id, setId] = useState(''),
    [query, setQuery] = useState('')
  const [follow, setFollow] = useState(true)
  const events = (data?.events || []).filter(
    (e) =>
      (!level || e.level === level) &&
      (!module || e.module === module) &&
      (!id || e.ids.includes(+id)) &&
      (!query || [e.code, eventName(e.code)].join(' ').toLowerCase().includes(query.toLowerCase())),
  )
  async function journal() {
    setPlaying(false)
    const r = await api<{ rows: JournalEntry[]; error?: string }>('journal')
    await show(
      '本次中控操作',
      <>
        {r.error && <p className="notice bad">操作记录不完整 · {r.error}</p>}
        <p>当前服务最近 150 条操作。仿真按键、控制权和故障事件保存在对应运行中。</p>
        {!r.rows.length && <p className="empty">本次尚无操作</p>}
        {r.rows
          .slice()
          .reverse()
          .map((row, i) => (
            <article key={i}>
              <strong>
                {tasks[row.code] || row.code}
                {row.section ? ' · ' + row.section : ''}
              </strong>
              <Tag
                tone={['FAIL', 'BLOCKED'].includes(row.result) ? 'bad' : row.result === 'PASS' ? 'good' : ''}
              >
                {row.result}
              </Tag>
              <p>
                {date(row.time)}
                {row.run ? ' · 运行 #' + row.run.slice(0, 7) : ''}
                {row.revision ? ' · 档案 ' + row.revision.slice(0, 10) : ''}
              </p>
            </article>
          ))}
        <Raw value={r.rows} title="完整操作字段" />
      </>,
    )
  }
  return (
    <Panel
      title="事件日志"
      icon={ScrollText}
      extra={
        <span className="count" id="total">
          {events.length}
        </span>
      }
    >
      <div className="filters">
        <Dropdown
          id="level"
          label="级别"
          value={level}
          onChange={setLevel}
          options={[
            { value: '', label: '所有级别' },
            { value: 'error', label: '错误' },
            { value: 'warn', label: '警告' },
            { value: 'info', label: '信息' },
          ]}
        />
        <Dropdown
          id="module"
          label="模块"
          value={module}
          onChange={setModule}
          options={[
            { value: '', label: '所有模块' },
            ...Object.entries(modules).map(([value, label]) => ({ value, label })),
          ]}
        />
        <Dropdown
          id="event-axis"
          label="事件 ID"
          value={id}
          onChange={setId}
          options={[
            { value: '', label: '全部 ID' },
            ...config.joints.map((j) => ({ value: String(j.id), label: 'ID ' + j.id })),
          ]}
        />
        <input
          id="reason"
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="故障原因或操作"
          aria-label="搜索事件"
        />
      </div>
      <Events items={events} follow={follow} id="events" />
      <div className="foot bar">
        <label>
          <input type="checkbox" id="follow" checked={follow} onChange={(e) => setFollow(e.target.checked)} />{' '}
          跟随回放
        </label>
        <Button className="quiet small" id="journal" onClick={journal}>
          本次操作记录
        </Button>
      </div>
    </Panel>
  )
}
function Catalog() {
  const { data, config, refreshList, openRun } = useStation()
  const [query, setQuery] = useState('')
  const records = config.runs.filter((r) =>
    [r.name, r.run_id, r.version, runName(r), r.result, date(r.changed)]
      .join(' ')
      .toLowerCase()
      .includes(query.toLowerCase()),
  )
  return (
    <Panel
      title="运行记录"
      icon={Folder}
      extra={
        <Button id="refresh-runs" className="quiet small" icon={RefreshCw} onClick={refreshList}>
          刷新
        </Button>
      }
    >
      <div className="pad filters">
        <input
          id="run-search"
          aria-label="筛选运行记录"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="时间、来源、场景、版本或结果"
        />
      </div>
      <div id="catalog">
        {records.length ? (
          records.map((r) => (
            <button
              key={r.id}
              className={'record ' + (data?.item.id === r.id ? 'selected' : '')}
              onClick={() => openRun(r.id)}
            >
              <strong>{runName(r)}</strong>
              <small>
                {date(r.changed)} · v{r.version || '—'} ·{' '}
                {r.error || (data?.item.id === r.id && data.error)
                  ? '记录异常'
                  : r.result
                    ? '原始结果 ' + r.result
                    : '待核验'}
              </small>
              <ChevronRight size={16} />
            </button>
          ))
        ) : (
          <p className="empty">未找到运行记录</p>
        )}
      </div>
    </Panel>
  )
}
function Replay() {
  const { data, seek, setPlaying } = useStation()
  const [result, setResult] = useState<React.ReactNode>()
  const pending = useRef<AbortController | null>(null)
  useEffect(() => {
    setResult(undefined)
    return () => pending.current?.abort()
  }, [data])
  async function replay() {
    const controller = new AbortController()
    pending.current = controller
    setPlaying(false)
    setResult('正在逐帧复算…')
    try {
      const r = await api<{ frames: number; max_error: number; detected: number }>(
        'replay',
        { run: data?.item.id },
        { signal: controller.signal },
      )
      if (controller.signal.aborted) return
      setResult(
        <>
          <Tag tone="good">复算通过</Tag> {r.frames} 帧 · 最大目标误差 {r.max_error} rad · 副本改动检出于{' '}
          <b>第 {r.detected} 帧</b>
        </>,
      )
    } catch (err) {
      if (controller.signal.aborted) return
      setResult(
        <>
          <Tag tone="bad">复算失败</Tag> {message(err)}
        </>,
      )
      const match = message(err).match(/frame (\d+)/)
      if (match) seek(+match[1])
    }
  }
  return (
    <Panel
      title="逐帧复算"
      icon={HistoryIcon}
      extra={
        <Button
          id="replay"
          className="small primary"
          disabled={!data?.recompute}
          icon={Play}
          onClick={replay}
        >
          开始复算
        </Button>
      }
    >
      <div className="pad" id="replay-result" role="status">
        {result ??
          (data?.recompute
            ? '从原始输入重算 600 帧。在内存副本中修改第 175 帧右膝目标，验证能否定位差异。'
            : data?.error || '仅两种 600 帧冻结演示支持复算，其余记录可逐帧查看。')}
      </div>
    </Panel>
  )
}

export function Downloads() {
  const { data, setPlaying } = useStation()
  const { show } = useFeedback()
  async function choose() {
    if (!data) return
    setPlaying(false)
    const full = await show(
      '导出到本机',
      <p>
        默认保存本段的版本、时序、事件、受影响 ID
        和资产摘要。完整记录保留原始数据、板号和本地路径，请仅保留在受信任的本机。
      </p>,
      '保存脱敏摘要',
    )
    if (!full) return
    const value = await api('summary', { run: data.item.id, offset: data.offset })
    saveBlob(
      new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' }),
      'microban-summary.json',
    )
  }
  async function complete() {
    setPlaying(false)
    if (
      await show(
        '确认保存完整记录',
        '原始日志和摘要可能包含板号、逐机信息、原始收发包和签核信息。仅保存到受信任的本机。',
        '保存 ZIP',
        true,
      )
    )
      saveBlob(await api<Blob>('download', { run: data?.item.id, confirm: true }), 'microban-record.zip')
  }
  return (
    <>
      <RunMenu />
      <Button id="downloads" onClick={choose} disabled={!data} icon={Download} className="primary">
        导出摘要
      </Button>
      <Button
        id="export-raw"
        onClick={complete}
        disabled={!data}
        title="保存完整记录"
        aria-label="保存完整记录"
        icon={Folder}
      />
    </>
  )
}
export function Logs() {
  const { data: d, openRun } = useStation()
  return (
    <div className="layout logs">
      <div className="stack">
        <Viewer />
        {d && (d.offset > 0 || d.next != null) && (
          <div className="bar page-links">
            <Button disabled={!d.offset} onClick={() => openRun(d.item.id, d.offset - d.page_size, 0)}>
              上段
            </Button>
            <span>
              从第 {d.offset} 帧开始 · 本段 {d.frames.length} 帧
            </span>
            <Button disabled={!d.next} onClick={() => openRun(d.item.id, d.next!, 0)}>
              下段
            </Button>
          </div>
        )}
        <Replay key={d?.item.id} />
        <JointTrend />
        {d?.details && (
          <Panel title="诊断采集" icon={Radio}>
            <div className="pad">
              {d.item.scenario === 'shadow' && (
                <>
                  <p className="notice">候选目标未下发。只有接收时刻，采样年龄未验收。</p>
                  <p className="mt-3 text-sm">
                    {d.details.binding?.error || '匹配 PPO 导出 · ' + d.details.binding?.hash?.slice(0, 12)}
                  </p>
                </>
              )}
              <Raw value={d.details} title="采集摘要" open />
              {!!d.raw_count && (
                <Raw value={d.packets} title="原始总线事务 · 最多显示 200 条，按下一帧关联" />
              )}
            </div>
          </Panel>
        )}
        <Catalog />
      </div>
      <div className="stack">
        <Filters key={d?.item.id} />
        <FrameDetail />
        <Timing />
      </div>
    </div>
  )
}

import { useEffect, useMemo, useRef, useState } from 'react'
import { trainable } from './motion'
import {
  ArrowLeft,
  ArrowRight,
  ChartNoAxesCombined,
  ClipboardList,
  Download,
  Dumbbell,
  History,
  Layers,
  ListFilter,
  RotateCcw,
  SplitSquareHorizontal,
  TriangleAlert,
} from 'lucide-react'
import { api, date, deg, fmt, label, triple } from '../core'
import { useStation } from '../station'
import { Button, Facts, JointSelect, Panel, Raw, Tag } from '../ui'
import { Dropdown } from '../Dropdown'
import { useLab, usePoll, useRead } from './context'
import { download, Pager } from './Library'
import { BenchTable, Verification, Related, ScoreTable } from './Results'
import { Stage, pair } from './Stage'
import { Plot, Timeline, useClock } from './Timeline'
import {
  atTime,
  clipId,
  eventNames,
  fault,
  isOriginal,
  isTraining,
  sourceNames,
  states,
  taskNames,
  type Episode,
  type Frame,
  type FrameEvent,
  type Item,
  type Meta,
  type Page,
  type Report,
  type Score,
  type Stored,
} from './types'

export function episodeTitle(m: Meta) {
  const c = m.conditions
  return (
    (m.iteration ? '第 ' + m.iteration + ' 轮 · ' : '') +
    (sourceNames[m.source] ?? m.source) +
    ' · ' +
    c.domain.delay * 20 +
    ' ms / ' +
    c.domain.backlash +
    ' rad · 种子 ' +
    c.seed
  )
}
export function useEpisode(run: string, ident: string) {
  const key = run && ident ? run + '/' + ident : ''
  const [data, set] = useState<{ key: string; value?: Episode; error?: string }>()
  usePoll(
    key,
    0,
    async (signal) => {
      const load = (offset: number) =>
        api<Episode>('labreplay', { run_id: run, eval_id: ident, offset, limit: 250 }, { signal })
      const res = await load(0)
      while (res.frames.length < res.total) {
        const next = await load(res.frames.length)
        if (!next.frames.length || next.total !== res.total) throw Error('评估分页不完整')
        res.frames.push(...next.frames)
      }
      if (
        res.frames.some(
          (f, i) => f.frame !== i || f.sim_ms !== i * 20 || f.run_id !== run || f.eval_id !== ident,
        )
      )
        throw Error('轨迹帧或来源不一致')
      if (!signal.aborted) set({ key, value: res })
    },
    (error) => set({ key, error }),
  )
  return data?.key === key ? data : { key }
}
function HistoryList({ select, other = false }: { select: (id: string) => void; other?: boolean }) {
  const [task, choose] = useState('')
  const [status, state] = useState('')
  const [search, filter] = useState('')
  const [seed, setSeed] = useState('')
  const [source, setSource] = useState('')
  const [since, setSince] = useState('')
  const [version, setVersion] = useState('')
  const [offset, go] = useState(0)
  const { data, error } = useRead<Page<Item>>('lablist', {
    task,
    status,
    search,
    offset,
    limit: 12,
    seed: seed ? +seed : undefined,
    source,
    since: since ? new Date(since + 'T00:00:00').getTime() / 1000 : undefined,
    version: version ? +version : undefined,
  })
  return (
    <Panel icon={ListFilter} title={other ? '选择 B 组记录' : '实验记录'} extra={<Tag>本机 · 仅仿真</Tag>}>
      <div className="pad lab-stack">
        <div className="lab-bar lab-filters">
          <input
            aria-label="搜索实验"
            type="search"
            value={search}
            placeholder="运行号、动作名称"
            onChange={(e) => {
              filter(e.target.value)
              go(0)
            }}
          />
          <select
            aria-label="筛选任务"
            value={task}
            onChange={(e) => {
              choose(e.target.value)
              go(0)
            }}
          >
            <option value="">全部任务</option>
            {Object.entries(taskNames).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
          <select
            aria-label="筛选状态"
            value={status}
            onChange={(e) => {
              state(e.target.value)
              go(0)
            }}
          >
            <option value="">全部状态</option>
            {Object.entries(states).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
          <select
            aria-label="筛选来源"
            value={source}
            onChange={(e) => {
              setSource(e.target.value)
              go(0)
            }}
          >
            <option value="">全部来源</option>
            {Object.entries(sourceNames)
              .filter(([k]) => k !== 'sample')
              .map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
          </select>
          <input
            aria-label="筛选种子"
            placeholder="种子"
            type="number"
            min="0"
            value={seed}
            onChange={(e) => {
              setSeed(e.target.value)
              go(0)
            }}
          />
          <input
            aria-label="筛选动作版本"
            placeholder="版本"
            type="number"
            min="1"
            value={version}
            onChange={(e) => {
              setVersion(e.target.value)
              go(0)
            }}
          />
          <label>
            开始于{' '}
            <input
              aria-label="最早日期"
              type="date"
              value={since}
              onChange={(e) => {
                setSince(e.target.value)
                go(0)
              }}
            />
          </label>
        </div>
        {error && <p className="lab-error">{error}</p>}
        {data && !data.total && (
          <p className="empty">没有匹配的记录。可从训练台运行快速验证或打开浅蹲示例。</p>
        )}
        {data?.items.map((s) => (
          <article className="history-row" key={s.run_id}>
            <div>
              <h3>
                {taskNames[s.task]} {s.clip && ' · ' + s.clip.name + ' v' + s.clip.version}
              </h3>
              <p>
                <code>#{s.run_id.slice(0, 8)}</code> · {date(s.created)} · 种子 {s.options.seed} ·{' '}
                {isOriginal(s.task) ? '原机 XL330' : 'CAD ' + s.physics.cad_sha256.slice(0, 8)}
              </p>
            </div>
            <div>
              <Tag tone={s.complete_evidence ? '' : 'bad'}>{states[s.state]}</Tag>{' '}
              {s.checkpoint ? '第 ' + s.checkpoint + ' 轮 · ' : ''}
              {s.episodes} 条评估
              <p>
                {!s.compatible && !isOriginal(s.task) ? '模型不匹配 · ' : ''}
                {s.complete_evidence ? '实验记录 · 未放行' : '证据不完整'} · {s.reason ?? s.phase}
              </p>
            </div>
            <Button
              icon={ArrowRight}
              className="small reverse"
              disabled={other && !s.episodes}
              onClick={() => select(s.run_id)}
            >
              查看
            </Button>
          </article>
        ))}
        {data && <Pager total={data.total} size={12} offset={offset} go={go} />}
      </div>
    </Panel>
  )
}
export function describeEvent(e: FrameEvent, joints: ReturnType<typeof useStation>['config']['joints']) {
  const j = joints.find((j) => j.id === e.id)
  const target = j ? ' · ' + label(j) + ' ID ' + j.id + ' · ' + fmt(e.value, 5, ' rad') : ''
  const bounds = e.bounds ? '，范围 ' + e.bounds.join('～') + ' rad · 容差 ' + e.tolerance_rad + ' rad' : ''
  const condition = e.feet
    ? ' · ' + feet(e.feet)
    : e.command
      ? ' · ' + command(e.command)
      : e.reason
        ? ' · ' + e.reason
        : ''
  return (eventNames[e.code] ?? e.code) + target + bounds + condition
}
export const feet = (f: boolean[]) =>
  f[0] && f[1] ? '双足着地' : f[0] ? '仅左足' : f[1] ? '仅右足' : '双足离地'
export const command = (v: number[]) =>
  fmt(v[0], 2) + ' / ' + fmt(v[1], 2, ' m/s') + ' · ' + fmt(v[2], 2, ' rad/s')
export function FrameFacts({ frame: f }: { frame: Frame }) {
  const { index, config } = useStation()
  const n = f.q_rad[index],
    r = f.ref_rad?.[index],
    g = f.target_rad?.[index]
  const value = (v?: number) => (v == null ? '—' : fmt(v, 5, ' rad') + ' · ' + deg(v))
  return (
    <div className="lab-facts">
      <p>
        <b>
          {label(config.joints[index])} {config.joints[index].id}
        </b>{' '}
        · 第 {f.frame} 帧 · {fmt(f.sim_ms / 1000, 2, ' s')}
      </p>
      {f.events
        .filter((e) => fault(e.code))
        .map((e, i) => (
          <p key={i} className="lab-error">
            ⚠ {describeEvent(e, config.joints)}
          </p>
        ))}
      <Facts
        rows={[
          ['参考角', value(r)],
          [f.ref_rad && f.source === 'policy' ? '修正后请求' : '请求角', value(f.desired_rad?.[index])],
          ['受保护目标', value(g)],
          ['实际施加', value(f.applied_rad?.[index])],
          ['反馈角', value(n)],
          ['绝对误差', fmt(r != null ? Math.abs(n - r) : g != null ? Math.abs(n - g) : null, 5, ' rad')],
          ['足底接触', feet(f.feet)],
          ['躯干高度', f.root_xyz_m ? fmt(f.root_xyz_m[2] * 1000, 2, ' mm') : '无位移数据'],
          ['位置 XYZ', f.root_xyz_m ? triple(f.root_xyz_m, 4) + ' m' : '—'],
          ['本帧滑移', fmt(f.slip_m == null ? null : f.slip_m * 1000, 3, ' mm')],
          ['速度指令', command(f.command)],
          ['新触地法向力', f.touchdown_n == null ? '未测' : fmt(f.touchdown_n, 2, ' N')],
        ]}
      />
      {f.events
        .filter((e) => !fault(e.code))
        .map((e, i) => (
          <p key={i}>{describeEvent(e, config.joints)}</p>
        ))}
      <Raw value={f} title="本帧全部数据" />
    </div>
  )
}
function Summary({ m }: { m: Meta }) {
  const v = m.metrics
  return (
    <div className="lab-summary">
      <b>
        {sourceNames[m.source]} {m.iteration ? '· 第 ' + m.iteration + ' 轮' : ''}
      </b>
      <Tag tone={v.complete ? 'good' : 'bad'}>
        {v.complete ? '完整执行' : '提前终止'} · {v.frames}/{v.planned_frames} 步
      </Tag>
      <Facts
        rows={[
          ['活动轴平均绝对误差', fmt(v.active_mae_rad, 6, ' rad')],
          ['最大水平漂移', fmt(v.peak_drift_mm, 3, ' mm')],
          ['双足累计滑移', fmt(v.slip_mm, 3, ' mm')],
          [
            v.drop_25_to_75_mm != null ? '第 25 到 75 帧下降' : '最大下降',
            fmt(v.drop_25_to_75_mm ?? v.drop_mm, 3, ' mm'),
          ],
          ['水平位移 X / Y', fmt(v.dx_m, 4) + ' / ' + fmt(v.dy_m, 4, ' m')],
          ['偏航', fmt(v.yaw_deg, 2, '°')],
          ['双足接触', v.both_feet + ' 帧'],
          ['跌倒 / 碰撞 / 越限', v.fall + ' / ' + v.collision + ' / ' + v.limit + ' 帧'],
          ['力矩饱和', fmt(v.saturation_ratio == null ? null : v.saturation_ratio * 100, 1, '%')],
          ['最大新触地采样力', v.max_touchdown_n == null ? '未测' : fmt(v.max_touchdown_n, 2, ' N')],
          ['末段稳定帧', v.stable_last_25 + ' / ' + Math.min(25, v.frames) + ' 帧'],
          ...(m.conditions.task === 'velocity'
            ? ([
                [
                  '速度 / 转向误差',
                  fmt(v.velocity_mae_m_s, 3, ' m/s') + ' / ' + fmt(v.yaw_mae_rad_s, 3, ' rad/s'),
                ],
              ] as [string, string][])
            : []),
        ]}
      />
      {!!v.key_poses?.length && (
        <details>
          <summary>关键姿态 · 活动轴平均绝对误差</summary>
          <Facts
            rows={v.key_poses.map((p) => [
              '#' + p.frame + ' · ' + atTime(p.frame),
              p.mae_rad == null ? '未到达' : fmt(p.mae_rad, 6, ' rad'),
            ])}
          />
        </details>
      )}
    </div>
  )
}

function Screen({
  a,
  b,
  compatibleA,
  compatibleB,
  cursor,
  focus,
}: {
  a: Episode
  b?: Episode
  compatibleA: boolean
  compatibleB: boolean
  cursor: React.MutableRefObject<number | undefined>
  focus: boolean
}) {
  const end = Math.max(a.frames.length, b?.frames.length ?? 0) - 1
  const initial = a.meta.conditions.task === 'trial' ? Math.floor(a.meta.metrics.planned_frames / 2) : 0
  const c = useClock(end, cursor.current ?? initial)
  const [follow, track] = useState(false)
  const [side, sideTo] = useState(0)
  const [tools, expand] = useState(false)
  const [metric, switchMetric] = useState('joint')
  const {
    index,
    select,
    config: { joints },
  } = useStation()
  useEffect(() => {
    // A fault in a previous run can leave a stationary joint selected. On the
    // first visit only, prefer the largest reference excursion in this clip.
    // Explicit event jumps, manual selection and subsequent A/B changes win.
    if (cursor.current == null && compatibleA && a.frames[0].ref_rad) {
      const ranges = joints.map((_, i) => {
        const angles = a.frames.flatMap((f) => (f.ref_rad ? [f.ref_rad[i]] : []))
        return Math.max(...angles) - Math.min(...angles)
      })
      const peak = Math.max(...ranges)
      if (!ranges[index] && peak > 0) select(ranges.indexOf(peak))
    }
    cursor.current = c.at
  }, [a.frames, compatibleA, cursor, c.at, index, joints, select])
  const [camera] = useState(pair)
  const episodes = b ? [a, b] : [a]
  const frames = episodes.map((e) => e.frames[Math.min(c.at, e.frames.length - 1)])
  const selected = Math.min(side, frames.length - 1)
  const paths = useMemo(
    () => [a, b].map((e) => e?.frames.flatMap((f) => (f.root_xyz_m ? [f.root_xyz_m] : [])) ?? []),
    [a, b],
  )
  const scale = useMemo(
    () => Math.min(1, 0.24 / Math.max(...paths.flat().map((p) => Math.hypot(p[0], p[1])), 0.001)),
    [paths],
  )
  const all = useMemo(
    () =>
      [a, b]
        .flatMap((ep, i) => ep?.frames.flatMap((f) => f.events.map((e) => ({ k: f.frame, e, i }))) ?? [])
        .sort((u, v) => u.k - v.k),
    [a, b],
  )
  const faults = all.filter((x) => fault(x.e.code))
  const first = faults.find((x) => x.k === faults[0].k && x.e.id != null) ?? faults[0]
  const [scope, limit] = useState('issues')
  const events = all.filter(
    ({ e }) => scope === 'all' || (scope === 'issues' ? fault(e.code) : scope === e.code),
  )
  const [offset, go] = useState(0)
  function locate({ i, k, e }: (typeof all)[number], before = 0) {
    c.seek(k - before)
    sideTo(i)
    const idx = joints.findIndex((j) => j.id === e.id)
    if (idx >= 0) select(idx)
  }
  useEffect(() => {
    if (!focus) return
    const event = faults.find((x) => x.k === c.at && x.e.id != null)
    if (event) locate(event)
  }, [focus])
  const lines = episodes.flatMap((ep, i) => {
    const name = i ? 'B ' : 'A ',
      color = i ? '#007b82' : '#b64a0a'
    if (metric !== 'joint')
      return [
        {
          label: name + (metric === 'height' ? '躯干高度' : '滑移'),
          color,
          values: ep.frames.map((f) => (metric === 'height' ? f.root_xyz_m?.[2] : f.slip_m)),
        },
      ]
    return [
      { label: name + '反馈', color, values: ep.frames.map((f) => f.q_rad[index]) },
      { label: name + '目标', color, dashed: true, values: ep.frames.map((f) => f.target_rad?.[index]) },
      ...(ep.frames[0].ref_rad &&
      (!i || ep.frames.some((f, k) => a.frames[k]?.ref_rad?.[index] !== f.ref_rad?.[index]))
        ? [
            {
              label: name + '参考',
              color: i ? '#4d7b42' : '#525477',
              dashed: true,
              values: ep.frames.map((f) => f.ref_rad?.[index]),
            },
          ]
        : []),
    ]
  })
  return (
    <>
      <div className="lab-layout lab-replay">
        <div className="panel viewer">
          <div className="stage-tabs lab-bar">
            {b && (
              <>
                {['A', 'B'].map((name, i) => (
                  <Button
                    key={i}
                    className={'small ' + (selected === i ? 'accent' : '')}
                    onClick={() => sideTo(i)}
                  >
                    {name} 组
                  </Button>
                ))}
              </>
            )}
            <span className="trace-key">黄线轨迹 · 青色朝向 · 橙色指令</span>
            <Button className="small push" aria-pressed={follow} onClick={() => track(!follow)}>
              {follow ? '跟随躯干' : '固定世界'}
            </Button>
            <Button className="lab-collapse small" onClick={() => expand(!tools)}>
              本帧数据
            </Button>
          </div>
          <div className={'lab-screens ' + (b ? 'dual' : '')}>
            {episodes.map((e, i) => {
              const m = e.meta,
                last = c.at > m.metrics.frames
              const text =
                (i ? 'B' : 'A') +
                ' · ' +
                sourceNames[m.source] +
                (m.iteration ? ' · ' + m.iteration + ' 轮' : '')
              return (
                <div className={i === selected ? 'front' : ''} key={e.meta.eval_id + i}>
                  {(i ? compatibleB : compatibleA) ? (
                    <Stage
                      label={text}
                      compact={!!b}
                      frame={frames[i]}
                      camera={camera}
                      path={paths[i].slice(0, c.at + 1)}
                      follow={follow}
                      scale={scale}
                      onKeyDown={c.keys}
                    >
                      <div className="stage-meta">
                        <b>#{frames[i].frame}</b>
                        {(last || frames[i].flags.some(fault)) && (
                          <span className="fault-badge">
                            ⚠{' '}
                            {m.metrics.first_fault?.events
                              .filter((x) => fault(x.code))
                              .map((x) => eventNames[x.code])
                              .join(' · ') || '回合结束'}{' '}
                            · 停在末帧
                          </span>
                        )}
                      </div>
                    </Stage>
                  ) : (
                    <div className="stage-wait">{text} · 旧版模型，仅显示数值</div>
                  )}
                </div>
              )
            })}
          </div>
        </div>
        <Panel
          className={'lab-aside replay-tools' + (tools ? ' expanded-tools' : '')}
          title="本帧数据"
          icon={ClipboardList}
          extra={<JointSelect joints={joints} index={index} select={select} />}
        >
          <FrameFacts frame={frames[selected]} />
        </Panel>
      </div>
      <section className="panel replay-rail">
        <Timeline clock={c} marks={[...new Set(faults.map((x) => x.k))]}>
          {first ? (
            <>
              <Button className="small push" icon={TriangleAlert} onClick={() => locate(first)}>
                首个异常 #{first.k}
              </Button>
              <Button className="small" onClick={() => locate(first, 25)}>
                异常前 0.5 s
              </Button>
            </>
          ) : (
            <Tag>未见终止故障</Tag>
          )}
        </Timeline>
        <div className="plot-row">
          <select value={metric} aria-label="曲线指标" onChange={(e) => switchMetric(e.target.value)}>
            <option value="joint">{label(joints[index])}角度</option>
            <option value="height">躯干高度</option>
            <option value="slip">双足滑移</option>
          </select>
          <Plot lines={lines} at={c.at} seek={c.seek} unit={metric === 'joint' ? 'rad' : 'm'} />
        </div>
      </section>
      <div className="lab-layout">
        <Panel title="整段指标" icon={ChartNoAxesCombined} extra={<Tag>50 Hz · 含第 0 帧</Tag>}>
          <div className="summary-grid">
            {episodes.map((ep, i) => (
              <Summary key={i} m={ep.meta} />
            ))}
          </div>
        </Panel>
        <Panel
          title="事件定位"
          icon={TriangleAlert}
          extra={
            <select
              aria-label="事件类型"
              value={scope}
              onChange={(e) => {
                limit(e.target.value)
                go(0)
              }}
            >
              <option value="issues">终止故障</option>
              <option value="all">全部事件</option>
              {Object.entries(eventNames).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          }
        >
          <div className="pad events">
            {events.slice(offset, offset + 5).map((row, i) => (
              <Button className="quiet small" key={i} onClick={() => locate(row)}>
                {row.i ? 'B' : 'A'} #{row.k} · {atTime(row.k)}　{describeEvent(row.e, joints)}
              </Button>
            ))}
            {!events.length && <p>无此类事件</p>}
            <Pager total={events.length} size={5} offset={offset} go={go} />
          </div>
        </Panel>
      </div>
      <div className="lab-bar">
        {episodes.map((ep, i) => (
          <Button className="small" icon={Download} key={i} onClick={() => download(ep, ep.meta.eval_id)}>
            下载 {i ? 'B' : 'A'} 组轨迹 JSON
          </Button>
        ))}
      </div>
    </>
  )
}
function useReport(run_id: string) {
  const [data, set] = useState<{ id: string; report?: Report; error?: string }>()
  usePoll(
    run_id,
    0,
    async (signal) => {
      const load = (offset: number) => api<Report>('labreport', { run_id, offset }, { signal })
      const report = await load(0)
      while (report.episodes.length < report.total) {
        const page = await load(report.episodes.length)
        if (!page.episodes.length) throw Error('评估索引不完整')
        report.episodes.push(...page.episodes)
      }
      if (!signal.aborted) set({ id: run_id, report })
    },
    (error) => set({ id: run_id, error }),
  )
  return data?.id === run_id ? data : { id: run_id }
}
function Comparison({ report: r }: { report: Report }) {
  const { pick, focusFrame } = useLab()
  const cursor = useRef(focusFrame)
  const list = r.episodes
  const latest = r.evaluation?.iteration ?? r.checkpoint
  const [aId, setA] = useState(pick || list.find((m) => m.iteration === latest)?.eval_id || list[0]?.eval_id)
  const [bId, setB] = useState('')
  const [browse, choose] = useState(false)
  const [other, load] = useState('')
  const extra = useReport(other)
  const second = other ? extra.report : r
  const m = list.find((e) => e.eval_id === aId) ?? list[0]
  const n = second?.episodes.find((e) => e.eval_id === bId)
  const a = useEpisode(r.run_id, m.eval_id)
  const b = useEpisode(second?.run_id ?? '', n?.eval_id ?? '')
  const same = (e: Meta) => JSON.stringify(e.conditions) === JSON.stringify(m.conditions)
  const matched = list.filter(same)
  const baseline =
    matched.find((e) => e.source === 'reference') ?? matched.find((e) => e.source === 'neutral')
  const policy = matched.filter((e) => e.source === 'policy')
  function compare(ref: Meta, current: Meta) {
    load('')
    setA(ref.eval_id)
    setB(current.eval_id)
  }
  const differs =
    second &&
    n &&
    [
      JSON.stringify(second.manifest.physics) !== JSON.stringify(r.manifest.physics) && '物理模型',
      r.manifest.actuator_sha256 !== second.manifest.actuator_sha256 && '执行器',
      JSON.stringify(second.manifest.clip) !== JSON.stringify(r.manifest.clip) && '动作版本',
      !same(n) && '种子、模拟条件或评估计划',
    ]
      .filter(Boolean)
      .join('、')
  const best = policy.find((e) => e.iteration === r.best)
  const error = a.error || b.error || extra.error
  return (
    <>
      <div className="lab-bar lab-compare">
        <Dropdown
          label="A 组评估"
          id="eval-a"
          value={m.eval_id}
          onChange={setA}
          options={list.map((e) => ({ value: e.eval_id, label: 'A · ' + episodeTitle(e) }))}
        />
        {second && (
          <Dropdown
            label="B 组评估"
            id="eval-b"
            value={bId}
            onChange={setB}
            options={[
              { value: '', label: '单画面 · 选择 B 组' },
              ...second.episodes.map((e) => ({ value: e.eval_id, label: 'B · ' + episodeTitle(e) })),
            ]}
          />
        )}
        <Button className="small quiet" icon={History} onClick={() => choose(!browse)}>
          {browse ? '关闭选择' : other ? 'B #' + other.slice(0, 8) : '跨记录对比'}
        </Button>
        {other && (
          <Button
            className="small quiet"
            onClick={() => {
              load('')
              setB('')
            }}
          >
            同一记录
          </Button>
        )}
        {baseline && policy.length > 0 && (
          <Button
            className="small"
            icon={SplitSquareHorizontal}
            onClick={() => compare(baseline, m.source === 'policy' ? m : policy.at(-1)!)}
          >
            {baseline.source === 'reference' ? '对比无修正版本' : '对比中立姿势'}
          </Button>
        )}
        {policy.length > 1 && (
          <Button
            className="small"
            onClick={() => compare(policy[0], best && best !== policy[0] ? best : policy.at(-1)!)}
          >
            {best && best !== policy[0] ? '早期与最佳' : '早期与最新'}
          </Button>
        )}
        {best && best !== policy[0] && best !== policy.at(-1) && (
          <Button className="small" onClick={() => compare(best, policy.at(-1)!)}>
            最佳与最新
          </Button>
        )}
      </div>
      {browse && (
        <HistoryList
          other
          select={(id) => {
            load(id)
            setB('')
            choose(false)
          }}
        />
      )}
      {differs ? (
        <p className="notice">仅供查看 · {differs}不一致，不判定优劣。</p>
      ) : (
        n && (
          <div className="lab-note lab-bar paired">
            <b>相同条件 · 共用相机与时间轴</b>
            {m.metrics.complete && n.metrics.complete ? (
              <span>
                B 减 A
                {m.metrics.active_mae_rad != null &&
                  n.metrics.active_mae_rad != null &&
                  ' · 误差 ' + fmt(n.metrics.active_mae_rad - m.metrics.active_mae_rad, 6, ' rad')}
                {' · 漂移 ' +
                  fmt(n.metrics.peak_drift_mm - m.metrics.peak_drift_mm, 3, ' mm') +
                  ' · 足滑 ' +
                  fmt(n.metrics.slip_mm - m.metrics.slip_mm, 3, ' mm')}
              </span>
            ) : (
              <span>有回合提前终止，不比较全程误差。</span>
            )}
          </div>
        )
      )}
      {error ? (
        <div className="notice bad">证据不完整 · {error}</div>
      ) : a.value && (!n || b.value) ? (
        <Screen
          key={m.eval_id + (n?.eval_id ?? '') + (second?.run_id ?? '')}
          a={a.value}
          b={b.value}
          cursor={cursor}
          focus={m.eval_id === pick && focusFrame != null}
          compatibleA={r.compatible}
          compatibleB={!!second?.compatible}
        />
      ) : (
        <p>正在读取保存的完整轨迹…</p>
      )}
    </>
  )
}
function Evaluations({ report: r, latest }: { report: Report; latest: Score }) {
  const { pick, record } = useLab()
  const scores = (r.result?.scores as Score[] | undefined) ?? [latest]
  const [iteration, select] = useState(
    (record === r.run_id && scores.find((s) => s.episodes?.policy?.includes(pick))?.iteration) ||
      latest.iteration,
  )
  const score = scores.find((s) => s.iteration === iteration) ?? latest
  return (
    <>
      {scores.length > 1 && (
        <div className="lab-bar">
          <label>
            查看各轮评估{' '}
            <select aria-label="查看各轮评估" value={iteration} onChange={(e) => select(+e.target.value)}>
              {scores.map((s) => (
                <option value={s.iteration} key={s.iteration}>
                  第 {s.iteration} 轮 · {s.groups.policy.complete}/{s.groups.policy.count} 例
                  {s.iteration === r.best ? ' · 最佳' : ''}
                  {s.iteration === latest.iteration ? ' · 最新' : ''}
                </option>
              ))}
            </select>
          </label>
          {r.best && (
            <Button className="small" onClick={() => select(r.best!)}>
              查看最佳轮
            </Button>
          )}
          <Button className="small" onClick={() => select(latest.iteration)}>
            查看最新轮
          </Button>
          <span className="lab-note">按本次运行的全部固定用例与基准比较</span>
        </div>
      )}
      <ScoreTable score={score} run={r.run_id} track={r.manifest.recipe === 'track'} />
    </>
  )
}
export function Results({ report: r }: { report: Report }) {
  const original = isOriginal(r.manifest.task)
  const cases = r.result?.cases as
    | {
        seed: number
        command: number[]
        dx_m: number
        dy_m: number
        yaw_deg: number
        frames: number
        fall: boolean
      }[]
    | undefined
  return (
    <div className="lab-stack">
      {r.manifest.task === 'bench' && <BenchTable report={r} />}
      {['export', 'zero', 'short', 'full'].includes(r.manifest.task) && <Verification report={r} />}
      {r.evaluation && r.compatible && r.complete_evidence && (
        <Evaluations report={r} latest={r.evaluation} />
      )}
      <Related report={r} />
      <Panel
        title={original ? '原机对照 · XL330' : '运行详情'}
        icon={Layers}
        extra={<Tag>实验记录 · 未放行</Tag>}
      >
        <div className="pad lab-stack">
          <p>
            运行目录 <code>runs/lab/{r.run_id}/</code>
          </p>
          <p>
            {r.phase} · {r.reason} · {r.complete_evidence ? '计划计算完成' : '证据不完整'} ·{' '}
            {r.manifest.backend}
          </p>
          {original && cases && (
            <>
              <p>原机独立策略 · 近似 XL330 M6 · 5 ms × 4 · 增益 125 · 1.75 A · 7–8 V · 延迟 3–6 步</p>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      {['种子', '指令 m/s · rad/s', 'ΔX m', 'ΔY m', '偏航 °', '有效帧', '跌倒'].map((t) => (
                        <th key={t}>{t}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {cases.map((c, i) => (
                      <tr key={i}>
                        <td>{c.seed}</td>
                        <td>{c.command.join(' / ')}</td>
                        <td>{fmt(c.dx_m, 4)}</td>
                        <td>{fmt(c.dy_m, 4)}</td>
                        <td>{fmt(c.yaw_deg, 2)}</td>
                        <td>{c.frames}</td>
                        <td>{c.fall ? '是' : '否'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
          {r.result && <Raw value={r.result} title="计算结果与指标" />}
          {r.clip && <Raw value={r.clip} title="已冻结的动作副本" />}
          <Raw value={r.manifest} title="运行清单与模型身份" />
          <Raw value={r.environment} title="环境、版本与工作区" />
        </div>
      </Panel>
    </div>
  )
}
function exportSummary(r: Report) {
  // Keep the experiment identity and measurements, with no worker details,
  // filesystem locations, optimizer state or model binaries.
  const result = { ...r.result }
  delete result.policy
  delete result.report
  download(
    {
      schema: 'mb.lab.summary.v1',
      run_id: r.run_id,
      manifest: r.manifest,
      environment: r.environment,
      state: r.state,
      reason: r.reason,
      elapsed_s: r.elapsed_s,
      complete_evidence: r.complete_evidence,
      release_eligible: false,
      total_samples: r.total_samples,
      checkpoints: r.checkpoints,
      evaluation: r.evaluation,
      episodes: r.episodes,
      result,
    },
    'lab-' + r.run_id,
  )
}
function RecordView({ report: r }: { report: Report }) {
  const { edit, replay, prepare, info, start, active } = useLab()
  const {
    config: { joints },
  } = useStation()
  const spec = r.manifest
  const [checkpoint, choose] = useState(r.checkpoint ?? 0)
  const parent = { run_id: r.run_id, checkpoint }
  const c = spec.clip
  const canUse = info?.enabled && r.compatible && !active
  return (
    <>
      <div className="lab-bar">
        <Button className="small" icon={ArrowLeft} onClick={() => replay()}>
          实验记录
        </Button>
        <h2>
          {taskNames[spec.task]} {c && ' · ' + c.name + ' v' + c.version}
        </h2>
        <code>#{r.run_id.slice(0, 8)}</code>
        <Tag tone={r.complete_evidence ? '' : 'bad'}>{states[r.state]}</Tag>
        {c && info?.enabled && (
          <Button className="small quiet" onClick={async () => edit(await api<Stored>('labclip', clipId(c)))}>
            回到编辑器
          </Button>
        )}
        {c && spec.task === 'trial' && canUse && info?.training && r.clip && trainable(r.clip, joints) && (
          <Button
            className="primary small"
            icon={Dumbbell}
            onClick={() => prepare({ task: 'track', clip: c })}
          >
            训练此动作
          </Button>
        )}
        <Button className="small quiet push" icon={Download} onClick={() => exportSummary(r)}>
          导出摘要
        </Button>
      </div>
      {!r.compatible && !isOriginal(spec.task) && (
        <div className="notice bad">
          这次记录使用了旧版模型，禁用 CAD 和权重复用。
          <Raw value={{ saved: spec.physics, current: info?.physics }} title="核对身份" />
        </div>
      )}
      {r.episodes.length > 0 && <Comparison report={r} />}
      {isTraining(spec.task) && r.checkpoints.length > 0 && canUse && (
        <Panel title="使用本次检查点" icon={RotateCcw}>
          <div className="pad lab-bar">
            <select aria-label="选择检查点" value={checkpoint} onChange={(e) => choose(+e.target.value)}>
              {r.checkpoints.map((i) => (
                <option key={i} value={i}>
                  第 {i} 轮{i === r.best ? ' · 最佳' : ''}
                </option>
              ))}
            </select>
            <Button onClick={() => start({ task: 'retest', parent })}>按相同条件复测</Button>
            <Button onClick={() => prepare({ task: spec.task, parent, clip: c ?? undefined })}>
              从权重新建
            </Button>
            {spec.task === 'track' ? (
              <Tag>跟踪包仅限本机仿真</Tag>
            ) : (
              (['export', 'zero', 'short', 'full'] as const).map((task) => (
                <Button key={task} onClick={() => start({ task, parent })}>
                  {taskNames[task]}
                </Button>
              ))
            )}
          </div>
        </Panel>
      )}
      <Results report={r} />
    </>
  )
}
export function Replay() {
  const { record, replay, selection } = useLab()
  const { report, error } = useReport(record)
  if (!record) return <HistoryList select={(id) => replay(id)} />
  return (
    <div className="lab-stack replay-stack">
      {report ? (
        <RecordView key={record + selection} report={report} />
      ) : error ? (
        <div className="notice bad">
          证据不完整 · {error}
          <Button onClick={() => replay()}>返回记录</Button>
        </div>
      ) : (
        <p>读取记录…</p>
      )}
    </div>
  )
}

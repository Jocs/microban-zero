import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Activity, ChartLine, Flag, Layers, Pause, Play, Radio, TriangleAlert } from 'lucide-react'
import { api, deg, fmt, label } from '../core'
import { useStation } from '../station'
import { Button, Facts, JointSelect, Panel, Raw, Tag, useFeedback } from '../ui'
import { useLab, usePoll } from './context'
import { ScoreTable } from './Results'
import { Stage } from './Stage'
import { Plot, Timeline, useClock } from './Timeline'
import { command, describeEvent, feet, useEpisode } from './Replay'
import {
  fault,
  finished,
  number,
  states,
  taskNames,
  type Episode,
  type Frame,
  type Row,
  type Status,
} from './types'

function Readout({ f }: { f: Frame }) {
  const { config, index } = useStation()
  return (
    <div className="stage-meta">
      <b>
        #{f.frame} · {fmt(f.sim_ms / 1000, 2, ' s')}
      </b>
      <span>
        第 {f.iteration} 轮 · {number(f.total_samples)} 样本
      </span>
      <span>指令 {command(f.command)}</span>
      <span>
        {feet(f.feet)} · 高度 {f.root_xyz_m ? fmt(f.root_xyz_m[2] * 1000, 1, ' mm') : '未知'}
      </span>
      <span>
        {label(config.joints[index])}目标 {deg(f.target_rad?.[index])}
      </span>
      {f.events
        .filter((e) => fault(e.code))
        .map((e, i) => (
          <span className="fault-badge" key={i}>
            {describeEvent(e, config.joints)}
          </span>
        ))}
    </div>
  )
}

type LiveData = { frame: Frame | null; buffer?: Frame[]; gap: boolean }
function Live({ s, id }: { s: Status; id: number }) {
  const { show } = useFeedback()
  const {
    config: { joints },
  } = useStation()
  const seq = useRef(-1)
  const [received, update] = useState<{ f: Frame; time: number; gap: boolean; path: number[][] }>()
  const [error, failure] = useState('')
  const [now, tick] = useState(performance.now())
  const [paused, pause] = useState(false)
  const done = finished(s.state)
  const stopped = s.state === 'paused'
  const evaluating = s.phase.includes('完成独立评估')
  usePoll(
    !paused ? s.run_id + '/' + id : '',
    done || stopped ? 0 : 75,
    async (signal) => {
      const start = performance.now()
      const { frame: f, gap } = await api<LiveData>(
        'lablive',
        { run_id: s.run_id, env_id: id, after: seq.current },
        { signal },
      )
      if (signal.aborted) return
      failure('')
      if (!f || f.run_id !== s.run_id || f.env_id !== id || f.seq <= seq.current) return
      const time = performance.now()
      seq.current = f.seq
      const age = (f.age_ms ?? 0) + (time - start)
      update((prev) => {
        const same = prev && prev.f.episode_id === f.episode_id && !gap && !f.flags.some(fault)
        const path = same ? prev.path.slice(-100) : []
        if (f.root_xyz_m) path.push(f.root_xyz_m)
        return { f, time: time - age, gap, path }
      })
      tick(time)
    },
    failure,
  )
  useEffect(() => {
    const timer = setInterval(() => {
      if (!document.hidden) tick(performance.now())
    }, 250)
    return () => clearInterval(timer)
  }, [])
  async function recent() {
    const data = await api<LiveData>('lablive', { run_id: s.run_id, env_id: id, buffer: true })
    const rows = data.buffer ?? []
    await show(
      '最近采样 · 环境 ' + id,
      <>
        <p>约 2 秒的显示快照，只反映本窗口观察到的片段。未保存完整 50 Hz 轨迹。</p>
        {rows.map((f, i) => (
          <article key={f.seq}>
            {i > 0 && f.seq !== rows[i - 1].seq + 1 && <Tag tone="bad">中间有丢帧</Tag>}
            <strong>
              序号 {f.seq} · 回合 {f.episode_id} · 帧 {f.frame}
            </strong>
            <p>
              {feet(f.feet)} · 指令 {command(f.command)}
            </p>
            {f.events.map((e, i) => (
              <p key={i}>{describeEvent(e, joints)}</p>
            ))}
            <Raw value={f} title="姿态、目标与反馈" />
          </article>
        ))}
      </>,
    )
  }
  const age = Math.max(0, Math.round(now - (received?.time ?? now)))
  const mode = paused
    ? '画面暂停'
    : done
      ? '最后采样'
      : stopped
        ? '训练已暂停'
        : evaluating
          ? '独立评估中'
          : age > 3000
            ? '重连中 · 最后可信帧'
            : age > 1000
              ? '画面滞后'
              : error
                ? '连接异常'
                : '实时采样'
  return (
    <>
      {received ? (
        <Stage
          frame={received.f}
          sampleTime={received.time}
          path={received.path}
          follow
          label={mode + ' · 环境 ' + id + ' · 回合 ' + received.f.episode_id}
        >
          <Readout f={received.f} />
          <div
            className="live-stamp"
            data-seq={received.f.seq}
            data-age={age}
            data-env={id}
            data-episode={received.f.episode_id}
            data-state={mode}
          >
            {received.gap ? '跳帧 · 已重同步　' : ''}
            {age} ms 前
          </div>
        </Stage>
      ) : (
        <div className="lab-wait">
          {error
            ? '连接异常，正在重试'
            : done
              ? '未保存采样快照'
              : s.phase + ' · 等待环境 ' + id + ' 的首个快照'}
        </div>
      )}
      <div className="stage-tabs lab-bar">
        <Button className="small" icon={paused ? Play : Pause} onClick={() => pause(!paused)}>
          {paused ? '恢复画面' : '暂停画面'}
        </Button>
        <span>带探索噪声 · 非实时倍速</span>
        <Button className="small push" disabled={!received} onClick={recent}>
          最近 2 秒
        </Button>
      </div>
    </>
  )
}
function Loop({ ep, edge }: { ep: Episode; edge: () => void }) {
  const c = useClock(ep.frames.length - 1, 0, true, edge)
  const f = ep.frames[c.at]
  const recorded = ep.meta.recorded_at
    ? new Date(ep.meta.recorded_at * 1000).toLocaleTimeString('zh-CN', { hour12: false }) + ' 保存'
    : '已保存'
  useEffect(() => c.play(true), [])
  return (
    <>
      <Stage
        label={'第 ' + ep.meta.iteration + ' 轮评估 · 关闭探索 · ' + recorded}
        frame={f}
        path={ep.frames.slice(0, c.at + 1).flatMap((x) => (x.root_xyz_m ? [x.root_xyz_m] : []))}
        follow
        onKeyDown={c.keys}
      >
        <Readout f={f} />
      </Stage>
      <Timeline clock={c} marks={ep.meta.metrics.first_fault ? [ep.meta.metrics.first_fault.frame] : []} />
    </>
  )
}

function Policy({ s }: { s: Status }) {
  const candidates = s.evaluations.filter((id) => id.startsWith('policy-'))
  const latest = candidates.find((id) => id.startsWith('policy-' + s.evaluation?.iteration + '-')) ?? ''
  const [selected, pick] = useState('')
  const [locked, lock] = useState(false)
  const current = selected || latest
  const { value, error } = useEpisode(s.run_id, current)
  const { replay } = useLab()
  useEffect(() => {
    if (latest && !selected) pick(latest)
  }, [latest, selected])
  if (!current) return <div className="lab-wait">等待第一个完整的检查点评估</div>
  const m = value?.meta
  return (
    <>
      {value ? (
        <Loop
          key={current}
          ep={value}
          edge={() => {
            if (!locked) pick(latest)
          }}
        />
      ) : (
        <div className="lab-wait">{error || '载入独立评估…'}</div>
      )}
      <div className="stage-tabs lab-bar">
        <select
          aria-label="监看检查点"
          value={current}
          onChange={(e) => {
            pick(e.target.value)
            lock(true)
          }}
        >
          {candidates.map((id, i) => (
            <option key={id} value={id}>
              第 {id.split('-')[1]} 轮 · 用例 {(i % 6) + 1}
            </option>
          ))}
        </select>
        <label>
          <input type="checkbox" checked={locked} onChange={(e) => lock(e.target.checked)} /> 锁定本轮
        </label>
        {m && (
          <span>
            种子 {m.conditions.seed} · 延迟 {m.conditions.domain.delay * 20} ms · 回差{' '}
            {m.conditions.domain.backlash} rad
          </span>
        )}
        <Button className="small push" onClick={() => replay(s.run_id, current)}>
          逐帧检查
        </Button>
      </div>
    </>
  )
}

const terms: Record<string, string> = {
  linear: '速度跟踪',
  angular: '偏航跟踪',
  upright: '直立',
  action_change: '动作变化',
  slip: '滑移惩罚',
  collision: '碰撞惩罚',
  limit: '越限惩罚',
  saturation: '饱和惩罚',
  fall: '跌倒惩罚',
  stand: '站立',
  hold: '保持',
  residual: '修正幅度',
  track: '关节跟踪',
  finish: '稳定结束',
}
function Trends({ s }: { s: Status }) {
  const cursor = useRef(0)
  const [rows, append] = useState<Row[]>([])
  const [error, fail] = useState('')
  const [name, select] = useState('reward')
  const [smooth, setSmooth] = useState(false)
  const [at, seek] = useState<number>()
  const done = finished(s.state)
  usePoll(
    s.run_id,
    done ? 0 : 850,
    async (signal) => {
      do {
        const r = await api<{ offset: number; rows: Row[] }>(
          'labmetrics',
          { run_id: s.run_id, offset: cursor.current },
          { signal },
        )
        if (signal.aborted) return
        fail('')
        if (!r.rows.length) return
        cursor.current = r.offset
        // Bound the growing client history. Keep checkpoints and the last actual
        // sample in addition to an even grid. The on-disk log retains every update.
        const stride = Math.max(1, Math.ceil(s.manifest.options.iterations / 1400))
        append((old) =>
          old
            .concat(r.rows)
            .filter(
              (row, i, rows) => !i || i === rows.length - 1 || row.iteration % stride === 0 || row.checkpoint,
            ),
        )
        if (r.rows.length < 500) return
      } while (!signal.aborted)
    },
    fail,
  )
  const options = [
    ['reward', '平均奖励'],
    ['loss', 'PPO 损失'],
    ['weight_delta', '策略参数变化'],
    ['max_touchdown_n', '新触地最大采样力 N'],
    ...Object.keys(s.latest?.terms ?? {}).map((t) => [t, terms[t] ?? t]),
  ]
  const values = useMemo(() => {
    const raw = rows.map((r) =>
      name in r.terms ? r.terms[name] : r[name as 'reward' | 'weight_delta' | 'loss' | 'max_touchdown_n'],
    )
    return smooth
      ? raw.map((_, i) => {
          const a = raw.slice(Math.max(0, i - 9), i + 1)
          const valid = a.filter((v): v is number => v != null)
          return valid.length ? valid.reduce((x, y) => x + y, 0) / valid.length : null
        })
      : raw
  }, [rows, smooth, name])
  const k = Math.min(rows.length - 1, at ?? rows.length - 1)
  return (
    <Panel
      icon={ChartLine}
      title="训练曲线"
      extra={
        <label className="lab-check">
          <input type="checkbox" checked={smooth} onChange={(e) => setSmooth(e.target.checked)} />
          10 点均值
        </label>
      }
    >
      <div className="pad lab-stack">
        <div className="lab-bar">
          <select aria-label="查看分项曲线" value={name} onChange={(e) => select(e.target.value)}>
            {options.map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
          {rows.length > 0 && (
            <span>
              第 {rows[k].iteration} 轮 · {number(rows[k].total_samples)} 样本
            </span>
          )}
          <Button className="small quiet push" onClick={() => seek(undefined)}>
            最新
          </Button>
        </div>
        {error && <p className="lab-error">{error}</p>}
        {rows.length > 0 ? (
          <Plot
            at={k}
            seek={(i) => seek(Math.max(0, Math.min(rows.length - 1, i)))}
            lines={[{ label: options.find(([v]) => name === v)![1], color: '#047971', values }]}
            axis={rows.map((r) => r.total_samples)}
            marks={rows.flatMap((row, i) => (row.checkpoint ? [i] : []))}
            unit={name === 'max_touchdown_n' ? 'N' : ''}
          />
        ) : (
          <p>等待第一轮更新</p>
        )}
        {name === 'max_touchdown_n' && (
          <p className="lab-note">
            只统计 50 Hz 控制帧中刚触地的脚所受法向力之和，不参与奖励。帧间冲击峰值未知。
          </p>
        )}
        <p className="lab-note">
          横轴为已采集样本数，橙线为检查点。点击曲线查看该轮数值。
          {s.manifest.options.iterations > 1400 ? '长实验按间隔抽取显示，完整逐轮数据保存在本机。' : ''}
        </p>
      </div>
    </Panel>
  )
}
function duration(s?: number) {
  if (s == null) return '待估算'
  const n = Math.ceil(s)
  return (n >= 60 ? Math.floor(n / 60) + ' 分 ' : '') + (n % 60) + ' 秒'
}

function Metrics({ s, actions }: { s: Status; actions: ReactNode }) {
  const row = s.latest,
    o = s.manifest.options,
    t = s.manifest.task
  const {
    config: { joints },
  } = useStation()
  const percent = (s.total_samples / o.samples) * 100
  const bad = s.state === 'failed' || s.state === 'interrupted'
  const primary =
    row &&
    (t === 'track'
      ? fmt(row.mae_rad, 5, ' rad')
      : t === 'velocity'
        ? fmt(row.velocity_mae_m_s, 3, ' m/s') + ' · ' + fmt(row.yaw_mae_rad_s, 3, ' rad/s')
        : fmt(row.drift_mm, 2, ' mm'))
  const score = s.evaluation?.groups.policy
  const event =
    s.first_fault?.events.find((e) => e.code === 'feedback_limit') ??
    s.first_fault?.events.find((e) => fault(e.code))
  return (
    <Panel
      icon={Activity}
      title={taskNames[t]}
      extra={<Tag tone={bad ? 'bad' : ''}>{s.state === 'completed' ? '训练已完成' : states[s.state]}</Tag>}
    >
      <div className="pad job-metrics">
        <div className="lab-bar">
          <b>
            {number(s.total_samples)} / {number(o.samples)}
          </b>{' '}
          样本 <strong className="push">{fmt(percent, 1, '%')}</strong>
        </div>
        <progress value={s.total_samples} max={o.samples} />
        <p>
          {s.phase} {s.evaluating ? ' · 并行评估第 ' + s.evaluating + ' 轮' : ''}
        </p>
        <Facts
          rows={[
            ['迭代', number(s.iteration) + ' / ' + number(o.iterations)],
            ['采样与更新', row ? fmt(row.throughput, 0, ' 样本/秒') : '待估算'],
            [
              '用时 / 预计剩余',
              duration(s.elapsed_s) +
                ' / ' +
                (finished(s.state) ? '—' : s.state === 'paused' ? '已暂停' : duration(s.eta_s)),
            ],
            ['本轮平均奖励', fmt(row?.reward, 4)],
            [
              t === 'track' ? '活动轴平均误差' : t === 'velocity' ? '速度 / 转向误差' : '平均水平漂移',
              primary ?? '未测',
            ],
            ['最长存活', row ? row.longest + ' 帧 · ' + fmt(row.longest / 50, 2, ' s') : '未测'],
            [
              '训练跌倒率',
              row?.episodes
                ? fmt((100 * row.falls) / row.episodes, 1, '%') + ' · ' + row.falls + '/' + row.episodes
                : '未结束回合',
            ],
            ['最近独立评估', score ? '完整执行 ' + score.complete + ' / ' + score.count + ' 例' : '等待评估'],
          ]}
        />
        <div className="lab-bar">{actions}</div>
        {bad && <p className="lab-error">⚠ {s.reason}</p>}
        {event && (
          <details>
            <summary>
              ⚠ 首个异常 · 环境 {s.first_fault?.env_id} · 第 {s.first_fault?.frame} 帧
            </summary>
            <p>{describeEvent(event, joints)}</p>
          </details>
        )}
      </div>
    </Panel>
  )
}

export function Monitor({ status: s, actions }: { status: Status; actions: ReactNode }) {
  const { replay, info, editor } = useLab()
  const {
    config: { joints },
    index,
    select,
  } = useStation()
  const [id, setId] = useState(0)
  const [source, switchTo] = useState<'live' | 'policy'>('live')
  const done = finished(s.state)
  const { options: o, clip, task } = s.manifest
  const edited = editor.doc?.base
  const row = s.latest
  const [wasDone, remember] = useState(false)
  useEffect(() => {
    if (done && !wasDone) {
      remember(true)
      if (s.evaluation || !info?.enabled) switchTo('policy')
    }
  }, [done, wasDone, s.evaluation, info])
  const publicOnly = !info?.enabled
  const live = source === 'live' && !publicOnly
  const trained = s.evaluated ?? []
  return (
    <div className="lab-stack">
      <div className="lab-bar">
        <b>
          #{s.run_id.slice(0, 8)} · {s.manifest.interface}
        </b>
        {clip && (
          <Tag>
            {clip.name} · v{clip.version}
          </Tag>
        )}
        {clip && edited?.id === clip.id && edited.version > clip.version && (
          <span>
            运行固定 v{clip.version}，编辑器已保存 v{edited.version}
          </span>
        )}
        <span className="lab-note">
          种子 {o.seed} · {o.envs} 环境 · {o.workers ? o.workers + ' 进程' : '串行'} · CPU
        </span>
        {o.budget === 'quick' && <Tag>快速验证 · 仅检查流程</Tag>}
        <Button className="quiet small push" icon={Layers} onClick={() => replay(s.run_id)}>
          运行副本与记录
        </Button>
      </div>
      <div className="lab-layout monitor-grid">
        <section className="panel viewer">
          <div className="stage-tabs lab-bar">
            {!publicOnly && (
              <Button
                className={'small ' + (live ? 'accent' : '')}
                aria-pressed={live}
                icon={Radio}
                onClick={() => switchTo('live')}
              >
                实时采样
              </Button>
            )}
            <Button
              className={'small ' + (!live ? 'accent' : '')}
              aria-pressed={!live}
              icon={Flag}
              onClick={() => switchTo('policy')}
            >
              策略评估
            </Button>
            {live && (
              <select aria-label="采样环境" value={id} onChange={(e) => setId(+e.target.value)}>
                {Array.from({ length: o.envs }, (_, i) => (
                  <option key={i} value={i}>
                    环境 {i}
                  </option>
                ))}
              </select>
            )}
            <div className="push">
              <JointSelect joints={joints} index={index} select={select} />
            </div>
          </div>
          {!s.compatible ? (
            <div className="lab-wait">模型身份不一致，仅可查看数值</div>
          ) : live ? (
            <Live key={s.run_id + id} s={s} id={id} />
          ) : (
            <Policy s={s} />
          )}
        </section>
        <Metrics s={s} actions={actions} />
      </div>
      {s.evaluation && <ScoreTable score={s.evaluation} run={s.run_id} track={task === 'track'} />}
      <div className="lab-layout">
        <Trends s={s} />
        <Panel title="指令覆盖" icon={Flag}>
          <div className="pad">
            {row ? (
              <>
                <Facts
                  rows={[
                    ['站立', number(row.coverage.stand)],
                    ['前进', number(row.coverage.forward)],
                    ['左转 / 右转', number(row.coverage.left) + ' / ' + number(row.coverage.right)],
                    [
                      '越限 / 碰撞 / 饱和',
                      row.limits + ' / ' + row.collisions + ' / ' + row.saturation + ' 步',
                    ],
                    ['本轮平均滑移', fmt(row.slip_mm, 4, ' mm/步')],
                    [
                      '新触地最大采样力',
                      row.max_touchdown_n == null
                        ? '未测'
                        : fmt(row.max_touchdown_n, 2, ' N') + ' · ' + row.touchdowns + ' 帧',
                    ],
                    ['本轮策略参数变化', fmt(s.weight_delta, 6)],
                  ]}
                />
                {task === 'velocity' && !row.coverage.forward && (
                  <p className="lab-note">
                    还没有采到前进指令。前 20% 只站立，存活 75 帧后才重选指令，65% 后才可能转向。
                  </p>
                )}
              </>
            ) : (
              <p>等待采样</p>
            )}
          </div>
        </Panel>
      </div>
      <Panel
        icon={Layers}
        title="检查点"
        extra={<Tag>最佳 {s.best ? '第 ' + s.best + ' 轮' : '待评估'}</Tag>}
      >
        <div className="pad lab-stack">
          <div className="lab-bar">
            {s.checkpoints.map((k) => (
              <Button
                className="small"
                key={k}
                disabled={!trained.includes(k)}
                onClick={() =>
                  replay(
                    s.run_id,
                    s.evaluations.find((v) => v.startsWith('policy-' + k + '-')),
                  )
                }
              >
                第 {k} 轮 {k === s.best ? '· 最佳' : ''}
                {k === s.checkpoint ? '· 最新' : ''}
                {!trained.includes(k)
                  ? s.evaluating === k
                    ? ' · 评估中'
                    : s.pending === k
                      ? ' · 排队'
                      : ' · 未评估'
                  : ''}
              </Button>
            ))}
          </div>
          <p className="lab-note">
            独立评估仅保留一个等待项，新检查点替代积压的等待项。已评估 {trained.join('、') || '暂无'}。
          </p>
          <Raw value={s.manifest} title="参数、执行器和版本" />
        </div>
      </Panel>
      <Panel title="最近采样异常" icon={TriangleAlert}>
        <div className="pad">
          {s.recent?.length
            ? [...s.recent].reverse().map((r, i) => (
                <p key={i}>
                  第 {r.iteration} 轮 · 环境 {r.env_id} · 回合 {r.episode_id} · 帧 {r.frame}　
                  {r.events
                    .filter((e) => fault(e.code))
                    .map((e) => describeEvent(e, joints))
                    .join(' / ')}
                </p>
              ))
            : '尚无异常'}
        </div>
      </Panel>
    </div>
  )
}

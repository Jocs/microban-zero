import {
  Activity,
  ArrowRight,
  BookOpen,
  Boxes,
  ChartNoAxesCombined,
  ChevronLeft,
  Cpu,
  Dumbbell,
  History,
  Layers,
  Play,
  ScanLine,
  Settings2,
  ShieldCheck,
  Timer,
  Waypoints,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { api, fmt, message } from '../core'
import { useStation } from '../station'
import { Button, Facts, Panel, Raw, Tag, useFeedback } from '../ui'
import { Dropdown } from '../Dropdown'
import { useLab, useRead } from './context'
import { Stage } from './Stage'
import { Editor } from './Editor'
import { trainable } from './motion'
import { Library } from './Library'
import { Replay, Results } from './Replay'
import { Monitor } from './Monitor'
import {
  budgets,
  clipId,
  finished,
  frozen,
  isTraining,
  number,
  states,
  taskNames,
  uid,
  type ClipItem,
  type Frozen,
  type Info,
  type Item,
  type Options,
  type Page,
  type Report,
  type Start,
  type Status,
  type Stored,
  type Training,
} from './types'

function Sources({ info, canStart, run }: { info: Info; canStart: boolean; run: (s: Start) => void }) {
  const { motor, passive, voltage_v } = info.actuator
  const { close } = useFeedback()
  return (
    <>
      <h3>飞特 HD-1910-C001 · 估算</h3>
      <p>采用本仓库 CAD、质量、惯量、扫描限位和胸腔 C1。使用自由基座，2 ms × 10 子步，50 Hz 控制。</p>
      <Facts
        rows={[
          ['质量', fmt(info.mass_kg * 1000, 2, ' g')],
          ['C1 安装位置', info.imu_m.map((n) => fmt(n * 1000, 2)).join(' / ') + ' mm'],
          ['位置增益', motor.kp + ' N·m/rad'],
          ['速度增益', motor.kv + ' N·m·s/rad'],
          ['力矩范围', motor.forcerange + ' N·m'],
          ['摩擦损失', passive.frictionloss + ' N·m'],
          ['阻尼', passive.damping + ' N·m·s/rad'],
          ['转动惯量', passive.armature + ' kg·m²'],
          ['名义电压', voltage_v + ' V'],
        ]}
      />
      <p>
        参数来自 mb.assembly 的 MOTOR 和 PASSIVE。质量、增益、摩擦、负载与总线时序仍缺台架实测。Domain
        的电压只近似缩放力矩，无法预测电流、温升、负载或控制器保护。
      </p>
      <Raw value={info.physics} title="Zero 物理身份与四项摘要" />
      <p>
        辨识来源为 training/identify.py。合成数据会标为 SYNTHETIC，未核验的来源标为
        UNVERIFIED。候选参数不会自动替换当前模型。
      </p>
      {info.identification?.length ? (
        <Raw value={info.identification} title="辨识报告摘要与合成标记" />
      ) : (
        <Tag>尚无本机辨识报告</Tag>
      )}
      <h3>原机对照 · 单独运行</h3>
      <p>
        原版 XL330 仅供核对。自检只加载原版场景并步进 100 次。独立回放采用近似 M6 模型，5 ms × 4，非完整 MjLab
        复现。官方权重不会用于飞特策略。
      </p>
      {(['baseline', 'weights', 'original'] as const).map((task) => (
        <article key={task}>
          <strong>{taskNames[task]}</strong> <Tag>{info.original[task] ? '资源就绪' : '未准备'}</Tag>
          {canStart && (
            <Button
              className="small"
              disabled={!info.original[task]}
              onClick={() => {
                close()
                setTimeout(() => run({ task }), 100)
              }}
            >
              运行{taskNames[task]}
            </Button>
          )}
        </article>
      ))}
      <p>
        准备原机资源请在本机明确执行 <code>make lab-original</code>。完成后到回放对比查看各项记录。
      </p>
      <Raw value={info.original} title="锁定来源、提交与权重 SHA-256" />
      <p>
        训练沿用本仓库 PyTorch PPO。交互、分组并行取样参考 microduck-lab 的设计，保留 Zero 的 19
        轴定义和飞特估算参数。
      </p>
    </>
  )
}
export function LabTools() {
  const { info, tab, navigate, active, start } = useLab()
  const { show } = useFeedback()
  const tabs = [
    ['desk', '训练台', Dumbbell],
    ['edit', '动作编辑', Waypoints],
    ['replay', '回放对比', ChartNoAxesCombined],
  ] as const
  return (
    <>
      <div className="lab-tabs" role="group" aria-label="训练工作区">
        {tabs.map(([key, label, Icon]) => (
          <Button key={key} icon={Icon} aria-pressed={key === tab} onClick={() => navigate(key)}>
            {label}
          </Button>
        ))}
      </div>
      <Button
        className="quiet small"
        icon={Boxes}
        disabled={!info}
        onClick={() =>
          info && show('模型与来源', <Sources info={info} canStart={info.enabled && !active} run={start} />)
        }
      >
        模型与来源
      </Button>
    </>
  )
}

const defaults = (budget: Options['budget'] = 'first'): Options => ({
  budget,
  seed: 7,
  envs: budget === 'quick' ? 2 : 8,
  workers: budget === 'quick' ? 2 : 4,
  lr: 0.001,
  save_every: 50,
  domain: 'random',
})
const budgetNames = { quick: '快速验证', first: '第一次实验', long: '长实验' }
function Setup({ info }: { info: Info }) {
  const { start, preset, edit, busy, active, prepare } = useLab()
  const { config } = useStation()
  const [task, choose] = useState<Training>(preset && isTraining(preset.task) ? preset.task : 'stand')
  const [clip, setClip] = useState<Frozen>(preset?.clip ?? frozen(info.template))
  const [o, set] = useState(preset?.options ?? defaults())
  const { data: library } = useRead<Page<ClipItem>>(task === 'track' ? 'lablist' : '', {
    kind: 'published',
    limit: 100,
  })
  const saved = useRead<Stored>(task === 'track' && clip.id !== 'sample' ? 'labclip' : '', clipId(clip))
  const motion = clip.id === 'sample' ? info.template : saved.data
  const invalidClip =
    task !== 'track'
      ? ''
      : saved.error ||
        (!motion
          ? '正在核对已保存版本…'
          : !motion.compatible || motion.sha256 !== clip.sha256
            ? '动作内容或模型不匹配，请重新选择已保存版本。'
            : !trainable(motion.clip, config.joints)
              ? '仅可试跑，18 个策略轴均无有效变化。请另选动作。'
              : '')
  const total = Math.ceil(budgets[o.budget] / o.envs / 24) * o.envs * 24
  const [more, expand] = useState(false)
  const { show } = useFeedback()
  const clips = [
    clip,
    frozen(info.template),
    ...(library?.items.filter((x) => x.compatible && x.version) ?? []),
  ].filter(
    (a, i, l) =>
      (!preset?.parent || !preset.clip || a.sha256 === preset.clip.sha256) &&
      l.findIndex((b) => b.id === a.id && b.version === a.version) === i,
  )
  const explain = () =>
    show(
      '训练术语',
      <>
        <p>
          环境是一台独立仿真机器人。进程分组计算环境，0 表示串行。每轮先从每个环境采 24 步，再用 PPO
          更新策略。
        </p>
        <p>
          PPO 会给动作加入探索噪声，再根据奖励调整参数。检查点保存本轮的参数，独立评估在固定条件下关闭探索。
        </p>
        <p>
          速度课程前 20% 只站立，65% 后才可能转向。每个环境需先存活 75 帧才会重选指令。快速验证每环境只有 48
          帧，练不到前进。
        </p>
        <p>
          头部独立执行。动作跟踪在参考角上最多修正 ±0.08
          rad。动作完成率和误差要看相同条件下的评估，奖励升高本身不能证明学会。
        </p>
      </>,
    )
  return (
    <Panel
      icon={Settings2}
      title="新建实验"
      extra={
        <Button className="quiet small" onClick={explain}>
          术语说明
        </Button>
      }
    >
      <div className="lab-form pad lab-stack">
        {preset?.parent && (
          <p>
            仅载入策略 #{preset.parent.run_id.slice(0, 8)} · 第 {preset.parent.checkpoint} 轮。
            <Button className="quiet small" onClick={() => prepare()}>
              从零开始
            </Button>
          </p>
        )}
        <label>
          训练任务
          <Dropdown
            id="lab-task"
            label="训练任务"
            value={task}
            onChange={choose}
            options={(['stand', 'velocity', 'track'] as const)
              .filter((k) => !preset?.parent || (k === 'track') === (preset.task === 'track'))
              .map((k) => ({ value: k, label: taskNames[k] }))}
          />
        </label>
        {task === 'track' && (
          <label>
            动作版本
            <Dropdown
              id="lab-motion"
              label="动作版本"
              value={clip.id + clip.version}
              onChange={(s) => setClip(clips.find((x) => x.id + x.version === s)!)}
              options={clips.map((x) => ({ value: x.id + x.version, label: x.name + ' · v' + x.version }))}
            />
          </label>
        )}
        <label>
          训练预算
          <Dropdown
            id="lab-budget"
            label="训练预算"
            value={o.budget}
            onChange={(b) => set({ ...o, budget: b, envs: defaults(b).envs, workers: defaults(b).workers })}
            options={Object.entries(budgets).map(([name, n]) => ({
              value: name as Options['budget'],
              label: budgetNames[name as Options['budget']],
              hint: number(n) + ' 样本',
            }))}
          />
        </label>
        <label className="lab-bar">
          并行环境数 <span className="lab-note">1–16</span>
          <input
            aria-label="并行环境数"
            min="1"
            max="16"
            type="number"
            value={o.envs || ''}
            onChange={(e) =>
              set({ ...o, envs: +e.target.value, workers: Math.min(o.workers, +e.target.value) })
            }
          />
        </label>
        <details open={more} onToggle={(e) => expand(e.currentTarget.open)}>
          <summary>高级设置</summary>
          {(
            [
              ['seed', '随机种子', 0, 2147483647, 1],
              ['workers', '工作进程', 0, Math.min(8, o.envs), 1],
              ['lr', '学习率', 0.00001, 0.003, 0.00001],
              ['save_every', '保存间隔（轮）', 1, 1000, 1],
            ] as const
          ).map(([name, title, min, max, step]) => (
            <label key={name} className="lab-bar">
              {title}
              <small>
                {min}–{max}
              </small>
              <input
                aria-label={title}
                type="number"
                value={o[name]}
                min={min}
                max={max}
                step={step}
                onChange={(e) => set({ ...o, [name]: Number(e.target.value) })}
              />
            </label>
          ))}
          <label>
            模拟条件
            <Dropdown
              id="lab-domain"
              label="模拟条件"
              value={o.domain}
              onChange={(d) => set({ ...o, domain: d })}
              options={[
                { value: 'random', label: '随机扰动' },
                { value: 'nominal', label: '名义条件' },
                { value: 'delay', label: '延迟 40 ms · 回差 0.012 rad' },
              ]}
            />
          </label>
          <Button className="quiet small" onClick={() => set(defaults())}>
            恢复默认设置
          </Button>
        </details>
        <div className="lab-estimate">
          <b>{Number.isFinite(total) ? number(total) : '—'}</b> 个样本 ·{' '}
          {o.envs > 0 ? number(total / o.envs / 24) : '—'} 轮
          <p>首轮、每 {o.save_every} 轮和结束时保存并评估</p>
          <p>{o.workers ? o.workers + ' 个进程' : '串行'} · CPU · 预计时间待估算</p>
        </div>
        {o.budget === 'quick' && (
          <p className="lab-note">
            只验证训练流程，不评定动作。
            {task === 'velocity' && o.envs >= 2 ? '每环境不足 75 帧，不会采到前进指令。' : ''}
          </p>
        )}
        {task === 'track' && (
          <Button
            className="quiet small"
            onClick={async () => edit(await api('labclip', { id: clip.id, version: clip.version }))}
          >
            查看选中版本
          </Button>
        )}
        {invalidClip && (
          <p className="lab-note" role="status">
            {invalidClip}
          </p>
        )}
        <Button
          icon={Play}
          className="primary"
          disabled={!info.training || !!active || busy || !o.envs || !!invalidClip}
          onClick={() =>
            start({ task, options: o, clip: task === 'track' ? clip : undefined, parent: preset?.parent })
          }
        >
          开始训练
        </Button>
      </div>
    </Panel>
  )
}
function Home({ info }: { info: Info }) {
  const { edit, start, replay, preset, busy, active } = useLab()
  const { data } = useRead<Page<Item>>('lablist', { limit: 1 })
  const last = data?.items[0]
  const idle = new Array(info.template.clip.joint_order.length).fill(0)
  return (
    <div className="lab-stack">
      <div className="lab-layout">
        <section className="panel viewer idle-view">
          <Stage label="参考零位 · 未运行物理" reference={idle} plain>
            <div className="hero-legend">
              <strong>
                Microban <em>Zero</em>
              </strong>
              <span>19 轴　/　{fmt(info.mass_kg * 1000, 1, ' g')}</span>
              <span>自由基座　·　50 Hz</span>
            </div>
          </Stage>
          <div className="home-actions">
            {info.enabled && (
              <>
                <Button className="accent" icon={BookOpen} onClick={() => edit(info.template)}>
                  打开浅蹲示例
                </Button>
                <Button
                  icon={Activity}
                  disabled={!!active || !info.training || busy}
                  onClick={() => start({ task: 'stand', options: defaults('quick') })}
                >
                  快速验证训练
                </Button>
              </>
            )}
            <Button icon={History} onClick={() => replay()}>
              查看已有记录
            </Button>
          </div>
        </section>
        {info.enabled ? (
          <Setup key={JSON.stringify(preset)} info={info} />
        ) : (
          <Panel icon={ShieldCheck} title="公开记录与回放">
            <div className="pad lab-stack">
              <p>
                当前模式仅可查看已有实验与公开回放。要编辑动作或运行训练，请先结束当前服务，再在项目根目录启动训练台。
              </p>
              <pre>make lab-setup{String.fromCharCode(10)}make lab</pre>
              <Button icon={History} onClick={() => replay()}>
                打开实验记录
              </Button>
            </div>
          </Panel>
        )}
      </div>
      <div className="lab-layout">
        <Panel
          icon={History}
          title="上次实验"
          extra={
            last && (
              <Button className="small quiet reverse" icon={ArrowRight} onClick={() => replay(last.run_id)}>
                查看结果
              </Button>
            )
          }
        >
          <div className="pad lab-bar">
            {last ? (
              <>
                <b>{taskNames[last.task]}</b>
                <code>#{last.run_id.slice(0, 8)}</code>
                <Tag>{states[last.state]}</Tag>
                <span>
                  {last.clip?.name} {last.clip ? 'v' + last.clip.version : ''} {number(last.total_samples)}{' '}
                  样本 · {last.episodes} 条评估
                </span>
                <span>
                  {last.assessment
                    ? '最后一轮完成 ' +
                      last.assessment.complete +
                      '/' +
                      last.assessment.count +
                      ' 例 · ' +
                      last.assessment.conclusion
                    : last.reason}
                </span>
              </>
            ) : (
              <p>从浅蹲示例开始。先播放参考姿态，再用飞特模型试跑，最后训练策略修正误差。</p>
            )}
          </div>
        </Panel>
        <Panel
          icon={Cpu}
          title="本机性能"
          extra={
            info.enabled && (
              <Button
                className="small"
                icon={Timer}
                disabled={!info.training || busy || !!active}
                onClick={() => start({ task: 'bench' })}
              >
                测一下我的 Mac
              </Button>
            )
          }
        >
          <div className="pad">原生 MuJoCo · PyTorch CPU · 进程分组采样</div>
        </Panel>
      </div>
    </div>
  )
}

export function JobControls({ status: s }: { status: Status }) {
  const { show, notify } = useFeedback()
  const { config } = useStation()
  const [busy, set] = useState(false)
  async function command(op: string) {
    if (
      op === 'labstop' &&
      !(await show(
        '停止任务',
        isTraining(s.manifest.task)
          ? '等待本轮更新并保存最后一个有效检查点，保留此前的轨迹。'
          : '停止计算并保留已保存的文件。',
        '确认停止',
        true,
      ))
    )
      return
    set(true)
    try {
      await api(op, { run_id: s.run_id, revision: s.revision, request_id: uid() })
    } catch (e) {
      notify(message(e), true)
    } finally {
      set(false)
    }
  }
  if (!config.lab || finished(s.state)) return null
  return (
    <div className="lab-bar">
      {isTraining(s.manifest.task) && (
        <Button
          disabled={busy || !['running', 'paused'].includes(s.state)}
          onClick={() => command(s.state === 'paused' ? 'labresume' : 'labpause')}
        >
          {s.state === 'paused' ? '继续训练' : '暂停训练'}
        </Button>
      )}
      <Button className="danger" disabled={busy || s.state === 'stopping'} onClick={() => command('labstop')}>
        停止并保存
      </Button>
    </div>
  )
}
function JobView({ id }: { id: string }) {
  const { setLast, prepare, replay } = useLab()
  const [done, finish] = useState(false)
  const { data: s, error } = useRead<Status>('labstatus', { run_id: id }, '', done ? 0 : 350)
  useEffect(() => {
    if (!s) return
    setLast({ ...s, task: s.manifest.task })
    if (finished(s.state)) {
      finish(true)
      if (s.manifest.task === 'trial' && s.state === 'completed') replay(id)
    }
  }, [s])
  if (!s) return <div className="notice">{error || '正在恢复监看…'}</div>
  const task = s.manifest.task
  return (
    <>
      {error && <p className="notice bad">连接中断，正在重试 · {error}</p>}
      {done && (
        <div className="lab-bar lab-done">
          <Button icon={ChevronLeft} onClick={() => prepare()}>
            新建实验
          </Button>
          <Button className="primary" icon={ScanLine} onClick={() => replay(id)}>
            回放对比与结果
          </Button>
        </div>
      )}
      {isTraining(task) ? (
        <Monitor status={s} actions={<JobControls status={s} />} />
      ) : (
        <Panel icon={Layers} title={taskNames[task]} extra={<Tag>{states[s.state]}</Tag>}>
          <div className="pad lab-stack">
            <p>
              #{id.slice(0, 8)} · {s.phase} · {fmt(s.elapsed_s, 1, ' s')}
            </p>
            {s.reason && <p>{s.reason}</p>}
            {!done && <JobControls status={s} />}
          </div>
        </Panel>
      )}
      {done && !isTraining(task) && <Output id={id} />}
    </>
  )
}
function Output({ id }: { id: string }) {
  const { data, error } = useRead<Report>('labreport', { run_id: id })
  return data ? <Results report={data} /> : <p>{error}</p>
}
export function Lab() {
  const { info, run, tab, editor, error, recheck, active, navigate } = useLab()
  const { config } = useStation()
  if (!info)
    return (
      <div className="notice">
        {error ?? '正在检查本机环境…'}
        {error && <Button onClick={recheck}>重试</Button>}
      </div>
    )
  return (
    <div className="lab">
      {info.issue && <div className="notice bad">{info.issue}</div>}
      {!info.training && (
        <div className="notice">
          还没有训练环境，已有回放仍可查看。请执行 <code>make lab-setup</code>
          <Button className="small" onClick={() => navigator.clipboard.writeText('make lab-setup')}>
            复制安装命令
          </Button>
          <Button className="small" onClick={recheck}>
            重新检查
          </Button>
        </div>
      )}
      {config.running && <p className="notice">有实时仿真运行，请先在操控页结束仿真并释放控制权。</p>}
      {active && tab !== 'desk' && (
        <div className="lab-bar lab-reminder">
          正在监看 {taskNames[active.task]}{' '}
          {active.clip ? ' · ' + active.clip.name + ' v' + active.clip.version : ''}
          <Button className="quiet small" onClick={() => navigate('desk')}>
            返回任务
          </Button>
        </div>
      )}
      {tab === 'desk' ? (
        run ? (
          <JobView key={run} id={run} />
        ) : (
          <Home info={info} />
        )
      ) : tab === 'edit' ? (
        info.enabled ? (
          editor.doc ? (
            <Editor key={editor.doc.serial} />
          ) : (
            <Library />
          )
        ) : (
          <div className="notice">动作库仅限本地训练模式。请执行 make lab 启动。</div>
        )
      ) : (
        <Replay />
      )}
    </div>
  )
}

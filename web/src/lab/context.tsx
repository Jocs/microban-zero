import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { useDraft } from './draft'
import type { Clip } from './types'
import { Radio } from 'lucide-react'
import { api, fmt, message } from '../core'
import { useStation } from '../station'
import { Facts, useFeedback } from '../ui'
import {
  clipId,
  finished,
  isOriginal,
  isTraining,
  number,
  states,
  taskNames,
  uid,
  type Info,
  type Item,
  type Start,
  type Status,
  type Stored,
  type Options,
} from './types'

export function usePoll(
  key: string,
  delay: number,
  request: (signal: AbortSignal) => Promise<void>,
  onError: (text: string) => void,
) {
  const handler = useRef({ request, onError })
  handler.current = { request, onError }
  useEffect(() => {
    if (!key) return
    let disposed = false,
      timer = 0,
      running = false,
      resync = false
    let controller: AbortController
    async function refresh() {
      if (disposed || running || document.hidden) return
      resync = false
      running = true
      controller = new AbortController()
      const deadline = window.setTimeout(() => controller.abort('timeout'), 15000)
      try {
        await handler.current.request(controller.signal)
      } catch (e) {
        if (!disposed && !document.hidden && !resync)
          handler.current.onError(controller.signal.aborted ? '连接超时' : message(e))
      } finally {
        running = false
        clearTimeout(deadline)
        if (!disposed && !document.hidden && (resync || delay))
          timer = window.setTimeout(refresh, resync ? 0 : delay)
      }
    }
    function visible() {
      clearTimeout(timer)
      if (document.hidden) {
        resync = true
        controller?.abort()
      } else refresh()
    }
    document.addEventListener('visibilitychange', visible)
    refresh()
    return () => {
      disposed = true
      controller?.abort()
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', visible)
    }
  }, [key, delay])
}

export function useRead<T>(op: string, params: object = {}, refresh = '', delay = 0) {
  const key = op ? op + JSON.stringify(params) + refresh : ''
  const [data, setData] = useState<{ key: string; value?: T; error?: string }>()
  usePoll(
    key,
    delay,
    async (signal) => {
      const value = await api<T>(op, params, { signal })
      if (!signal.aborted) setData({ key, value })
    },
    (error) => setData((prev) => ({ key, error, value: prev?.key === key ? prev.value : undefined })),
  )
  return {
    data: data?.key === key ? data.value : undefined,
    error: data?.key === key ? data.error : undefined,
  }
}

export type Tab = 'desk' | 'edit' | 'replay'
function useLabState() {
  const { page, config, select } = useStation()
  const { show, notify } = useFeedback()
  const [tab, setTab] = useState<Tab>('desk')
  const [record, setRecord] = useState('')
  const [pick, setPick] = useState('')
  const [focusFrame, focus] = useState<number>()
  const [selection, changeSelection] = useState(0)
  const [run, setRun] = useState('')
  const editor = useDraft()
  const [preset, setPreset] = useState<Start>()
  const [refresh, reload] = useState(0)
  const [last, setLast] = useState<JobState>()
  const [busy, working] = useState(false)
  const request = useRef({ body: '', id: '' })
  const entering = page === 'lab'
  const { data: info, error } = useRead<Info>(entering ? 'labinfo' : '', {}, String(refresh))
  const { data: active, error: offline } = useRead<Item | null>('labactive', {}, '', entering ? 1000 : 3000)
  const running = active === undefined ? info?.active : active
  // A final status may beat an older, slower active-job response. A terminal
  // run can never become active again, even when another tab is monitoring it.
  const alive =
    running && !finished(running.state) && !(last?.run_id === running.run_id && finished(last.state))
  const submitted = useRef(false)
  const opened = useRef(false)
  const ended =
    last &&
    active === null &&
    !finished(last.state) &&
    last.run_id !== (entering && tab === 'desk' ? run : '')
      ? last.run_id
      : ''
  const { data: terminal } = useRead<Status>(ended ? 'labstatus' : '', { run_id: ended }, '', 1000)
  useEffect(() => {
    if (terminal && finished(terminal.state)) setLast({ ...terminal, task: terminal.manifest.task })
  }, [terminal])
  useEffect(() => {
    if (!entering) {
      opened.current = false
      return
    }
    if (running && alive) {
      if (!opened.current) setTab('desk')
      setRun(running.run_id)
      setLast(running)
    }
    if (active !== undefined || info) opened.current = true
  }, [entering, running, alive])
  function navigate(next: Tab) {
    setTab(next)
    window.scrollTo(0, 0)
  }
  async function edit(row?: Stored, clip?: Clip) {
    if (row && !row.compatible)
      return void show('旧模型 · 仅供查看', <pre>{JSON.stringify(row.clip, null, 2)}</pre>)
    if (!(await editor.open(row, clip))) return
    select(config.joints.findIndex((j) => j.name === 'right_knee'))
    navigate('edit')
  }
  function replay(id = '', evalId = '', frame?: number) {
    setRecord(id)
    setPick(evalId)
    focus(frame)
    changeSelection((v) => v + 1)
    navigate('replay')
  }
  function prepare(input?: Start) {
    setRun('')
    setPreset(input)
    navigate('desk')
  }
  async function start(input: Start) {
    if (submitted.current) return
    submitted.current = true
    working(true)
    try {
      const { task, clip, parent, options } = input
      const plan = await api<{
        options: Options & { samples: number; iterations: number }
        free_bytes: number
        estimated_bytes: number
      }>('labplan', { task, options: options || {}, end: clip?.end_frame })
      const spec = plan.options
      const room = plan.free_bytes - plan.estimated_bytes > 128000000
      const training = isTraining(task)
      const confirm = await show(
        '确认' + taskNames[task],
        <>
          <Facts
            rows={[
              ['机器人', isOriginal(task) ? 'Rhoban 原机 · XL330' : '飞特 HD-1910 · 估算'],
              ['运行方式', training || task === 'bench' ? 'MuJoCo + PyTorch CPU' : '本机离线 · CPU'],
              ...(clip ? [['动作', clip.name + ' · v' + clip.version] as [string, string]] : []),
              ...(parent
                ? [
                    ['来自', parent.run_id.slice(0, 8) + ' · 第 ' + parent.checkpoint + ' 轮'] as [
                      string,
                      string,
                    ],
                  ]
                : []),
              ...(training
                ? ([
                    ['预算', number(spec.samples) + ' 个样本 · ' + number(spec.iterations) + ' 轮'],
                    [
                      '配置',
                      spec.envs +
                        ' 环境 · ' +
                        (spec.workers ? spec.workers + ' 进程' : '串行') +
                        ' · 种子 ' +
                        spec.seed,
                    ],
                    [
                      '模拟条件',
                      { random: '随机扰动', delay: '40 ms 延迟 + 0.012 rad 回差', nominal: '名义条件' }[
                        spec.domain
                      ],
                    ],
                    ['检查点', '首轮、每 ' + spec.save_every + ' 轮、结束或停止'],
                  ] as [string, string][])
                : []),
              [
                '存储位置',
                'runs/lab/ ' +
                  (['export', 'zero', 'short', 'full'].includes(task) ? ' · runs/training/' : ''),
              ],
              [
                '预计占用 / 可用',
                fmt(plan.estimated_bytes / 2 ** 20, 0, ' MiB') +
                  ' / ' +
                  fmt(plan.free_bytes / 2 ** 30, 1, ' GiB'),
              ],
            ]}
          />
          {task === 'trial' && (
            <p>按动作版本运行名义条件和 40 ms 延迟、0.012 rad 回差两组自由基座试跑。种子 7，无学习修正。</p>
          )}
          {task === 'track' && <p>固定动作版本，用 18 个输出修正目标，头部沿独立轨道执行。仅供仿真。</p>}
          {task === 'full' && (
            <p className="notice bad">
              完整矩阵将运行 30 组，每组计划 2,435 帧，耗时较长。只验证选中的 PPO 策略。
            </p>
          )}
          {task === 'short' && <p>仅检查 30 组 × 96 帧仿真流程，不评定步态。</p>}
          {task === 'bench' && <p>8 环境对比串行与 2、4、8 个进程，含 PPO 更新。测速不改变训练默认值。</p>}
          {parent && training && <p>仅使用已保存的策略参数，优化器和环境重新初始化。</p>}
          {!room && <p className="notice bad">空间不足，请调大保存间隔或释放磁盘空间。</p>}
        </>,
        room ? (training ? '确认开始训练' : task === 'full' ? '运行完整 30 组' : '确认运行') : undefined,
      )
      if (!confirm || !room) return
      const payload = {
        task,
        options,
        clip: clip && clipId(clip),
        parent,
        confirm: true,
        confirm_full: task === 'full',
      }
      const body = JSON.stringify(payload)
      if (request.current.body !== body) request.current = { body, id: uid() }
      const status = await api<Status>('labstart', { ...payload, request_id: request.current.id })
      request.current.body = ''
      setRun(status.run_id)
      setLast({ ...status, task })
      navigate('desk')
      return status
    } catch (e) {
      notify(message(e), true)
    } finally {
      working(false)
      submitted.current = false
    }
  }
  return {
    tab,
    navigate,
    record,
    pick,
    focusFrame,
    selection,
    replay,
    run,
    setRun,
    editor,
    edit,
    preset,
    prepare,
    info,
    error,
    active: alive ? running : null,
    offline,
    last,
    setLast,
    recheck: () => reload((n) => n + 1),
    start,
    busy: busy || config.running,
  }
}
type JobState = Pick<Item, 'run_id' | 'state' | 'updated' | 'task'>
const Context = createContext<ReturnType<typeof useLabState> | null>(null)
export const useLab = () => useContext(Context)!
export function LabProvider({ children }: { children: ReactNode }) {
  return <Context.Provider value={useLabState()}>{children}</Context.Provider>
}
export function LabStrip() {
  const { last, active, offline } = useLab()
  const j = active ?? last
  return (
    <div className="wrap bar lab-strip" id="strip">
      <strong>
        <Radio size={16} />
        仅仿真
      </strong>
      <span>飞特 HD-1910 · 估算</span>
      <span>{j ? taskNames[j.task] + ' / ' + j.run_id.slice(0, 8) : '暂无任务'}</span>
      <b>{offline ? '连接中断' : j ? states[j.state] : '就绪'}</b>
      <span>
        最后更新 {j ? new Date(j.updated * 1000).toLocaleTimeString('zh-CN', { hour12: false }) : '—'}
      </span>
    </div>
  )
}
export function ActiveJob() {
  const { active, navigate, offline } = useLab()
  return active ? (
    <a href="#lab" className="lab-active" onClick={() => navigate('desk')}>
      仅仿真 · {taskNames[active.task]} #{active.run_id.slice(0, 8)} ·{' '}
      {offline ? '连接中断' : states[active.state]} · 返回监看
    </a>
  ) : null
}

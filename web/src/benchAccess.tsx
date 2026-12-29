import { useEffect, useRef } from 'react'
import { api, type Fields, type Profile } from './core'
import { Facts, useFeedback } from './ui'

// The same nodes gate the button, require a ticket and appear in the confirmation.
export const taskNodes = {
  template: [],
  doctor: [],
  board: [],
  verify: [],
  probe: ['bus'],
  identify: ['bus'],
  static: ['bus'],
  pose: ['bus'],
  inspect: ['port'],
  shadow: ['bus', 'port'],
} as const
export type BenchTask = keyof typeof taskNodes
export type BenchRequest = { unit: string; expected: string } & (
  | { task: 'inspect'; ids: number[]; unique: boolean }
  | { task: 'shadow'; policy: string; model_sha256: string; frames: number }
  | { task: 'pose'; pose: string }
  | { task: Exclude<BenchTask, 'inspect' | 'shadow' | 'pose'> }
)

export function useSingleAccess(
  op: 'benchprepare' | 'boardprepare',
  target: unknown,
  blocked: boolean,
  draft?: unknown,
) {
  const { close } = useFeedback()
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
  }, [target, blocked, draft])

  return async (request: object, confirm: (seconds: number) => Promise<boolean>) => {
    if (pending.current) return
    const controller = new AbortController()
    pending.current = controller
    const { signal } = controller
    try {
      const { ticket, expires_in } = await api<{ ticket: string; expires_in: number }>(op, request, {
        signal,
      })
      if (signal.aborted || document.hidden || document.querySelector('dialog[open]')) return
      signal.addEventListener('abort', close, { once: true })
      const confirmed = await confirm(expires_in)
      if (!confirmed || signal.aborted || document.hidden) return
      return { ticket, confirm: true }
    } catch (e) {
      if (!signal.aborted) throw e
    } finally {
      pending.current = null
    }
  }
}

export function useDeviceConfirmation(profile: Profile, blocked: boolean, identityDraft?: Fields) {
  const { show } = useFeedback()
  const access = useSingleAccess('benchprepare', profile, blocked, identityDraft)
  function confirm(request: BenchRequest, title: string, ids: string, seconds: number) {
    const { task } = request
    const init = task === 'static' || task === 'pose'
    const targets: [string, string | number | null][] = [['档案', profile.unit]]
    for (const node of taskNodes[task]) {
      targets.push([node === 'bus' ? 'I²C' : '串口', profile.record[node]])
    }
    if (task === 'inspect') targets.push(['只读 ID', ids])
    if (task === 'shadow') {
      targets.push(['策略摘要', String(request.model_sha256).slice(0, 12)], ['帧数', request.frames])
    }
    const detail = init
      ? '这会在验证证据后初始化 BMI088 易失寄存器。'
      : task === 'shadow'
        ? '仅零速影子推理。请确认整机已断扭矩、有支撑并已完成独立 IMU 初始化。'
        : '本次只读指定设备。'
    return show(
      title,
      <>
        <p>{detail}请核实逻辑供电、线路、夹具和独占访问，确认没有其他总线进程。</p>
        <Facts rows={targets} />
        <p>请在 {seconds} 秒内确认。授权仅限本次操作，实机运动保持禁用。</p>
      </>,
      init ? '确认初始化并采集' : '确认本次访问',
      true,
    )
  }

  return (request: BenchRequest, title: string, ids: string) =>
    access(request, (seconds) => confirm(request, title, ids, seconds))
}

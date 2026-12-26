import { useEffect, useSyncExternalStore } from 'react'
import { api, csrfToken, message, type Page, type Snapshot } from './core'

const keys: Record<string, string> = { KeyW: 'forward', KeyA: 'left', KeyS: 'squat', KeyD: 'right' }
export const requests: Record<string, string> = {
  arm: '使能',
  disarm: '卸力',
  center: '回中',
  stand: '站立',
  squat: '浅蹲',
  left: '左转',
  right: '右转',
  forward: '前进',
  stop: '停步',
  freeze: '冻结 IMU',
  reset: '复位',
  release: '放弃控制',
  claim: '接管',
  rejected: '拒绝请求',
  lease_expired: '控制权过期',
  command_expired: '指令过期',
}
const now = () => performance.now()
type View = {
  live?: Snapshot
  online: boolean
  owner: boolean
  held: string
  receipt: string
  failed: boolean
  seen: number
}
const blank: View = { online: false, owner: false, held: '', receipt: '', failed: false, seen: 0 }
type Key = { token: string; seq: number }

// Credentials stay in this tab's memory. React renders snapshots, never schedules command renewals.
class Simulator {
  private view = blank
  private listeners = new Set<() => void>()
  private key?: Key
  private origin = 0
  private input?: Worker
  private timer = 0
  private polling = 0
  private watchdog = 0
  private generation = 0
  private syncing = false
  private page: Page = 'overview'

  snapshot = () => this.view
  subscribe = (notify: () => void) => {
    this.listeners.add(notify)
    return () => {
      this.listeners.delete(notify)
    }
  }
  private patch(change: Partial<View>) {
    this.view = { ...this.view, ...change }
    this.listeners.forEach((notify) => notify())
  }
  private clock(serverTime: number) {
    // Subtract transport delay conservatively. A late response cannot extend the 60 ms deadline.
    this.origin = Math.max(serverTime - now(), this.origin - 0.03)
  }
  private get allowed() {
    return this.page === 'control' && this.view.owner && this.view.online && !!this.key
  }
  private clear() {
    this.input?.postMessage({ type: 'cancel' })
    clearInterval(this.timer)
    if (this.view.held) this.patch({ held: '' })
  }
  private async submit(action: string) {
    if (!this.key || (!this.allowed && action !== 'release')) return
    const key = this.key
    const seq = ++key.seq
    try {
      await api(
        'command',
        { token: key.token, seq: seq * 1_000_000, issued: this.origin + now(), action },
        { keepalive: ['release', 'stop'].includes(action) },
      )
      if (this.key === key && key.seq === seq)
        this.patch({ receipt: `#${seq} · 已接收${requests[action]}请求`, failed: false })
    } catch (err) {
      if (this.key !== key || key.seq !== seq) return
      this.clear()
      this.patch({ receipt: message(err), failed: true })
      if (/会话无效|未运行/.test(message(err))) {
        this.key = undefined
        this.patch({ owner: false })
      }
    }
  }
  send = (action: string) => {
    this.clear()
    return this.submit(action)
  }
  stop = () => this.send('stop')
  begin = (action: string) => {
    const f = this.view.live?.frames.at(-1)
    if (
      !this.allowed ||
      this.view.held ||
      document.querySelector('dialog[open]') ||
      document.hidden ||
      !f?.enabled ||
      !f.fresh ||
      !['STAND', 'WALK', 'SQUAT', 'STOPPING'].includes(f.state)
    )
      return
    const key = this.key
    if (!key || !this.input) return
    this.patch({ held: action })
    const id = ++key.seq
    const sample = () => {
      const stamp = now()
      return { id, stamp: performance.timeOrigin + stamp, issued: this.origin + stamp }
    }
    this.input.postMessage({ type: 'begin', ...sample(), action, token: key.token, csrf: csrfToken() })
    this.timer = window.setInterval(() => {
      if (
        !this.allowed ||
        document.hidden ||
        document.querySelector('dialog[open]') ||
        now() - this.view.seen >= 500
      ) {
        this.stop()
        return
      }
      if (this.view.held === action && key === this.key)
        this.input?.postMessage({ type: 'sample', ...sample() })
    }, 15)
  }
  end = (action?: string) => {
    if (this.view.held && (!action || this.view.held === action)) this.stop()
  }
  release = () => {
    this.clear()
    if (!this.key) return
    const promise = this.submit('release')
    this.key = undefined
    this.patch({ owner: false, receipt: '已请求释放控制，等待仿真停步和禁用执行器' })
    return promise
  }
  detach = () => {
    this.release()
    clearInterval(this.polling)
    clearInterval(this.watchdog)
    this.generation++
    this.syncing = false
    this.patch({ ...blank, live: undefined })
  }
  private lost = () => {
    if (!this.view.online) return
    this.release()
    this.patch({ online: false, receipt: '快照过期，状态未知。重连后请重新申请控制。', failed: true })
  }
  private poll = async () => {
    if (this.syncing || !this.view.live) return
    this.syncing = true
    const id = this.generation,
      key = this.key,
      live = this.view.live
    try {
      const d = await api<Snapshot>(
        'state',
        { token: key?.token, after: live.frames.at(-1)?.frame ?? -1 },
        { signal: AbortSignal.timeout(850) },
      )
      if (id !== this.generation || key !== this.key) return
      if (!d.running || d.run !== live.run) {
        this.detach()
        this.patch({ receipt: d.error || '仿真已结束', failed: !!d.error })
        return
      }
      this.clock(d.now)
      if (!d.owned && key) {
        this.key = undefined
        this.clear()
        this.patch({ receipt: '控制权失效，请重新申请', failed: true })
      }
      const newFrames = d.frames.length > 0
      if (!newFrames || d.frames[0].frame === (live.frames.at(-1)?.frame ?? -1) + 1)
        d.frames = live.frames.concat(d.frames).slice(-120)
      this.patch({
        live: d,
        seen: newFrames ? now() : this.view.seen,
        online: newFrames || this.view.online,
        owner: !!this.key && d.owned,
      })
    } catch {
      if (id === this.generation && now() - this.view.seen >= 500) this.lost()
    } finally {
      if (id === this.generation) this.syncing = false
    }
  }
  start = async () => {
    if (this.view.live) return
    const id = this.generation
    const live = await api<Snapshot>('start')
    if (id !== this.generation || this.page !== 'control') return
    this.origin = live.now - now()
    this.patch({ ...blank, live, seen: now(), online: true })
    this.polling = window.setInterval(this.poll, 95)
    this.watchdog = window.setInterval(() => {
      if (now() - this.view.seen >= 500) this.lost()
    }, 35)
    await this.poll()
  }
  claim = async () => {
    const id = this.generation
    const result = await api<{ token: string; now: number }>('command', { action: 'claim' })
    if (id !== this.generation || this.page !== 'control') {
      await api('command', { token: result.token, seq: 1, action: 'release' })
      return
    }
    this.key = { token: result.token, seq: 0 }
    this.clock(result.now)
    this.patch({ owner: true, receipt: '已取得控制权，请单独使能', failed: false })
    await this.poll()
  }
  finish = async () => {
    const run = this.view.live!.run
    await api('command', { action: 'finish' })
    this.detach()
    return run
  }
  navigate = (page: Page) => {
    if (page !== 'control') this.release()
    if (page === 'logs' || page === 'bench') this.detach()
    this.page = page
  }
  bind = () => {
    this.input = new Worker(new URL('./commands.ts', import.meta.url), { type: 'module' })
    this.input.onmessage = ({ data }) => {
      if (this.key?.seq !== data.id || !this.view.held) return
      if (data.error) {
        this.clear()
        this.patch({ receipt: data.error, failed: true })
      } else
        this.patch({ receipt: '#' + data.id + ' · 已接收' + requests[data.action] + '请求', failed: false })
    }
    this.input.onerror = () => {
      this.stop()
      this.patch({ receipt: '持续输入线程不可用，请重新加载页面', failed: true })
    }
    const listeners = new AbortController()
    const options = { signal: listeners.signal }
    window.addEventListener(
      'keydown',
      (e) => {
        if (
          !this.allowed ||
          e.repeat ||
          e.ctrlKey ||
          e.metaKey ||
          e.altKey ||
          e.isComposing ||
          document.querySelector('dialog[open]') ||
          (e.target as Element)?.closest?.('input,[role=combobox],textarea,[contenteditable=true]')
        )
          return
        if (keys[e.code]) {
          e.preventDefault()
          this.begin(keys[e.code])
        } else if (e.code === 'KeyC' && !this.view.held) this.send('center')
        else if (e.code === 'Space' && (e.target as Element).tagName !== 'BUTTON') {
          e.preventDefault()
          this.stop()
        }
      },
      options,
    )
    window.addEventListener(
      'keyup',
      (e) => {
        if (keys[e.code]) this.end(keys[e.code])
      },
      options,
    )
    window.addEventListener(
      'focusin',
      (event) => {
        if ((event.target as Element)?.closest?.('[role=combobox]')) this.end()
      },
      options,
    )
    window.addEventListener('blur', () => this.end(), options)
    document.addEventListener(
      'visibilitychange',
      () => {
        if (document.hidden) this.end()
      },
      options,
    )
    window.addEventListener('pagehide', () => this.release(), options)
    window.addEventListener('offline', this.lost, options)
    return () => {
      listeners.abort()
      this.detach()
      this.input?.terminate()
    }
  }
}
export const sim = new Simulator()
export function useSimulator() {
  useEffect(sim.bind, [])
  return useSyncExternalStore(sim.subscribe, sim.snapshot)
}

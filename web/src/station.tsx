import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import {
  api,
  message,
  titles,
  type Config,
  type Fields,
  type History,
  type Page,
  type Profile,
  type Run,
  type Scope,
} from './core'
import { sim, useSimulator } from './simulation'
import { useFeedback } from './ui'

function currentPage(): Page {
  const hash = location.hash.slice(1)
  return Object.hasOwn(titles, hash) ? (hash as Page) : 'overview'
}
function useStationState(initial: Config) {
  const { notify } = useFeedback()
  const [page, setPage] = useState(currentPage)
  const [config, setConfig] = useState(initial)
  const [data, setData] = useState<History>()
  const [loading, setLoading] = useState(initial.runs.length > 0)
  const [at, setAt] = useState(0)
  const [index, select] = useState(() => initial.joints.findIndex((j) => j.name === 'right_knee'))
  const [scope, setScope] = useState<Scope>('all')
  const [profile, setProfile] = useState<Profile>()
  const currentProfile = useRef(profile)
  useLayoutEffect(() => {
    currentProfile.current = profile
  }, [profile])
  const [drafts, saveDrafts] = useState<Record<string, Fields>>({})
  const [candidate, setCandidate] = useState(false)
  const [speed, setSpeed] = useState(1)
  const [playing, setPlaying] = useState(false)
  const ref = useRef(0)
  const selected = useRef(0)
  const simulation = useSimulator()
  const { live } = simulation
  useEffect(() => {
    if (live || config.read_only || !['control', 'bench', 'lab'].includes(page)) return
    let disposed = false
    async function check() {
      if (document.hidden) return
      try {
        const { running } = await api<{ running: boolean }>('status')
        if (!disposed) setConfig((c) => (c.running === running ? c : { ...c, running }))
      } catch {
        /* Requests themselves fail closed if the server is unavailable. */
      }
    }
    check()
    const timer = setInterval(check, 2500)
    return () => {
      disposed = true
      clearInterval(timer)
    }
  }, [!!live, config.read_only, page])
  useEffect(() => {
    if (!Object.keys(drafts).length) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [drafts])
  const browsing = !live && (page === 'overview' || page === 'logs')
  const rows = live?.frames ?? (browsing ? data?.frames : undefined) ?? []
  const cursor = live ? rows.length - 1 : at
  const frame = rows[cursor]
  const change = useCallback((n: number) => {
    selected.current = n
    setAt(n)
  }, [])
  const seek = useCallback(
    (n: number) => {
      setPlaying(false)
      change(Math.max(0, Math.min(Math.round(n), rows.length - 1)))
    },
    [change, rows.length],
  )
  const toggle = useCallback(() => {
    if (!browsing || rows.length < 2) return
    if (!playing && at === rows.length - 1) change(0)
    setPlaying(!playing)
  }, [playing, at, change, rows.length, browsing])
  const openRun = useCallback(
    async (run: string, offset = 0, first?: number) => {
      const request = ++ref.current
      setPlaying(false)
      setLoading(true)
      try {
        const result = await api<History>('history', { run, offset })
        if (request !== ref.current) return
        setData(result)
        setCandidate(false)
        change(first ?? (result.item.scenario === 'imu_freeze' && result.frames.length > 175 ? 175 : 0))
        return result
      } catch (e) {
        if (request === ref.current) notify(message(e), true)
      } finally {
        if (request === ref.current) setLoading(false)
      }
    },
    [change, notify],
  )
  const refreshList = useCallback(async () => {
    const runs = await api<Run[]>('list')
    setConfig((c) => ({ ...c, runs }))
    return runs
  }, [])
  const generate = useCallback(
    async (physics: boolean) => {
      const result = await api<{ id: string }>('generate', { physics })
      await refreshList()
      await openRun(result.id)
    },
    [refreshList, openRun],
  )
  useEffect(() => {
    if (!browsing || ref.current) return
    const preferred =
      initial.runs.find((r) => r.name === 'free') ||
      initial.runs.find((r) => r.name === 'demo') ||
      initial.runs[0]
    if (preferred) openRun(preferred.id)
  }, [openRun, initial, browsing])
  useEffect(() => {
    function navigate() {
      const next = currentPage()
      if (next === 'lab' && sim.snapshot().live) {
        history.replaceState(null, '', '#control')
        setPage('control')
        sim.navigate('control')
        notify('请先在操控页结束实时仿真并释放控制权，再进入训练。', true)
        return
      }
      sim.navigate(next)
      setPlaying(false)
      setPage(next)
      document.title = titles[next] + ' · Microban Zero'
      window.scrollTo(0, 0)
    }
    navigate()
    window.addEventListener('hashchange', navigate)
    return () => window.removeEventListener('hashchange', navigate)
  }, [notify])
  useEffect(() => {
    if (!playing || !browsing) return
    let handle = 0,
      last = performance.now()
    function step(now: number) {
      let i = selected.current
      while (i < rows.length - 1) {
        const dt = rows[i + 1].ms - rows[i].ms
        const wait = (Number.isFinite(dt) && dt > 0 ? dt : 20) / speed
        if (now - last < wait) break
        last += wait
        i++
      }
      if (i !== selected.current) change(i)
      if (i >= rows.length - 1) setPlaying(false)
      else handle = requestAnimationFrame(step)
    }
    handle = requestAnimationFrame(step)
    return () => cancelAnimationFrame(handle)
  }, [browsing, playing, rows, speed, change])
  useEffect(() => {
    if (!browsing) return
    function key(e: KeyboardEvent) {
      if (
        e.altKey ||
        e.ctrlKey ||
        e.metaKey ||
        (e.target as Element)?.closest?.(
          'input,textarea,[role=combobox],canvas,dialog,[contenteditable=true]',
        ) ||
        document.querySelector('dialog[open]')
      )
        return
      if (e.code === 'Space' && (e.target as Element)?.closest?.('button')) return
      if (!['Space', 'ArrowLeft', 'ArrowRight'].includes(e.code)) return
      e.preventDefault()
      if (e.code === 'Space') toggle()
      else seek(selected.current + (e.code === 'ArrowLeft' ? -1 : 1))
    }
    function hide() {
      if (document.hidden) setPlaying(false)
    }
    window.addEventListener('keydown', key)
    document.addEventListener('visibilitychange', hide)
    return () => {
      window.removeEventListener('keydown', key)
      document.removeEventListener('visibilitychange', hide)
    }
  }, [browsing, seek, toggle])
  return {
    page,
    config,
    setConfig,
    data,
    loading,
    frame,
    index,
    select,
    joint: config.joints[index],
    scope,
    setScope,
    profile,
    setProfile,
    isCurrentProfile: (p: Profile) => currentProfile.current === p,
    drafts,
    saveDrafts,
    candidate,
    setCandidate,
    rows,
    at: cursor,
    speed,
    setSpeed,
    playing,
    setPlaying,
    browsing,
    toggle,
    seek,
    openRun,
    refreshList,
    generate,
    ...simulation,
  }
}

const Context = createContext<ReturnType<typeof useStationState> | null>(null)
export const useStation = () => useContext(Context)!
export function Station({ initial, children }: { initial: Config; children: ReactNode }) {
  return <Context.Provider value={useStationState(initial)}>{children}</Context.Provider>
}

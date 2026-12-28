import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { Pause, Play, Repeat, StepBack, StepForward } from 'lucide-react'
import { Button } from '../ui'
import { Dropdown } from '../Dropdown'
import { atTime } from './types'

export function useClock(end: number, initial = 0, repeat = false, onEdge?: () => void) {
  const [at, set] = useState(Math.min(initial, end))
  const [playing, play] = useState(false)
  const [speed, setSpeed] = useState(1)
  const [loop, setLoop] = useState(repeat)
  const [start, setStart] = useState(0)
  const [stop, setStop] = useState(end)
  const cursor = useRef(at)
  const edge = useRef(onEdge)
  edge.current = onEdge
  function change(k: number) {
    cursor.current = Math.max(0, Math.min(Math.round(k), end))
    set(cursor.current)
  }
  function seek(k: number) {
    play(false)
    change(k)
  }
  function toggle() {
    if (!playing && (at >= (loop ? stop : end) || (loop && at < start))) change(loop ? start : 0)
    play(!playing)
  }
  useEffect(() => {
    setStop(end)
    if (start >= end) setStart(0)
    if (cursor.current > end) seek(end)
  }, [end])
  useEffect(() => {
    if (!playing) return
    let timer = 0,
      origin = performance.now(),
      base = cursor.current
    const last = loop ? stop : end
    function tick(now: number) {
      let k = base + Math.floor((Math.max(0, now - origin) * speed) / 20)
      if (k > last) {
        if (!loop) {
          seek(end)
          return
        }
        edge.current?.()
        origin = now
        base = k = start
      }
      if (k !== cursor.current) change(k)
      timer = requestAnimationFrame(tick)
    }
    function hide() {
      if (document.hidden) play(false)
    }
    document.addEventListener('visibilitychange', hide)
    timer = requestAnimationFrame(tick)
    return () => {
      cancelAnimationFrame(timer)
      document.removeEventListener('visibilitychange', hide)
    }
  }, [playing, end, loop, start, stop, speed])
  function keys(e: KeyboardEvent) {
    if (e.metaKey || e.ctrlKey || e.altKey || document.querySelector('dialog[open]')) return
    if (e.code === 'Space') toggle()
    else if (e.key === 'ArrowRight' || e.key === 'ArrowLeft')
      seek(at + (e.shiftKey ? 10 : 1) * (e.key === 'ArrowRight' ? 1 : -1))
    else return
    e.preventDefault()
    e.stopPropagation()
  }
  return {
    at,
    end,
    seek,
    toggle,
    play,
    playing,
    speed,
    setSpeed,
    loop,
    setLoop,
    start,
    setStart,
    stop,
    setStop,
    keys,
  }
}
export type Clock = ReturnType<typeof useClock>
type Props = {
  clock: Clock
  keys?: number[]
  retime?: (from: number, to: number) => void
  marks?: number[]
  children?: ReactNode
  reference?: boolean
}
export function Timeline({ clock: c, keys = [], retime, marks = [], children, reference }: Props) {
  const rail = useRef<HTMLDivElement>(null)
  const [drag, setDrag] = useState<{ from: number; to: number }>()
  const pct = (k: number) => (100 * k) / Math.max(c.end, 1) + '%'
  function locate(x: number) {
    const r = rail.current!.getBoundingClientRect()
    return Math.max(0, Math.min(c.end, Math.round((c.end * (x - r.left)) / r.width)))
  }
  const ticks = c.end > 500 ? 250 : c.end > 200 ? 50 : c.end > 100 ? 25 : 10
  const list = Array.from({ length: Math.ceil(c.end / ticks) }, (_, i) => i * ticks)
    .filter((k) => c.end - k > ticks * 0.66)
    .concat(c.end)
  return (
    <div className="lab-timeline">
      <div className="lab-bar">
        <Button className="primary small" id="lab-play" icon={c.playing ? Pause : Play} onClick={c.toggle}>
          {c.playing ? '暂停画面' : reference ? '播放参考动作' : '播放'}
        </Button>
        <Button
          className="quiet square"
          aria-label="上一帧"
          icon={StepBack}
          onClick={() => c.seek(c.at - 1)}
          disabled={!c.at}
        />
        <Button
          className="quiet square"
          aria-label="下一帧"
          icon={StepForward}
          onClick={() => c.seek(c.at + 1)}
          disabled={c.at === c.end}
        />
        <output data-testid="cursor">
          <b>{atTime(c.at)}</b>　{c.at} / {c.end} 帧
        </output>
        <Dropdown
          id="lab-speed"
          label="播放速度"
          value={c.speed}
          onChange={c.setSpeed}
          options={[0.25, 0.5, 1, 2].map((v) => ({ value: v, label: v + '×' }))}
        />
        {!reference && (
          <>
            <Button
              className={'quiet small ' + (c.loop ? 'chosen' : '')}
              aria-pressed={c.loop}
              icon={Repeat}
              onClick={() => c.setLoop(!c.loop)}
            >
              循环
            </Button>
            {c.loop && (
              <>
                <Button className="quiet small" disabled={c.at >= c.stop} onClick={() => c.setStart(c.at)}>
                  入点 {c.start}
                </Button>
                <Button className="quiet small" disabled={c.at <= c.start} onClick={() => c.setStop(c.at)}>
                  出点 {c.stop}
                </Button>
                <Button
                  className="quiet small"
                  onClick={() => {
                    c.setStart(0)
                    c.setStop(c.end)
                  }}
                >
                  全段
                </Button>
              </>
            )}
          </>
        )}
        {children}
      </div>
      <div
        ref={rail}
        className="lab-rail"
        role="slider"
        tabIndex={0}
        aria-label="时间轴"
        aria-valuemin={0}
        aria-valuemax={c.end}
        aria-valuenow={c.at}
        aria-valuetext={atTime(c.at)}
        onKeyDown={c.keys}
        onPointerDown={(e) => {
          if (e.button) return
          e.currentTarget.focus()
          e.currentTarget.setPointerCapture(e.pointerId)
          c.seek(locate(e.clientX))
        }}
        onPointerMove={(e) => {
          if (e.currentTarget.hasPointerCapture(e.pointerId)) c.seek(locate(e.clientX))
        }}
      >
        {c.loop && <div className="loop-zone" style={{ left: pct(c.start), width: pct(c.stop - c.start) }} />}
        {list.map((n, i) => (
          <span className={i % 2 ? 'minor' : ''} key={n} style={{ left: pct(n) }}>
            {(n / 50).toFixed(2)} s
          </span>
        ))}
        {marks.map((n) => (
          <i className="fault-tick" key={n} style={{ left: pct(n) }} />
        ))}
        <i className="needle" style={{ left: pct(c.at) }} />
        {keys.map((n) => {
          const k = drag?.from === n ? drag.to : n
          return (
            <button
              key={n}
              className={'diamond' + (c.at === n || drag?.from === n ? ' picked' : '')}
              aria-label={'关键帧 ' + n}
              title={atTime(k) + ' · 第 ' + k + ' 帧'}
              style={{ left: pct(k) }}
              onPointerDown={(e) => {
                e.stopPropagation()
                e.currentTarget.setPointerCapture(e.pointerId)
                c.seek(n)
                setDrag({ from: n, to: n })
              }}
              onPointerMove={(e) => {
                if (!e.currentTarget.hasPointerCapture(e.pointerId) || n === 0 || n === c.end) return
                const to = locate(e.clientX)
                setDrag({ from: n, to })
                c.seek(to)
              }}
              onPointerCancel={() => {
                setDrag(undefined)
                c.seek(n)
              }}
              onPointerUp={(e) => {
                if (drag?.from === n && drag.to !== n) retime?.(n, locate(e.clientX))
                setDrag(undefined)
              }}
              onClick={(e) => {
                if (e.detail === 0) c.seek(n)
              }}
            />
          )
        })}
      </div>
    </div>
  )
}

type Curve = { label: string; values: (number | null | undefined)[]; color: string; dashed?: boolean }
export function Plot({
  lines,
  at,
  seek,
  unit,
  axis,
  marks = [],
}: {
  lines: Curve[]
  at: number
  seek: (k: number) => void
  unit: string
  axis?: number[]
  marks?: number[]
}) {
  const data = lines.flatMap((l) => l.values.filter((n): n is number => Number.isFinite(n)))
  if (!data.length) return <p className="lab-note">暂无可用曲线</p>
  const max = Math.max(...data),
    min = Math.min(...data)
  const end = Math.max(...lines.map((l) => l.values.length - 1), 1)
  const x = (k: number) =>
    1000 * (axis ? (axis[k] - axis[0]) / Math.max(1, axis[axis.length - 1] - axis[0]) : k / end)
  const y = (v: number) => (max === min ? 50 : 94 - (88 * (v - min)) / (max - min))
  const nearest = (e: React.PointerEvent<SVGSVGElement>) => {
    const rect = e.currentTarget.getBoundingClientRect()
    const v = ((e.clientX - rect.left) * 1000) / rect.width
    if (!axis) {
      seek(Math.round((end * v) / 1000))
      return
    }
    seek(axis.reduce((best, _, i) => (Math.abs(x(i) - v) < Math.abs(x(best) - v) ? i : best), 0))
  }
  return (
    <div className="lab-plot">
      <div className="lab-bar">
        {lines.map((l) => (
          <span key={l.label}>
            <i style={{ borderColor: l.color, borderStyle: l.dashed ? 'dashed' : 'solid' }} />
            {l.label} <b>{l.values[at]?.toFixed(3) ?? '—'}</b> {unit}
          </span>
        ))}
      </div>
      <div className="chart-box">
        <span>{max.toFixed(3)}</span>
        <span>{min.toFixed(3)}</span>
        <svg
          viewBox="0 0 1000 100"
          preserveAspectRatio="none"
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId)
            nearest(e)
          }}
          onPointerMove={(e) => {
            if (e.currentTarget.hasPointerCapture(e.pointerId)) nearest(e)
          }}
        >
          {[6, 50, 94].map((k) => (
            <path key={k} d={'M0 ' + k + 'H1000'} stroke="#c5c7c9" strokeDasharray="3 3" />
          ))}
          {marks.map((k) => (
            <path key={k} d={'M' + x(k) + ' 0V100'} stroke="#ff7a2f" strokeWidth="2" />
          ))}
          {lines.map((l) => {
            let move = true
            const d = l.values
              .map((v, i) => {
                if (v == null) {
                  move = true
                  return ''
                }
                const point = move && l.values[i + 1] == null
                const p = (move ? 'M' : 'L') + x(i) + ' ' + y(v) + (point ? 'h.01' : '')
                move = false
                return p
              })
              .join(' ')
            return (
              <path
                key={l.label}
                d={d}
                fill="none"
                strokeWidth="2"
                strokeLinecap="round"
                vectorEffect="non-scaling-stroke"
                stroke={l.color}
                strokeDasharray={l.dashed ? '5 4' : undefined}
              />
            )
          })}
          <path d={'M' + x(at) + ' 0V100'} stroke="#101018" strokeWidth="2" />
        </svg>
      </div>
    </div>
  )
}

import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Box,
  Maximize,
  Minimize,
  Minus,
  Pause,
  Play,
  Plus,
  RotateCcw,
  Scan,
  StepBack,
  StepForward,
} from 'lucide-react'
import { deg } from '../core'
import { useStation } from '../station'
import { Button } from '../ui'
import { Dropdown } from '../Dropdown'
import { createScene } from './scene.js'

function Playback() {
  const { at, frame, rows, data, speed, setSpeed, seek, playing, toggle } = useStation()
  const last = rows.length - 1
  const marks = useMemo(
    () =>
      Array.from(
        new Set(
          data?.events
            .filter((e) => e.level !== 'info')
            .map((e) => rows.findIndex((f) => f.frame === e.frame))
            .filter((i) => i >= 0),
        ),
      ),
    [data, rows],
  )
  return (
    <>
      <Button
        className="square primary"
        id="play"
        aria-label={playing ? '暂停' : '播放'}
        onClick={toggle}
        disabled={!last}
      >
        {playing ? <Pause size={16} /> : <Play size={16} />}
      </Button>
      <Button
        className="square quiet"
        id="prev"
        aria-label="上一帧"
        icon={StepBack}
        onClick={() => seek(at - 1)}
        disabled={at === 0}
      />
      <Button
        className="square quiet"
        id="next"
        aria-label="下一帧"
        icon={StepForward}
        onClick={() => seek(at + 1)}
        disabled={at === last}
      />
      <div className="scrub">
        <input
          id="scrubber"
          type="range"
          aria-label="回放帧"
          min={0}
          max={last}
          value={at}
          onChange={(e) => seek(+e.target.value)}
          style={{ '--pct': (at * 100) / (last || 1) + '%' } as React.CSSProperties}
        />
        {marks.map((i) => (
          <i key={i} style={{ left: (100 * i) / (last || 1) + '%' }} />
        ))}
      </div>
      <output id="frame-no">
        <b>{frame.frame}</b> / {rows[last].frame}
      </output>
      <Dropdown
        id="speed"
        label="播放速度"
        value={speed}
        onChange={setSpeed}
        options={[0.25, 0.5, 1, 2].map((n) => ({ value: n, label: n + '×' }))}
      />
    </>
  )
}

export function Viewer() {
  const { page, rows, browsing, frame, config, index, select, candidate, live, online } = useStation()
  const [positive, setPositive] = useState(false)
  const [expanded, expand] = useState(false)
  const [status, setStatus] = useState('加载 CAD…')
  const scene = useRef<ReturnType<typeof createScene> | null>(null)
  const canvas = useRef<HTMLCanvasElement>(null),
    floor = useRef<HTMLCanvasElement>(null),
    overlay = useRef<HTMLCanvasElement>(null)
  const bench = page === 'bench'
  const shadow = frame?.state === 'SHADOW' && candidate
  const reference = useMemo(
    () => config.joints.map((_, i) => (positive && i === index ? Math.PI / 18 : 0)),
    [config.joints, index, positive],
  )
  const q = bench ? reference : shadow ? frame?.target : frame?.q
  const g = frame?.imu.gravity
  const mode = bench
    ? positive
      ? '正向示意'
      : '零位示意'
    : live && !online
      ? '过期反馈'
      : !q
        ? '参考零位'
        : shadow
          ? '候选 · 未下发'
          : '反馈姿态'
  useEffect(() => {
    scene.current = createScene(
      canvas.current,
      floor.current,
      overlay.current,
      config.joints,
      select,
      setStatus,
    )
    const close = (e: KeyboardEvent) => {
      if (e.key === 'Escape') expand(false)
    }
    window.addEventListener('keydown', close)
    return () => {
      scene.current?.destroy()
      window.removeEventListener('keydown', close)
    }
  }, [config.joints, select])
  useEffect(() => setPositive(false), [index])
  useEffect(() => scene.current?.setPose(q, g, index), [q, g, index])
  const ready = status === 'cad' || status === 'skeleton'
  const tools = [
    ['plus', '放大', Plus, () => scene.current?.magnify(1.16)],
    ['minus', '缩小', Minus, () => scene.current?.magnify(1 / 1.16)],
    ['reset', '恢复视角', RotateCcw, () => scene.current?.resetCamera()],
    ['expand', expanded ? '退出全屏' : '切换全屏', expanded ? Minimize : Maximize, () => expand((v) => !v)],
  ] as const
  return (
    <div id="viewport">
      <section
        id="viewer"
        className={'panel viewer ' + (expanded ? 'expanded' : '')}
        aria-label="机器人三维视图"
      >
        <div id="stage">
          <canvas id="floor" ref={floor} />
          <canvas
            id="robot"
            ref={canvas}
            data-renderer={ready ? status : undefined}
            aria-label="拖动旋转，滚轮缩放，点选关节"
            tabIndex={0}
          />
          <canvas id="labels" ref={overlay} />
          <div id="pose-label">
            <Box size={16} />
            {status === 'skeleton' ? '骨架' : '3D'} · {mode}
            {q && !bench && !live ? ' · 无位移数据' : ''}
          </div>
          <div id="camera">
            {tools.map(([id, title, Icon, click]) => (
              <Button
                key={id}
                id={'cam-' + id}
                className="square"
                title={title}
                aria-label={title}
                icon={Icon}
                onClick={click}
              />
            ))}
          </div>
          {!ready && (
            <div id="model-status" role="status">
              {status}
            </div>
          )}
          <div id="pose-extra">{deg(q?.[index])}</div>
        </div>
        <div id="transport">
          {bench ? (
            <div id="reference">
              <div className="bar">
                <span>仅屏幕示意</span>
                <button
                  className={'small ' + (!positive ? 'active' : '')}
                  id="zero"
                  onClick={() => setPositive(false)}
                >
                  零位
                </button>
                <button
                  className={'small ' + (positive ? 'active' : '')}
                  id="positive"
                  onClick={() => setPositive(true)}
                >
                  正方向 +10°
                </button>
              </div>
            </div>
          ) : browsing && rows.length ? (
            <Playback />
          ) : (
            <div className="viewer-caption">
              <Scan size={16} />
              拖动旋转 · 滚轮缩放 · 点选关节
              {frame && (
                <span id="viewer-state">
                  #{frame.frame} · {frame.state}
                </span>
              )}
            </div>
          )}
        </div>
      </section>
    </div>
  )
}

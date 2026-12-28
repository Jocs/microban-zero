import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Minus, Plus, RotateCcw } from 'lucide-react'
import { deg } from '../core'
import { useStation } from '../station'
import { Button } from '../ui'
import { createScene } from '../viewer/scene.js'
import { useLab } from './context'
import type { Frame } from './types'

export type Scene = ReturnType<typeof createScene>
export type Camera = { current: number[] | null; scenes: Set<Scene> }
export const pair = (): Camera => ({ current: null, scenes: new Set() })
type Props = {
  label: ReactNode
  reference?: number[]
  frame?: Frame
  path?: number[][]
  follow?: boolean
  scale?: number
  sampleTime?: number
  camera?: Camera
  onKeyDown?: React.KeyboardEventHandler
  children?: ReactNode
  compact?: boolean
  plain?: boolean
}
export function Stage({
  frame,
  reference,
  label,
  path,
  follow,
  scale,
  sampleTime,
  camera,
  onKeyDown,
  children,
  compact,
  plain,
}: Props) {
  const { config, index, select } = useStation()
  const { info } = useLab()
  const floor = useRef<HTMLCanvasElement>(null),
    canvas = useRef<HTMLCanvasElement>(null),
    overlay = useRef<HTMLCanvasElement>(null)
  const scene = useRef<Scene | null>(null)
  const [mode, status] = useState('加载 CAD…')
  useEffect(() => {
    function moved(value: number[]) {
      if (!camera) return
      camera.current = value
      camera.scenes.forEach((s) => {
        if (s !== scene.current) s.setCamera(value)
      })
    }
    const view = createScene(canvas.current, floor.current, overlay.current, config.joints, select, status, {
      moved,
      skeleton: info?.skeleton,
    })
    scene.current = view
    camera?.scenes.add(view)
    if (camera?.current) view.setCamera(camera.current)
    return () => {
      camera?.scenes.delete(view)
      view.destroy()
    }
  }, [config.joints, select, camera, info?.skeleton])
  const q = frame?.q_rad ?? reference
  const world = !!(frame?.root_xyz_m && frame.root_quat_wxyz)
  useEffect(() => {
    scene.current?.setPose(
      q,
      frame?.gravity,
      plain ? -2 : index,
      world
        ? {
            root_xyz_m: frame?.root_xyz_m,
            root_quat_wxyz: frame?.root_quat_wxyz,
            command: frame?.command,
            sample: sampleTime == null ? undefined : { seq: frame?.seq, time: sampleTime },
            path,
            follow,
            scale,
          }
        : null,
    )
  }, [q, frame, index, path, follow, scale, world, plain, camera, sampleTime])
  return (
    <section
      className={'lab-stage' + (compact ? ' compact' : '') + (reference ? ' reference' : '')}
      aria-label="机器人三维视图"
    >
      <canvas ref={floor} />
      <canvas
        ref={canvas}
        className="rig"
        tabIndex={0}
        data-renderer={mode}
        aria-label="拖动旋转，滚轮缩放，点选关节"
        onKeyDown={onKeyDown}
      />
      <canvas ref={overlay} />
      <div className="stage-source">
        {mode === 'skeleton' ? '骨架 · ' : ''}
        {label}
        {frame && !world ? ' · 无位移数据' : ''}
      </div>
      <div className="stage-camera">
        <Button aria-label="放大" title="放大" icon={Plus} onClick={() => scene.current?.magnify(1.16)} />
        <Button
          aria-label="缩小"
          title="缩小"
          icon={Minus}
          onClick={() => scene.current?.magnify(1 / 1.16)}
        />
        <Button
          aria-label="恢复视角"
          title="恢复视角"
          icon={RotateCcw}
          onClick={() => scene.current?.resetCamera()}
        />
      </div>
      {mode !== 'cad' && mode !== 'skeleton' && <div className="stage-wait">{mode}</div>}
      {!plain && (
        <div className="stage-angle">
          ID {config.joints[index].id}　{deg(q?.[index])}
        </div>
      )}
      {children}
    </section>
  )
}

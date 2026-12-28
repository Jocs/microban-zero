import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Clipboard,
  Copy,
  DiamondPlus,
  Download,
  Dumbbell,
  FolderOpen,
  Play,
  Redo2,
  SlidersHorizontal,
  Trash2,
  Undo2,
} from 'lucide-react'
import { deg, fmt, label, type Joint } from '../core'
import { useStation } from '../station'
import { Button, Panel, Tag, useFeedback } from '../ui'
import { useLab } from './context'
import { download, Versions } from './Library'
import { check, sample, trainable } from './motion'
import { Stage } from './Stage'
import { Plot, Timeline, useClock } from './Timeline'
import { atTime, frozen } from './types'

const degree = (x: number) => (x * 180) / Math.PI
function group(j: Joint) {
  if (j.name === 'head') return '头部'
  return label(j).slice(0, 1) + (/shoulder|elbow/.test(j.name) ? '臂' : '腿')
}

export function Editor() {
  const { editor, edit, active, start, prepare, info } = useLab()
  const { show, notify } = useFeedback()
  const {
    config: { joints },
    index,
    select,
  } = useStation()
  const { doc, change, undo } = editor
  const { clip, base, dirty } = doc!
  const { keys, end_frame: end } = clip
  const clock = useClock(end, Math.floor(end / 2))
  const { at, seek } = clock
  const key = keys.find((p) => p.frame === at)
  const q = sample(clip, at)
  const joint = joints[index]
  const [copied, copy] = useState<number[]>()
  const [search, filter] = useState('')
  const [link, linkBoth] = useState(false)
  const [expanded, expand] = useState(false)
  const [text, setText] = useState<string>()
  const [duration, setDuration] = useState<string>()
  const [frame, setFrame] = useState<string>()
  const sliding = useRef(false)
  const axisRow = useRef<HTMLButtonElement>(null)
  const twin = /^(left|right)_(hip_pitch|knee|ankle_pitch)$/.test(joint.name)
    ? joints.findIndex(
        (j) => j.name === joint.name.replace(/^(left|right)/, (s) => (s === 'left' ? 'right' : 'left')),
      )
    : -1
  const partner = link && twin >= 0 ? joints[twin] : joint
  const lower = Math.max(joint.lower, partner.lower)
  const upper = Math.min(joint.upper, partner.upper)
  const rate = Math.min(joint.rate, partner.rate)
  const issue = useMemo(() => check(clip, joints), [clip, joints])
  const curve = useMemo(
    () => Array.from({ length: end + 1 }, (_, k) => sample(clip, k)[index]),
    [clip, index, end],
  )
  const canRun = !!base && !dirty && !base.draft && !issue && !active
  const canTrain = trainable(clip, joints)
  function put(pose: number[], coalesce = false) {
    if (!key && keys.length >= 48) return notify('最多 48 个关键帧', true)
    const next = keys
      .filter((k) => k.frame !== at)
      .concat({ frame: at, q_rad: pose })
      .sort((a, b) => a.frame - b.frame)
    change({ ...clip, keys: next }, coalesce)
    clock.play(false)
  }
  function angle(rad: number, one = false) {
    if (!Number.isFinite(rad)) return
    const next = [...q]
    next[index] = rad
    if (link && twin >= 0) next[twin] = rad
    put(next, one)
  }
  function retime(from: number, to: number) {
    setFrame(undefined)
    if (from === to) return
    if (!Number.isInteger(to) || to <= 0 || to >= end || keys.some((k) => k.frame === to)) {
      seek(from)
      return notify('第 ' + to + ' 帧已占用或超出范围，请选择空白帧。', true)
    }
    change({
      ...clip,
      keys: keys.map((k) => (k.frame === from ? { ...k, frame: to } : k)).sort((a, b) => a.frame - b.frame),
    })
    seek(to)
  }
  function resize() {
    if (duration == null) return
    const n = Number(duration) * 50,
      t = Math.round(n)
    if (Math.abs(n - t) > 1e-7 || t < 25 || t > 500 || keys.at(-2)!.frame >= t) {
      notify('时长须为 0.5～10 s，按 0.02 s 递增，且晚于倒数第二个关键帧', true)
    } else if (t !== end) {
      change({ ...clip, end_frame: t, keys: keys.map((p) => (p.frame === end ? { ...p, frame: t } : p)) })
    }
    setDuration(undefined)
  }
  async function extend() {
    const ex = issue?.extension
    if (!ex) return
    const { from, delta } = ex
    if (end + delta > 500) return notify('延长后超过 10 s，请先减小角度或缩短其他段。', true)
    if (
      await show(
        '延长本段',
        <p>
          将 {atTime(from)} 及此后的关键帧向后移 {delta} 帧。该段将在 {atTime(from + delta)} 结束，总时长变为{' '}
          {atTime(end + delta)}。
        </p>,
        '应用新节奏',
      )
    ) {
      change({
        ...clip,
        end_frame: end + delta,
        keys: keys.map((k) => (k.frame < from ? k : { ...k, frame: k.frame + delta })),
      })
    }
  }
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (
        !(e.metaKey || e.ctrlKey) ||
        e.key.toLowerCase() !== 'z' ||
        (e.target as Element)?.closest?.('input,textarea,select,[contenteditable],dialog') ||
        document.querySelector('dialog[open]')
      )
        return
      e.preventDefault()
      clock.play(false)
      undo(e.shiftKey)
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [undo])
  useEffect(() => {
    setText(undefined)
    setFrame(undefined)
  }, [at, index])
  useEffect(() => {
    filter('')
    const el = axisRow.current
    if (el?.parentElement?.parentElement) {
      const box = el.closest('.axis-list')!
      box.scrollTop += el.getBoundingClientRect().top - box.getBoundingClientRect().top - box.clientHeight / 2
    }
  }, [index])
  const value = q[index]
  const title = label(joint) + ' · ID ' + joint.id
  const enterBlur = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') e.currentTarget.blur()
  }
  return (
    <div className="lab-stack editor">
      <div className="lab-bar doc-bar">
        <Button icon={FolderOpen} className="small" onClick={() => edit()}>
          动作库
        </Button>
        <input
          aria-label="动作名称"
          className="clip-name"
          value={clip.name}
          maxLength={48}
          onChange={(e) => change({ ...clip, name: e.target.value })}
        />
        <Versions />
        <Button
          className="small quiet"
          icon={Download}
          disabled={!!issue}
          onClick={() => download(clip, 'motion-' + (base?.id.slice(0, 8) ?? 'local'))}
        >
          导出 JSON
        </Button>
        <button className="lab-collapse small" onClick={() => expand(!expanded)}>
          {expanded ? '收起关节' : '编辑关节'}
        </button>
      </div>
      {doc?.error && (
        <p role="alert" className="lab-error">
          {doc.error}
        </p>
      )}
      <div className="lab-layout">
        <div className="panel viewer">
          <Stage reference={q} label="参考姿态 · 未运行物理" onKeyDown={clock.keys}>
            <div className="stage-meta">
              <b>{atTime(at)}</b>
              <span>{key ? '◆ 整身关键帧' : '线性插值'}</span>
            </div>
          </Stage>
        </div>
        <Panel
          className={'axis-tools lab-aside' + (expanded ? ' expanded-tools' : '')}
          icon={SlidersHorizontal}
          title={title}
          extra={<Tag>{key ? '关键帧' : '插值'}</Tag>}
        >
          <div className="pad">
            <div className="lab-bar">
              <input
                aria-label="目标角度"
                type="number"
                step="0.1"
                value={text ?? fmt(degree(value), 2)}
                onChange={(e) => {
                  setText(e.target.value)
                  if (e.target.value !== '') angle((+e.target.value * Math.PI) / 180)
                }}
                onKeyDown={enterBlur}
                onBlur={() => setText(undefined)}
              />{' '}
              °<code className="push">{fmt(value, 5, ' rad')}</code>
            </div>
            <input
              type="range"
              className="angle-slider"
              aria-label="目标角滑块"
              min={lower}
              max={upper}
              step="0.0001"
              value={value}
              onChange={(e) => {
                angle(+e.target.value, sliding.current)
                sliding.current = true
              }}
              onPointerUp={() => (sliding.current = false)}
              onKeyUp={() => (sliding.current = false)}
              onBlur={() => (sliding.current = false)}
            />
            <div className="lab-bar lab-note">
              {deg(lower)} <span className="mx-auto">限速 {fmt(rate, 2, ' rad/s')}</span>
              {deg(upper)}
            </div>
            <label className="lab-check">
              <input
                type="checkbox"
                disabled={twin < 0}
                checked={link && twin >= 0}
                onChange={(e) => linkBoth(e.target.checked)}
              />
              {twin >= 0
                ? '左右同向联动 · ' + label(joints[twin])
                : joint.name === 'head'
                  ? '头部独立轨道'
                  : '该轴仅支持单独编辑'}
            </label>
            <input
              type="search"
              aria-label="筛选关节"
              placeholder="搜索关节名称或 ID"
              value={search}
              onChange={(e) => filter(e.target.value)}
            />
          </div>
          <div className="axis-list">
            {[...new Set(joints.map(group))].map((name) => {
              const members = joints.filter(
                (j) => group(j) === name && [label(j), j.name, name, '' + j.id].join(' ').includes(search),
              )
              if (!members.length) return null
              return (
                <details key={name} open={!!search || group(joint) === name}>
                  <summary>
                    {name} · {members.length} 轴
                  </summary>
                  {members.map((j) => {
                    const i = joints.indexOf(j)
                    return (
                      <button
                        className={'quiet ' + (i === index ? 'chosen' : '')}
                        ref={i === index ? axisRow : null}
                        key={j.name}
                        onClick={() => select(i)}
                      >
                        <code>{j.id}</code>
                        {label(j)}
                        <b className="push">{deg(q[i])}</b>
                      </button>
                    )
                  })}
                </details>
              )
            })}
          </div>
        </Panel>
      </div>
      <section className="panel editor-rail">
        <Timeline clock={clock} reference keys={keys.map((k) => k.frame)} retime={retime}>
          <Button
            className="quiet square"
            icon={Undo2}
            aria-label="撤销"
            title="撤销"
            disabled={!doc?.undo.length}
            onClick={() => undo()}
          />
          <Button
            className="quiet square"
            icon={Redo2}
            aria-label="重做"
            title="重做"
            disabled={!doc?.redo.length}
            onClick={() => undo(true)}
          />
          <Button
            className="quiet small"
            icon={DiamondPlus}
            disabled={!!key || keys.length >= 48}
            onClick={() => put(q)}
          >
            插入
          </Button>
          <Button
            className="quiet small"
            icon={Copy}
            onClick={() => {
              copy(q)
              notify('已复制第 ' + at + ' 帧的整身姿态')
            }}
          >
            复制
          </Button>
          <Button
            className="quiet small"
            icon={Clipboard}
            disabled={!copied || !!key}
            onClick={() => put(copied!)}
          >
            粘贴
          </Button>
          <Button
            className="quiet small"
            icon={Trash2}
            disabled={!key || !at || at === end}
            onClick={() => change({ ...clip, keys: keys.filter((p) => p.frame !== at) })}
          >
            删除
          </Button>
          <label className="push">
            改时{' '}
            <input
              type="number"
              aria-label="关键帧位置"
              disabled={!key || !at || at === end}
              value={frame ?? at}
              onChange={(e) => setFrame(e.target.value)}
              onBlur={() => {
                if (frame != null) retime(at, Number(frame))
              }}
              onKeyDown={enterBlur}
            />{' '}
            帧
          </label>
          <label>
            时长{' '}
            <input
              type="number"
              aria-label="总时长"
              step=".02"
              value={duration ?? (end / 50).toFixed(2)}
              onChange={(e) => setDuration(e.target.value)}
              onBlur={resize}
              onKeyDown={enterBlur}
            />{' '}
            s
          </label>
        </Timeline>
        <div className="foot lab-bar">
          {issue ? (
            <>
              <button
                className="quiet lab-error"
                onClick={() => {
                  if (issue.k != null) seek(issue.k)
                  if (issue.i != null) select(issue.i)
                }}
              >
                ⚠ {issue.text}
              </button>
              {issue.extension && (
                <Button className="small" onClick={extend}>
                  延长本段
                </Button>
              )}
            </>
          ) : (
            <span className="lab-note">
              {canTrain
                ? '已检查 ' + (end + 1) + ' 帧 · ' + keys.length + ' 个关键帧'
                : '仅可试跑，18 个策略轴均无有效变化'}
              {dirty || base?.draft ? ' · 请先保存新版本' : ''}
            </span>
          )}
          <Button
            className="push"
            icon={Play}
            disabled={!canRun}
            onClick={() => start({ task: 'trial', clip: frozen(base!) })}
          >
            物理试跑
          </Button>
          <Button
            className="primary"
            icon={Dumbbell}
            disabled={!canRun || !canTrain || !info?.training}
            onClick={() => prepare({ task: 'track', clip: frozen(base!) })}
          >
            训练此动作
          </Button>
        </div>
      </section>
      <section className="panel pad">
        <Plot
          lines={[{ values: curve, label: label(joint) + ' · 参考', color: '#bc540a', dashed: true }]}
          at={at}
          seek={seek}
          unit="rad"
          marks={keys.map((p) => p.frame)}
        />
      </section>
    </div>
  )
}

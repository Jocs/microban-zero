import type { Joint } from '../core'
import { label } from '../core'
import { atTime, type Clip } from './types'

export function sample(clip: Clip, k: number) {
  const keys = clip.keys
  const i = keys.findIndex((p) => p.frame >= k)
  if (i < 0) return keys.at(-1)!.q_rad
  const b = keys[i],
    a = keys[i - 1]
  if (!a || b.frame === k) return b.q_rad
  const f = (k - a.frame) / (b.frame - a.frame)
  return a.q_rad.map((v, j) => v + (b.q_rad[j] - v) * f)
}

export function check(clip: Clip, joints: Joint[]) {
  if (!clip.name.trim() || Array.from(clip.name.trim()).length > 48)
    return { text: '请输入 1 到 48 个字符的动作名称' }
  if (clip.keys.length > 48) return { text: '最多支持 48 个整身关键帧' }
  for (let k = 0, last = sample(clip, 0); k <= clip.end_frame; k++) {
    const q = sample(clip, k)
    for (let i = 0; i < joints.length; i++) {
      const j = joints[i],
        v = q[i],
        rate = Math.abs(v - last[i]) * 50
      const where =
        '第 ' + k + ' 帧 · ' + atTime(k) + ' · ' + label(j) + ' ID ' + j.id + ' · ' + v.toFixed(5) + ' rad'
      if (k === 0 && v !== 0) return { text: where + ' · 首帧必须为 0 rad', k, i }
      if (v < j.lower - 1e-9 || v > j.upper + 1e-9)
        return { text: where + ' 越界，允许 ' + j.lower + ' 至 ' + j.upper + ' rad', k, i }
      if (rate > j.rate + 1e-6) {
        const p = clip.keys.findIndex((a) => a.frame >= k)
        const left = clip.keys[p - 1],
          right = clip.keys[p]
        const delta =
          Math.ceil(
            Math.max(...joints.map((m, n) => (Math.abs(right.q_rad[n] - left.q_rad[n]) * 50) / m.rate)),
          ) -
          (right.frame - left.frame)
        return {
          text: where + ' 过快，' + rate.toFixed(3) + ' rad/s 超过 ' + j.rate + ' rad/s',
          k,
          i,
          extension: { from: right.frame, delta },
        }
      }
    }
    last = q
  }
}

export function trainable(clip: Clip, joints: Joint[]) {
  return joints.some((j, i) => {
    const angles = clip.keys.map((k) => k.q_rad[i])
    return j.name !== 'head' && Math.max(...angles) - Math.min(...angles) > 0.01
  })
}

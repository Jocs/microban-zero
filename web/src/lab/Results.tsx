import { Flag, ChevronRight, TriangleAlert, History, Cpu, ShieldCheck } from 'lucide-react'
import { api, fmt, type Evidence } from '../core'
import { Button, Facts, Panel, Tag, useFeedback } from '../ui'
import { EvidenceView } from '../Evidence'
import { useLab, useRead } from './context'
import {
  number,
  sourceNames,
  states,
  taskNames,
  type Item,
  type Page,
  type Report,
  type Score,
} from './types'

export function ScoreTable({ score, run, track }: { score: Score; run: string; track: boolean }) {
  const { replay } = useLab()
  return (
    <Panel
      title={'第 ' + score.iteration + ' 轮 · 全组独立评估'}
      icon={Flag}
      extra={<Tag tone={score.conclusion.startsWith('尚未') ? '' : 'good'}>{score.conclusion}</Tag>}
    >
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              {[
                '方案',
                '完整执行',
                '活动轴误差 rad',
                '峰值漂移 mm',
                '足滑 mm',
                '平均末段稳定帧',
                '饱和帧比例',
                '跌倒 / 碰撞 / 越限（例）',
              ].map((k) => (
                <th key={k}>{k}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Object.entries(score.groups).map(([key, x]) => (
              <tr key={key}>
                <td>{key === 'policy' && !track ? '训练策略' : sourceNames[key]}</td>
                <td>
                  {x.complete} / {x.count}
                </td>
                <td>{fmt(x.mae_rad, 6)}</td>
                <td>{fmt(x.drift_mm, 3)}</td>
                <td>{fmt(x.slip_mm, 3)}</td>
                <td>{fmt(x.stable_last_25, 1)}</td>
                <td>{x.saturation_ratio == null ? '未测' : fmt(x.saturation_ratio * 100, 2, '%')}</td>
                <td>
                  {x.falls} / {x.collisions} / {x.limits}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="lab-bar pad">
        <span className="lab-note">
          3 个种子 × {score.distinct_domains} 种不同条件 · 共同完成 {score.common} 例
          {score.improvement != null
            ? ' · ' +
              (score.improvement < 0 ? '误差增大 ' : '误差改善 ') +
              fmt(100 * Math.abs(score.improvement), 2, '%')
            : ''}
          {score.drift_change_mm != null ? ' · 漂移变化 ' + fmt(score.drift_change_mm, 3, ' mm') : ''}
        </span>
        {score.first_fault && (
          <Button
            icon={TriangleAlert}
            className="small"
            onClick={() => replay(run, score.first_fault!.eval_id, score.first_fault!.frame)}
          >
            定位异常 · #{score.first_fault.frame}
          </Button>
        )}
        <Button
          className="small reverse push"
          icon={ChevronRight}
          onClick={() => replay(run, score.episodes?.policy?.[0])}
        >
          回放与比较
        </Button>
      </div>
    </Panel>
  )
}

type Batch = {
  median: number
  minimum: number
  maximum: number
  peak_rss_bytes: number
  read_ms_p95: number
  age_ms_p95: number
}
type Bench = {
  envs: number
  updates: number
  repeats: number
  warmup: number
  samples_per_repeat: number
  rows: { workers: number; off: Batch; on: Batch; loss: number }[]
  rss_method: string
  recommendation: number
  platform: { cpu: string; system: string; memory_bytes: number; architecture: string }
}
export function BenchTable({ report }: { report: Report }) {
  const r = report.result as Bench | undefined
  if (!r?.rows) return null
  const p = r.platform
  const speed = (b: Batch) => fmt(b.median, 0) + ' (' + fmt(b.minimum, 0) + '–' + fmt(b.maximum, 0) + ')'
  return (
    <Panel title="本机测速 · 样本/秒" icon={Cpu} extra={<Tag>中位数与范围</Tag>}>
      <div className="pad lab-stack">
        <b>
          {p.cpu} · {p.architecture} · {fmt(p.memory_bytes / 2 ** 30, 0, ' GiB')} · {p.system}
        </b>
        <p>
          固定 {r.envs} 个环境，每档预热 {r.warmup} 轮，重复 {r.repeats} 次。每次 {r.samples_per_repeat}{' '}
          样本，含采样、推理和 {r.updates} 次 PPO 更新。
        </p>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {['进程', '关闭监看', '开启监看', '吞吐损失', '峰值 MiB', '读取 P95 ms', '快照 P95 ms'].map(
                  (k) => (
                    <th key={k}>{k}</th>
                  ),
                )}
              </tr>
            </thead>
            <tbody>
              {r.rows.map((b) => (
                <tr key={b.workers}>
                  <td>{b.workers || '串行'}</td>
                  <td>{speed(b.off)}</td>
                  <td>{speed(b.on)}</td>
                  <td>{fmt(b.loss * 100, 1, '%')}</td>
                  <td>{fmt(b.on.peak_rss_bytes / 2 ** 20, 0)}</td>
                  <td>{fmt(b.on.read_ms_p95, 2)}</td>
                  <td>{fmt(b.on.age_ms_p95, 1)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p>
          建议{r.recommendation ? r.recommendation + ' 个工作进程' : '串行'}
          ，可在高级设置中手动选择。与最高吞吐相差不超过 5% 时优先选择较少进程。
        </p>
        <small>
          {r.rss_method}。每进程 1
          个计算线程。监看计入本机快照生成、读取与序列化，浏览器绘制另测。负损失表示本轮测得更快，可能来自波动。温度与功耗未知。
        </small>
      </div>
    </Panel>
  )
}

type Standard = {
  verification: { model_sha256: string; max_error: number; torch_max_error: number; count: number }
  assessment_passed?: boolean
  procedure_complete?: boolean
  review?: { completed: number; passed: number; calls: number; drift_m?: number }
  policy: string
  report?: string
}
export function Verification({ report: r }: { report: Report }) {
  const { show } = useFeedback()
  const data = r.result as Standard | undefined
  if (!r.complete_evidence || !data?.verification)
    return <div className="notice bad">证据不完整，无法判定。{r.reason}</div>
  const v = data.verification,
    t = r.manifest.task
  const title =
    t === 'export'
      ? 'FP32 一致性已核验'
      : t === 'short'
        ? data.procedure_complete
          ? '短测流程完成 · 不评定步态'
          : '短测流程存在故障'
        : data.assessment_passed
          ? '已评估 · 仿真指标达标'
          : '已评估 · 未达标'
  async function review() {
    const e = await api<Evidence>('evidence')
    const matches = (p: { name: string; hash: string; error?: string }) =>
      p.name.startsWith('training/lab-' + r.run_id + '/') && (p.hash === v.model_sha256 || p.error)
    const selected = {
      ...e,
      policies: e.policies.filter(matches),
      matrices: e.matrices.filter(matches),
      zero: e.zero.filter(matches),
      bench: [],
    }
    await show('本次策略与验收记录', <EvidenceView data={selected} />)
  }
  return (
    <Panel icon={ShieldCheck} title={title} extra={<Tag>实机未放行</Tag>}>
      <div className="pad lab-stack">
        <Facts
          rows={[
            [
              '指定检查点',
              '#' + r.manifest.parent?.run_id.slice(0, 8) + ' · 第 ' + r.manifest.parent?.checkpoint + ' 轮',
            ],
            ['ONNX SHA-256', v.model_sha256.slice(0, 16) + '…'],
            [
              '一致性验证',
              '255 + ' +
                (v.count - 255) +
                ' 个向量 · 最大误差 ' +
                v.max_error.toExponential(3) +
                ' · 训练器 ' +
                v.torch_max_error.toExponential(3),
            ],
            ...(t === 'zero'
              ? ([
                  [
                    '零速推理',
                    (data.review ? number(data.review.calls) : '—') +
                      ' / 1,500 次 · 漂移 ' +
                      fmt(data.review?.drift_m == null ? null : data.review.drift_m * 1000, 3, ' mm'),
                  ],
                ] as [string, string][])
              : []),
            ...(t === 'short' || t === 'full'
              ? ([
                  [
                    '标准矩阵',
                    data.review?.completed +
                      ' / 30 组完成 · ' +
                      (t === 'full' ? data.review?.passed + ' 组达标' : '每组计划 96 帧'),
                  ],
                ] as [string, string][])
              : []),
          ]}
        />
        <code>{data.report ?? data.policy}</code>
        <div>
          <Button className="small" icon={History} onClick={review}>
            查看关联验收记录
          </Button>
        </div>
      </div>
    </Panel>
  )
}

export function Related({ report: r }: { report: Report }) {
  const { replay } = useLab()
  const { data } = useRead<Page<Item>>('lablist', { parent: r.run_id, limit: 100 })
  const parent = r.manifest.parent
  if (!parent && !data?.total) return null
  return (
    <Panel icon={History} title="关联实验">
      <div className="pad lab-stack">
        {parent && (
          <div>
            <Button className="small" onClick={() => replay(parent.run_id)}>
              来源 #{parent.run_id.slice(0, 8)} · 第 {parent.checkpoint} 轮
            </Button>
          </div>
        )}
        {data?.items.map((x) => (
          <div key={x.run_id} className="lab-bar">
            <Button className="small" onClick={() => replay(x.run_id)}>
              {taskNames[x.task]} #{x.run_id.slice(0, 8)}
            </Button>
            <span>
              第 {x.parent?.checkpoint} 轮 · {states[x.state]} ·{' '}
              {x.complete_evidence ? '查看结果' : '证据不完整'}
            </span>
          </div>
        ))}
      </div>
    </Panel>
  )
}

import { fmt, type Matrix, type Evidence } from './core'
import { Raw, Tag } from './ui'

const checkNames: Record<string, string> = {
  distance: '前进距离',
  left: '左转',
  right: '右转',
  stand: '站立',
  stop: '停步',
  upright: '直立',
  no_collision: '碰撞',
  no_limit: '限位',
  controller: '控制器',
}
function MatrixResult({ m }: { m: Matrix }) {
  const failures = m.cases.filter((c) =>
    m.short ? !c.complete || c.fault || c.failed.some((k) => k !== 'complete') : !c.passed,
  )
  const count = m.short ? m.completed : m.passed
  const ok = m.short ? m.cycle_checks : m.passed === m.total
  return (
    <article>
      <strong>
        {m.kind} · {m.short ? '短测' : '完整动作矩阵'}
      </strong>
      <Tag tone={ok ? 'good' : 'bad'}>
        {count}/{m.total} · {m.short ? '完成' : '通过'}
      </Tag>
      <p>
        模型 {m.hash.slice(0, 12)} · 中止 {m.attempted - m.completed} 组 · 未跑 {m.total - m.attempted} 组
      </p>
      <p>
        {m.short
          ? '仅检查仿真流程，不评定步态。'
          : m.eligible
            ? '仿真验收达标，实机仍需独立核验。'
            : '未放行。'}
      </p>
      <small>{m.name}</small>
      {failures.length > 0 && (
        <details>
          <summary>失败用例 · {failures.length}</summary>
          {failures.map((c, i) => (
            <p key={i}>
              种子 {c.seed} · 延迟 {c.delay} 帧 · 回差 {c.backlash} rad ·{' '}
              {c.fault || c.failed.map((k) => checkNames[k] || k).join(' / ')}
              {c.limits.length > 0 ? ' · ' + c.limits.join(' / ') : ''}
              {!c.complete ? ' · 仅运行 ' + c.frames + ' 帧' : ''}
              {!m.short ? ' · 起步与前进 ' + fmt(c.walk_m, 4, ' m') : ''}
            </p>
          ))}
        </details>
      )}
    </article>
  )
}
export function EvidenceView({ data: r }: { data: Evidence }) {
  const matrices = r.matrices.filter((m) => !m.error)
  const policies = r.policies.filter((p) => !p.error)
  const zero = r.zero.filter((z) => !z.error)
  const invalid = [...r.policies, ...r.matrices, ...r.zero].filter((m) => m.error)
  return (
    <>
      <p>兼容性、导出一致性、独立动作验收分别判定。实机运动未开放。</p>
      {r.error}
      <h3>独立仿真</h3>
      {matrices.length ? (
        matrices.map((m) => <MatrixResult key={m.name} m={m} />)
      ) : (
        <p className="empty">未找到匹配的验收矩阵</p>
      )}
      <h3>独立零速测试</h3>
      {zero.length ? (
        zero.map((z) => (
          <article key={z.name}>
            <strong>PPO · {z.hash.slice(0, 12)}</strong>
            <Tag tone={z.passed ? 'good' : 'bad'}>{z.passed ? '通过' : '未通过'}</Tag>
            <p>
              调用 {z.calls.toLocaleString('zh-CN')} 次 · 水平漂移{' '}
              {fmt(z.drift_m == null ? null : z.drift_m * 1000, 3, ' mm')}
            </p>
            <small>{z.name}</small>
          </article>
        ))
      ) : (
        <p className="empty">没有匹配的零速记录</p>
      )}
      <h3>ONNX 导出一致性</h3>
      {policies.length ? (
        policies.map((p) => (
          <article key={p.id}>
            <strong>
              {p.kind} · {p.hash.slice(0, 12)}
            </strong>
            <Tag>{p.shadow_candidate ? 'PPO 一致' : '仅限仿真'}</Tag>
            <p>
              {p.schema} · {p.count} 组 · 最大误差 {p.max_error} · 训练器误差 {p.torch_error ?? '—'}
            </p>
            <Raw value={p} title="查看清单" />
          </article>
        ))
      ) : (
        <p className="empty">没有兼容策略</p>
      )}
      <h3>台架证据</h3>
      {r.bench.length ? (
        r.bench.map((b) => <Raw key={b.name} value={b} title={b.name} />)
      ) : (
        <p className="empty">未提供台架汇总报告</p>
      )}
      {invalid.length > 0 && <Raw value={invalid} title={`不兼容或缺少证据 · ${invalid.length} 项`} />}
      <Raw value={r.identity} title="当前模型与资产摘要" />
    </>
  )
}

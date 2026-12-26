import { useEffect, useMemo, useRef, useState, type PointerEvent } from 'react'
import {
  Activity,
  ChartNoAxesCombined,
  ChevronRight,
  Compass,
  Focus,
  Layers,
  SlidersHorizontal,
  Timer,
  TriangleAlert,
} from 'lucide-react'
import { deg, fmt, label, triple, type Device, type Sample, type Stats } from './core'
import { useStation } from './station'
import { Button, Facts, JointSelect, Panel, Raw, Tag } from './ui'
import { drawChart } from './chart.js'

function liveStats(rows: Sample[]): Stats {
  function metric(k: 'age' | 'work' | 'infer') {
    const a = rows
      .map((r) => r[k])
      .filter((v): v is number => typeof v === 'number')
      .sort((a, b) => a - b)
    return a.length ? { p99: a[Math.ceil(a.length * 0.99) - 1], worst: a[a.length - 1] } : undefined
  }
  const elapsed = (rows.at(-1)?.wall ?? 0) - (rows[0]?.wall ?? 0)
  return {
    hz: elapsed > 0 ? (1000 * (rows.length - 1)) / elapsed : undefined,
    new_hz: elapsed > 0 ? (1000 * rows.slice(1).filter((f) => f.fresh).length) / elapsed : undefined,
    age: metric('age'),
    work: metric('work'),
    infer: metric('infer'),
    bus: rows.reduce((n, f) => n + (f.bus || 0), 0),
    missed: rows.filter((f) => f.fresh === false).length,
    dropped: rows.at(-1)?.dropped,
    overrun: rows.filter((f) => (f.work || 0) >= 20).length,
  }
}
function useStats() {
  const { live, data, rows } = useStation()
  return useMemo(() => (live ? liveStats(rows) : (data?.stats ?? {})), [live, rows, data])
}

export function Health() {
  const { frame: f, live, online, data } = useStation()
  const stats = useStats()
  const damaged = !live && data?.error
  const ok = !damaged && !!f?.q && !f.reason && (!live || online)
  const status =
    live && !online
      ? '反馈过期'
      : damaged
        ? '记录异常'
        : f?.reason
          ? '存在异常'
          : ok
            ? '反馈有效'
            : f?.state === 'CAPTURED'
              ? '诊断记录'
              : '等待数据'
  const ids = !live && data?.item.scenario === 'bus' && data.details?.ids
  const count =
    live && !online
      ? '—'
      : f?.q
        ? 19
        : ids && !data.error && Array.isArray(data.details?.actual) && !stats.bus
          ? data.details.actual.length
          : '—'
  const metrics = [
    [Layers, '关节反馈', count, '/ ' + (ids ? ids.length : 19), 'bg-[#97f2da]'],
    [
      Activity,
      '控制频率',
      f?.state === 'CAPTURED' ? '—' : fmt(stats.hz, Number.isInteger(stats.hz) ? 0 : 1),
      'Hz',
      'bg-[#ffdf69]',
    ],
    [
      Timer,
      f?.source === 'receive' ? 'IMU 接收年龄' : 'IMU 样本年龄',
      fmt(f?.age, Number.isInteger(f?.age) ? 0 : 1),
      'ms',
      'bg-[#a7d3ff]',
    ],
    [TriangleAlert, '总线错误', fmt(f?.bus, 0), '次', 'bg-[#ffad78]'],
  ] as const
  return (
    <Panel
      title="运行状态"
      icon={Activity}
      className="health"
      extra={<Tag tone={ok ? 'good' : f?.reason || damaged ? 'bad' : ''}>{status}</Tag>}
    >
      <div className="metrics" id="metrics">
        {metrics.map(([Icon, title, value, unit, tone]) => (
          <div key={title} className="metric">
            <span className={'tile ' + tone}>
              <Icon size={20} />
            </span>
            <div>
              <span>{title}</span>
              <strong>
                {value}
                <small>{unit}</small>
              </strong>
            </div>
          </div>
        ))}
      </div>
    </Panel>
  )
}

export function JointTrend() {
  const { frame: f, index, config, rows, at, select, seek, browsing } = useStation()
  const chart = useRef<HTMLCanvasElement>(null)
  const q = f?.q?.[index],
    t = f?.target?.[index]
  const name = f?.state === 'SHADOW' ? '未下发候选' : '目标角'
  const delta = t != null && q != null ? t - q : null
  useEffect(() => {
    const canvas = chart.current!
    const draw = () => drawChart(canvas, rows, at, index)
    draw()
    const observer = new ResizeObserver(draw)
    observer.observe(canvas)
    return () => observer.disconnect()
  }, [at, rows, index])
  function jump(e: PointerEvent<HTMLCanvasElement>) {
    if (!browsing || !rows.length) return
    const rect = e.currentTarget.getBoundingClientRect()
    seek(((e.clientX - rect.left - 37) / (rect.width - 51)) * (rows.length - 1))
  }
  return (
    <Panel
      title="关节详情"
      icon={Focus}
      className="joint-panel"
      extra={<JointSelect joints={config.joints} index={index} select={select} />}
    >
      <div className="detail" id="detail">
        <div>
          <small>反馈角</small>
          <strong>{deg(q)}</strong>
        </div>
        <div>
          <small>{name}</small>
          <strong>{deg(t)}</strong>
        </div>
        <div>
          <small>偏差</small>
          <strong>{deg(delta, 2)}</strong>
        </div>
      </div>
      <div className="chart-wrap">
        <canvas
          id="chart"
          aria-label="反馈和目标随帧号变化，点击定位"
          ref={chart}
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId)
            jump(e)
          }}
          onPointerMove={(e) => {
            if (e.currentTarget.hasPointerCapture(e.pointerId)) jump(e)
          }}
        />
      </div>
      <div className="bar legend">
        <span>
          <i />
          反馈角
        </span>
        <span>
          <i />
          {name}
        </span>
        <span className="!text-xs">帧号</span>
      </div>
    </Panel>
  )
}
export function Timing() {
  const { frame: f, live, data } = useStation()
  const stats = useStats()
  const imu = f?.imu,
    g = imu?.gravity
  const roll = g?.length === 3 ? Math.atan2(-g[1], -g[2]) : null
  const pitch = g?.length === 3 ? Math.atan2(g[0], Math.hypot(g[1], g[2])) : null
  const times = [
    ['工作', f?.work, stats.work],
    ['推理', f?.infer, stats.infer],
    [f?.source === 'receive' ? '接收年龄' : '采样年龄', f?.age, stats.age],
  ] as const
  return (
    <>
      <Panel title="躯干姿态" icon={Compass} extra={<Tag>IMU</Tag>}>
        <div id="imu">
          <div className="bar attitude">
            <div className={'horizon ' + (roll === null ? 'unknown' : '')}>
              <div style={{ transform: `rotate(${-(roll || 0)}rad) translateY(${(pitch || 0) * 28}px)` }} />
              <i />
            </div>
            <div>
              <small>横滚 Roll</small>
              <strong>{deg(roll, 2)}</strong>
            </div>
            <div>
              <small>俯仰 Pitch</small>
              <strong>{deg(pitch, 2)}</strong>
            </div>
          </div>
          <Facts
            rows={[
              [imu?.accel ? '比力 · g' : '重力投影', triple(imu?.accel || g, 3)],
              ['角速度 · rad/s', triple(imu?.gyro, 3)],
              [
                '样本序号 / 有效位',
                `${imu?.seq ?? '—'} / ${imu?.valid == null ? '—' : imu.valid ? '有效' : '无效'}`,
              ],
              [
                '采样 / 接收 · ms',
                `${imu?.sample_ms ?? '—'} / ${imu?.receive_ms ?? (imu?.received_ns ? fmt(imu.received_ns / 1e6, 1) : '—')}`,
              ],
            ]}
          />
        </div>
      </Panel>
      <Panel title="时序统计" icon={Timer} extra={<Tag>{live ? '实时窗口' : '本页记录'}</Tag>}>
        <div id="timing">
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>单位 ms</th>
                  <th>当前</th>
                  <th>P99</th>
                  <th>最差</th>
                </tr>
              </thead>
              <tbody>
                {times.map(([k, v, a]) => (
                  <tr key={k}>
                    <td>{k}</td>
                    <td>{fmt(v, 3)}</td>
                    <td>{fmt(a?.p99, 3)}</td>
                    <td>{fmt(a?.worst, 3)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Facts
            rows={[
              ['有效新样本', fmt(stats.new_hz, 1, ' Hz')],
              ['旧样本 / 工作超周期', `${stats.missed ?? '—'} / ${stats.overrun ?? '—'}`],
              ['漏周期 / 累计总线错误', `${stats.dropped ?? '—'} / ${stats.bus ?? '—'}`],
              ['时间基准', live ? '单调时钟 · 最近 120 帧' : data?.item.timebase || '—'],
            ]}
          />
        </div>
      </Panel>
    </>
  )
}

const groups = ['全部', '左腿', '右腿', '左臂', '右臂', '头部']
function group(name: string) {
  if (name === 'head') return 5
  return (/elbow|shoulder/.test(name) ? 3 : 1) + (name.startsWith('left') ? 0 : 1)
}
function extrema(results: Device[], key: 'voltage_v' | 'temperature_c', sign: number) {
  const items = results.filter((d) => d.candidate_feedback?.[key] != null)
  items.sort((a, b) => sign * (a.candidate_feedback![key] - b.candidate_feedback![key]))
  return items[0] ? `${items[0].candidate_feedback![key]} · ID ${items[0].id}` : '—'
}
export function JointTable() {
  const { config, frame: f, index, select, joint: j, data, live } = useStation()
  const [filter, setFilter] = useState(0)
  const shadow = f?.state === 'SHADOW'
  const inspection = shadow
    ? (f.devices ?? [])
    : !live &&
        data?.item.scenario === 'bus' &&
        !data.error &&
        Array.isArray(data.details?.actual) &&
        !data.stats.bus
      ? data.details.actual
      : []
  const raw = inspection.find((r) => r.id === j.id)
  const readings = raw?.candidate_feedback
  const sorted = useMemo(
    () =>
      config.joints.map((j, i) => ({ j, i, g: group(j.name) })).sort((a, b) => a.g - b.g || a.j.id - b.j.id),
    [config.joints],
  )
  useEffect(() => setFilter((v) => (v === group(j.name) ? v : 0)), [j])
  return (
    <Panel
      title="关节监控"
      icon={Layers}
      className="axes-panel"
      extra={
        <Button
          id="calibrate"
          className="quiet small"
          icon={SlidersHorizontal}
          disabled={config.read_only}
          onClick={() => (location.hash = 'bench')}
        >
          标定此轴
        </Button>
      }
    >
      <div className="segments" id="groups">
        {groups.map((g, i) => (
          <button key={g} className={filter === i ? 'active' : ''} onClick={() => setFilter(i)}>
            {g}
          </button>
        ))}
      </div>
      <div className="table-wrap">
        <table id="axes">
          <thead>
            <tr>
              <th>关节</th>
              <th>ID</th>
              <th>反馈 °</th>
              <th>{shadow ? '候选' : '目标'} °</th>
              <th>偏差 °</th>
              <th>速度 rad/s</th>
              <th />
            </tr>
          </thead>
          <tbody id="table">
            {sorted
              .filter((row) => !filter || filter === row.g)
              .map(({ j, i }) => {
                const q = f?.q?.[i],
                  t = f?.target?.[i],
                  bad = f?.bad?.includes(j.id)
                const cell = (n?: number) => (n == null ? '—' : fmt((n * 180) / Math.PI, 2))
                return (
                  <tr
                    key={j.id}
                    data-axis={i}
                    onClick={() => select(i)}
                    className={`${i === index ? 'selected' : ''} ${bad ? 'invalid' : ''}`}
                  >
                    <td>
                      <button className="quiet" title={j.name}>
                        {label(j)}
                      </button>
                    </td>
                    <td>{j.id}</td>
                    <td>{bad ? '异常' : cell(q)}</td>
                    <td>{cell(t)}</td>
                    <td>{t != null && q != null ? cell(t - q) : '—'}</td>
                    <td>{fmt(f?.dq?.[i], 3)}</td>
                    <td>
                      <ChevronRight size={14} />
                    </td>
                  </tr>
                )
              })}
          </tbody>
        </table>
      </div>
      <div id="axis-detail">
        <strong>
          {label(j)} · ID {j.id}
        </strong>{' '}
        <code>{j.name}</code>
        <Facts
          rows={[
            ['步态索引', j.index ?? '独立保持'],
            ['仿真限位 · rad', `${fmt(j.lower, 3)} … ${fmt(j.upper, 3)}`],
            ['反馈 · rad', fmt(f?.q?.[index], 5)],
            ['原始反馈 tick', readings?.tick],
            [shadow ? '候选 tick · 未下发' : '目标 tick', f?.ticks?.[index]],
            [
              '温度 / 电压 / 电流',
              readings
                ? `${readings.temperature_c} °C / ${readings.voltage_v} V / ${readings.current_ma} mA`
                : '— / — / —',
            ],
            ['报警 / 扭矩回读', `${readings?.status ?? '—'} / ${raw?.torque ?? '未知'}`],
          ]}
        />
        {inspection.length > 0 && (
          <>
            <small>{shadow ? '本帧影子回读' : '本次舵机检查'} · 候选 HLS 解释，单位待核实</small>
            <Facts
              rows={[
                ['最低电压 · V', extrema(inspection, 'voltage_v', 1)],
                ['最高温度 · °C', extrema(inspection, 'temperature_c', -1)],
              ]}
            />
          </>
        )}
      </div>
    </Panel>
  )
}
export function FrameDetail() {
  const { frame: f } = useStation()
  return (
    <Panel
      title="帧详情"
      icon={ChartNoAxesCombined}
      extra={<code id="current-frame">{f ? '#' + f.frame : '—'}</code>}
    >
      {f ? (
        <div id="details">
          <Facts
            rows={[
              ['控制器', f.state],
              ['请求', f.req?.mode],
              ['请求速度 · m/s, rad/s', triple(f.req?.command)],
              ['采纳速度 · m/s, rad/s', triple(f.velocity)],
              ['帧起点', fmt(f.ms, 2, ' ms')],
              ['IMU 新样本', f.fresh == null ? '—' : f.fresh ? '是' : '否'],
              [f.state === 'SHADOW' ? '候选目标 · 未下发' : '目标', f.target ? '已生成' : '无'],
              ['仿真执行器', f.enabled == null ? '—' : f.enabled ? '启用' : '禁用'],
              ['接触数', f.contacts],
              ['扭矩回读', '未知'],
            ]}
          />
          {f.packet != null && <Raw value={f.packet} title="原始收发包 · 单调时间 ns" open />}
          <Raw value={f} title="该帧字段" />
        </div>
      ) : (
        <p className="empty">没有可用帧</p>
      )}
    </Panel>
  )
}

import { useState } from 'react'
import { CircuitBoard, Cpu, Download, RefreshCw, ScanLine } from 'lucide-react'
import { api, date, fmt, message, saveBlob, type Device, type Joint } from './core'
import { useSingleAccess } from './benchAccess'
import { useStation } from './station'
import { Button, Facts, Panel, Raw, Tag, useFeedback } from './ui'

interface Identity {
  unit: string
  identity: string
  version: string
  release_id: string
  scenario: string
  simulation: boolean
  bus: string | null
  port: string | null
}
interface Status extends Identity {
  issues: string[]
}
interface Diagnostic extends Identity {
  file: string
  result: 'FAIL' | 'MATCH' | 'CAPTURED'
  request: { task: string }
  actual: { servos?: Device[]; chip_ids?: Record<string, string> }
  reason?: string
  raw: unknown[]
  received_at: number
}
const scenarios: Record<string, string> = {
  healthy: '模拟 · 正常回包',
  'no-hat': '模拟 · 未接 HAT',
  'wrong-imu': '模拟 · IMU 不匹配',
  'corrupt-bus': '模拟 · 总线坏包',
}
const source = (s: Identity) => (s.simulation ? scenarios[s.scenario] || '模拟板卡' : '实机 · 只读')

function Result({ record }: { record: Diagnostic }) {
  const { show } = useFeedback()
  const failed = record.result === 'FAIL'
  const ids = record.actual?.chip_ids
  async function download() {
    if (await show('保存完整诊断记录', '包含板卡标识、设备节点和原始回包。请妥善保管。', '保存 JSON')) {
      saveBlob(new Blob([JSON.stringify(record, null, 2)], { type: 'application/json' }), record.file)
    }
  }
  return (
    <div id="board-result" className="border-t border-rule pt-3">
      <div className="actions">
        <Tag tone={failed ? 'bad' : 'good'}>
          {failed ? '读取失败' : record.result === 'MATCH' ? '芯片 ID 相符' : '已采集 · 未验收'}
        </Tag>
        <b>{record.request.task === 'probe' ? 'BMI088' : '舵机反馈 · 候选内存表'}</b>
        <small>
          {source(record)} · {date(record.received_at)}
        </small>
        <Button className="small quiet" icon={Download} onClick={download}>
          导出记录
        </Button>
      </div>
      {record.reason && <p className="mt-2 text-danger">{record.reason}</p>}
      {ids && (
        <Facts
          rows={[
            ['加速度计 0x19', ids['0x19']],
            ['陀螺仪 0x68', ids['0x68']],
          ]}
        />
      )}
      {record.actual?.servos?.map((s) => (
        <div key={s.id} className="actions mt-3">
          <b>ID {s.id}</b>
          <span>固件 {s.firmware}</span>
          <span>型号 {s.model_code}</span>
          <span>位置 {s.candidate_feedback?.tick ?? '—'} tick</span>
          <span>{fmt(s.candidate_feedback?.voltage_v, 1, ' V')}</span>
          <span>{fmt(s.candidate_feedback?.temperature_c, 0, ' °C')}</span>
        </div>
      ))}
      <Raw value={record} title="诊断摘要与原始回包" />
    </div>
  )
}

function checkIds(text: string, ids: number[], joints: Joint[]) {
  if (!text.trim()) return ''
  if (ids.length > joints.length) return `最多读取 ${joints.length} 个舵机`
  if (!/^\d{1,3}(,\s*\d{1,3})*$/.test(text.trim()) || ids.some((id) => id > 253))
    return '请填写 0–253 的整数 ID，多个用逗号分隔'
  if (new Set(ids).size !== ids.length) return '舵机 ID 不能重复'
  if (ids.length > 1 && ids.some((id) => !joints.some((j) => j.id === id)))
    return '多轴读取仅限本机关节表中的 ID'
  return ''
}

export function Board({ blocked }: { blocked: boolean }) {
  const { config } = useStation()
  const [status, setStatus] = useState<Status>()
  const [stamp, setStamp] = useState('')
  const [record, setRecord] = useState<Diagnostic>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [ids, setIds] = useState('')
  const [unique, setUnique] = useState(false)
  const { show } = useFeedback()
  const access = useSingleAccess('boardprepare', status, blocked, ids)
  const locked = blocked || busy
  const parsed = ids.trim() ? ids.split(',').map(Number) : []
  const idError = checkIds(ids, parsed, config.joints)
  const multiple = parsed.length > 1
  const canInspect = parsed.length > 0 && !idError && (!multiple || unique)
  async function perform(task: 'status' | 'probe' | 'inspect') {
    const inspect = task === 'inspect'
    if (inspect && !canInspect) return
    setBusy(true)
    setError('')
    try {
      if (task === 'status') {
        setRecord(undefined)
        setUnique(false)
        setStatus(await api<Status>('boardstatus'))
        setStamp(new Date().toLocaleTimeString('zh-CN', { hour12: false }))
      } else if (status) {
        const args = {
          task,
          expected: status.identity,
          ...(inspect ? { ids: parsed, unique } : {}),
        }
        const confirmation = await access(args, (seconds) =>
          show(
            inspect ? '只读检查板端舵机' : '读取板端 BMI088 身份',
            <>
              <Facts
                rows={[
                  ['来源', source(status)],
                  ['板端标识', status.unit],
                  ['运行版本', status.version + ' · ' + status.release_id.slice(0, 12)],
                  [inspect ? '串口' : 'I²C', inspect ? status.port : status.bus],
                  [inspect ? '只读 ID' : '只读地址', inspect ? args.ids?.join(', ') : '0x19, 0x68'],
                ]}
              />
              <p>
                {status.simulation
                  ? '只读取模拟数据，不访问真实设备。'
                  : '请确认线路、供电、支撑及总线独占。'}
              </p>
              <p>请在 {seconds} 秒内确认。仅授权本次读取，运动保持禁用。</p>
            </>,
            '确认本次读取',
            true,
          ),
        )
        if (!confirmation) return
        setRecord(undefined)
        setRecord(await api<Diagnostic>('boardrun', { ...args, ...confirmation }))
      }
    } catch (e) {
      setStatus(undefined)
      setRecord(undefined)
      setUnique(false)
      setError(message(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Panel
      title="ZERO 3W · 只读诊断"
      icon={CircuitBoard}
      className="board-panel"
      extra={
        <Button
          id="board-status"
          className="small primary"
          icon={RefreshCw}
          disabled={locked}
          onClick={() => perform('status')}
        >
          {status ? '刷新状态' : '读取板端状态'}
        </Button>
      }
    >
      <div className="pad grid gap-3" role="status">
        {error && <div className="notice bad">板端状态未知 · {error}</div>}
        {!status && (
          <p className="muted">读取启动时指定的板端版本和设备节点，不打开总线。仅限逐次确认的只读操作。</p>
        )}
        {status && (
          <>
            <div className="board-read">
              <div className="min-w-0">
                <div className="actions">
                  <Tag tone={status.simulation ? 'warn' : ''}>{source(status)}</Tag>
                  <strong>板端 {status.unit}</strong>
                  <small>状态快照 {stamp} · 未使能</small>
                </div>
                <Facts
                  rows={[
                    ['运行版本', status.version + ' · ' + status.release_id.slice(0, 12)],
                    ['I²C / 串口', (status.bus || '未配置') + ' / ' + (status.port || '未配置')],
                  ]}
                />
                <Raw value={status} title="查看板端状态详情" />
              </div>
              <div className="grid content-start gap-3">
                <div className="actions">
                  <Button
                    id="board-probe"
                    icon={Cpu}
                    disabled={locked || !status.bus}
                    onClick={() => perform('probe')}
                  >
                    读取 BMI088
                  </Button>
                  <input
                    id="board-ids"
                    className="flex-1"
                    aria-label="板端舵机 ID"
                    aria-invalid={!!idError}
                    aria-describedby={idError ? 'board-ids-error' : undefined}
                    value={ids}
                    disabled={locked}
                    placeholder="已知舵机 ID，多个用逗号分隔"
                    onChange={(e) => {
                      setIds(e.target.value)
                      setUnique(false)
                    }}
                  />
                  <Button
                    id="board-inspect"
                    icon={ScanLine}
                    disabled={locked || !status.port || !canInspect}
                    onClick={() => perform('inspect')}
                  >
                    读取舵机
                  </Button>
                </div>
                {idError && <p id="board-ids-error" className="text-danger">{idError}</p>}
                {multiple && !idError && (
                  <label className="check">
                    <input
                      id="board-unique"
                      type="checkbox"
                      checked={unique}
                      disabled={locked}
                      onChange={(e) => setUnique(e.target.checked)}
                    />
                    已逐颗核对唯一 ID 和同步读支持
                  </label>
                )}
                <p className="muted">
                  {status.simulation
                    ? '模拟数据仅供排查流程，不可用于实物标定。'
                    : '只读取指定设备，实物标定需另行采证。'}
                  记录单独保存在 runs/board-diagnostics/。
                </p>
                {status.issues.length > 0 && <p className="notice">{status.issues.join(' · ')}</p>}
              </div>
            </div>
            {record && <Result record={record} />}
          </>
        )}
      </div>
    </Panel>
  )
}

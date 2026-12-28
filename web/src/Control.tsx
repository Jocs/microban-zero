import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  CornerUpLeft,
  CornerUpRight,
  Focus,
  Gamepad2,
  Hand,
  OctagonX,
  Play,
  Radio,
  RotateCcw,
  Zap,
  Activity,
} from 'lucide-react'
import { fmt, states, triple } from './core'
import { sim } from './simulation'
import { useStation } from './station'
import { Button, Facts, Panel, Tag, useFeedback } from './ui'
import { Viewer } from './viewer/Viewer'
import { JointTrend } from './Monitor'
import { useLab } from './lab/context'
import { LiveEvents } from './Logs'

export function ControlTools() {
  const { live, online, owner, frame, openRun, refreshList, setConfig } = useStation()
  const { notify } = useFeedback()
  async function finish() {
    const run = await sim.finish()
    setConfig((c) => ({ ...c, running: false }))
    for (let n = 0; n < 20; n++) {
      const list = await refreshList()
      if (list.some((d) => d.id === run && !d.error)) {
        const archive = await openRun(run)
        if (!archive) return
        if (archive.error) notify('仿真已结束，记录异常 · ' + archive.error, true)
        else notify('仿真已结束，逐帧记录可在日志页查看')
        return
      }
      await new Promise((resolve) => setTimeout(resolve, 100))
    }
    notify('等待归档超时，请在日志页刷新检查证据', true)
  }
  return live ? (
    <Button
      id="finish"
      icon={OctagonX}
      onClick={finish}
      disabled={!online || owner || live.busy || frame?.enabled}
    >
      结束仿真
    </Button>
  ) : (
    <Tag>实机运动未开放</Tag>
  )
}
const pad = [
  ['forward', 'W', '前进', ArrowUp],
  ['left', 'A', '左转', CornerUpLeft],
  ['squat', 'S', '浅蹲', ArrowDown],
  ['right', 'D', '右转', CornerUpRight],
] as const
export function Control() {
  const { config, live, owner, online, frame: f, receipt, failed, held } = useStation()
  const { active } = useLab()
  const { show } = useFeedback()
  const ok = owner && online,
    armed = !!f?.enabled
  const ready = ok && f?.fresh && ['STAND', 'SQUAT', 'WALK', 'STOPPING'].includes(f.state)
  const other = !owner && live?.busy
  const explanation = config.read_only
    ? '只读服务不能启动或操控仿真。'
    : active && !live
      ? '训练台有任务运行。请先停止任务并等待保存完成，再启动实时仿真。'
      : !live
        ? '启动固定基座 MuJoCo 后，先申请控制，再单独使能。MOCK 仅验证动作请求和保护逻辑。'
        : !online
          ? '状态未知，已停止续发动作。'
          : other
            ? '当前只读。等待已有控制方释放或完成停步。'
            : !ok
              ? '取得控制权后仍需单独使能。放弃控制会停步并禁用仿真执行器。'
              : f?.state === 'FAULT'
                ? '故障已锁定，请核对下方首因。'
                : armed
                  ? '仅操控固定基座仿真。MOCK 不提供已验收的行走能力。'
                  : '已接管，等待使能。'
  async function confirm(action: 'disarm' | 'reset') {
    sim.end()
    const disarm = action === 'disarm'
    const yes = await show(
      disarm ? '确认卸力' : '复位故障',
      <p>
        {disarm
          ? '请先确认机身有支撑。当前仅禁用仿真执行器，不推断实机扭矩状态。'
          : '确认反馈已恢复。复位后回到 DISARMED，等待重新使能。'}
      </p>,
      disarm ? '确认仿真卸力' : '确认复位',
      true,
    )
    if (yes) await sim.send(action)
  }
  return (
    <div className="layout control">
      <div className="stack">
        <Viewer />
        <Panel
          title="请求与回执"
          icon={Radio}
          extra={
            <span id="sim-state">
              <Tag tone={(live && !online) || f?.state === 'FAULT' ? 'bad' : armed ? 'good' : ''}>
                {live && !online ? '状态未知' : f?.state || '未启动'}
              </Tag>
            </span>
          }
        >
          <p id="receipt" className={failed ? 'invalid' : ''} role="status">
            {receipt || '尚无操作请求'}
          </p>
          <div id="telemetry">
            <Facts
              rows={[
                ['控制帧', f?.frame],
                ['控制器状态', f && states[f.state]],
                ['本帧请求', f?.req?.mode],
                ['请求速度 · m/s, rad/s', triple(f?.req?.command)],
                ['采纳速度 · m/s, rad/s', triple(f?.velocity)],
                ['仿真执行器', !f || !online ? '未知' : armed ? '启用' : '禁用'],
                ['IMU 年龄', fmt(f?.age, 0, ' ms')],
                ['调度漏周期', f?.dropped],
              ]}
            />
          </div>
        </Panel>
        <JointTrend />
      </div>
      <div className="stack">
        <Panel
          title="控制权"
          icon={Hand}
          extra={
            <span id="owner">
              <Tag tone={ok ? 'good' : ''}>
                {!live ? '未启动' : !online ? '状态未知' : ok ? '本窗口' : other ? '其他控制方' : '未接管'}
              </Tag>
            </span>
          }
        >
          <div className="pad">
            <p id="instructions">{explanation}</p>
            <div className="actions" id="permissions">
              {!live ? (
                <Button
                  id="start"
                  className="primary"
                  icon={Play}
                  onClick={sim.start}
                  disabled={config.read_only || !!active}
                >
                  {config.running ? '查看已有仿真' : '启动仿真'}
                </Button>
              ) : (
                <>
                  {owner ? (
                    <Button id="release" icon={Hand} onClick={sim.release}>
                      放弃控制
                    </Button>
                  ) : (
                    <Button
                      id="claim"
                      className="primary"
                      icon={Hand}
                      onClick={sim.claim}
                      disabled={other || !online || config.read_only}
                    >
                      申请控制
                    </Button>
                  )}
                  {armed ? (
                    <Button id="disarm" icon={Zap} onClick={() => confirm('disarm')} disabled={!ok}>
                      卸力
                    </Button>
                  ) : (
                    <Button
                      id="arm"
                      className="accent"
                      icon={Zap}
                      onClick={() => sim.send('arm')}
                      disabled={!ok || f?.state !== 'DISARMED' || !f.fresh}
                    >
                      使能仿真
                    </Button>
                  )}
                </>
              )}
            </div>
          </div>
        </Panel>
        <Panel title="动作请求" icon={Gamepad2} extra={<Tag>按住生效</Tag>}>
          <div className="pad">
            <div className="control-pad">
              {pad.map(([action, key, title, Icon]) => {
                const end = () => sim.end(action)
                const disabled =
                  !ready ||
                  (action === 'squat' ? ['WALK', 'STOPPING'].includes(f.state) : f.state === 'SQUAT')
                return (
                  <button
                    key={key}
                    className={'pad-key ' + (held === action ? 'pressed' : '')}
                    id={'key-' + action}
                    disabled={disabled}
                    aria-pressed={held === action}
                    onPointerDown={(e) => {
                      if (e.button !== 0 || held) return
                      e.preventDefault()
                      e.currentTarget.setPointerCapture(e.pointerId)
                      sim.begin(action)
                    }}
                    onPointerCancel={end}
                    onPointerUp={end}
                    onLostPointerCapture={end}
                    onContextMenu={(e) => e.preventDefault()}
                  >
                    <Icon size={19} />
                    <span>{title}</span>
                    <kbd>{key}</kbd>
                  </button>
                )
              })}
            </div>
            <div className="actions command-row">
              <Button id="stand" icon={Focus} disabled={!ready} onClick={() => sim.send('stand')}>
                站立
              </Button>
              <Button id="center" icon={RotateCcw} disabled={!ready} onClick={() => sim.send('center')}>
                回中 C
              </Button>
              <Button
                id="stop"
                className="danger"
                icon={OctagonX}
                onClick={sim.stop}
                disabled={!ok || !armed}
              >
                停步
              </Button>
            </div>
            <p className="muted">按住发出请求，松开停步。停步后执行器可能仍启用。</p>
          </div>
        </Panel>
        <Panel title="故障验证" icon={AlertTriangle}>
          <div className="pad">
            <p id="fault-note">
              {live?.fault != null
                ? `首因 ${f?.reason} · 第 ${live.fault} 帧。${f?.fresh ? '供数已恢复，请手动复位。' : '等待恢复供数。'}`
                : '冻结 5 帧 IMU 数据，检查目标抑制、故障锁定和恢复供数。'}
            </p>
            <div className="actions">
              <Button id="freeze" icon={Activity} disabled={!ready} onClick={() => sim.send('freeze')}>
                冻结 IMU
              </Button>
              <Button
                id="reset"
                icon={RotateCcw}
                disabled={!ok || f?.state !== 'FAULT' || !f.fresh}
                onClick={() => confirm('reset')}
              >
                复位故障
              </Button>
            </div>
          </div>
        </Panel>
        <LiveEvents />
      </div>
    </div>
  )
}

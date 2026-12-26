// Each press has a distinct sequence range. A release, stop or later press fences all
// outstanding requests from the old range, even when the browser reorders HTTP traffic.
type Input = { id: number; token: string; csrf: string; action: string; stamp: number; issued: number }
type Hold = Input & { next: number; waiting: boolean; sent: number; timer: number }
let press: Hold | undefined
const clock = () => performance.timeOrigin + performance.now()
function cancel() {
  if (press) clearInterval(press.timer)
  press = undefined
}
function fail(active: Hold, error: string) {
  if (press !== active) return
  cancel()
  self.postMessage({ id: active.id, error })
}
async function renew(active: Hold) {
  if (active !== press) return
  const t = clock()
  if (t - active.stamp >= 60 || (active.waiting && t - active.sent >= 60) || active.next >= 1_000_000) {
    fail(active, '持续输入中断，请重新按下')
    return
  }
  // A held input needs recent evidence from the focused UI. Neither the
  // simulation polling loop nor a previous command response provides it.
  if (active.waiting || active.sent === active.stamp) return
  active.sent = active.stamp
  active.waiting = true
  const seq = active.id * 1_000_000 + active.next++
  try {
    const response = await fetch('/api/command', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-MB-Token': active.csrf },
      // Never give an old input a new timestamp when the main thread has stalled.
      body: JSON.stringify({
        token: active.token,
        seq,
        press: active.id * 1_000_000,
        action: active.action,
        issued: active.issued,
      }),
    })
    if (!response.ok) throw Error((await response.json()).error)
    if (press === active && active.next === 1) self.postMessage({ id: active.id, action: active.action })
  } catch (e) {
    fail(active, e instanceof Error ? e.message : '请求无回执')
  } finally {
    active.waiting = false
    if (press === active && active.stamp > active.sent) renew(active)
  }
}
self.onmessage = ({ data }) => {
  if (data.type === 'cancel') {
    cancel()
    return
  }
  if (data.type === 'sample') {
    if (press && press.id === data.id) {
      if (data.stamp - press.stamp >= 60) {
        fail(press, '持续输入中断，请重新按下')
        return
      }
      press.stamp = data.stamp
      press.issued = data.issued
      // Send at the input edge. A second timer would add latency after a short UI pause.
      renew(press)
    }
    return
  }
  if (data.type === 'begin') {
    cancel()
    const current: Hold = { ...data, next: 0, waiting: false, sent: 0, timer: 0 }
    press = current
    current.timer = self.setInterval(() => renew(current), 15)
    renew(current)
  }
}

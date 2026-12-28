// Opt-in foreground observation on an isolated console. No production run IDs,
// no camera feed, no device access. Run after make console-build and lab-setup.
import { chromium } from '@playwright/test'
import { spawn, execFileSync } from 'node:child_process'
import { createInterface } from 'node:readline'
import { once } from 'node:events'
import { mkdirSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { resolve } from 'node:path'

const root = fileURLToPath(new URL('../../', import.meta.url))
const out = resolve(root, 'runs/lab-validation')
mkdirSync(out, { recursive: true })
const seconds = Number(process.argv[2] || 600)
if (!Number.isInteger(seconds) || seconds < 10 || seconds > 600) throw Error('duration must be 10–600 s')
// The long observation uses one serial environment so the finite budget
// lasts the whole 10 minutes. Short measurements exercise the normal 8/4 setup.
const envs = seconds > 120 ? 1 : 8
const workers = seconds > 120 ? 0 : 4
const service = spawn(resolve(root, '.venv/bin/python'), ['-u', 'web/e2e/serve.py', 'empty'], {
  cwd: root,
  env: { ...process.env, PYTHONPATH: resolve(root, 'src') + ':' + root },
})
service.stderr.pipe(process.stderr)
const lines = createInterface({ input: service.stdout })
let browser
const report = { seconds, envs, workers, resources: [], errors: [] }
function save() {
  writeFileSync(resolve(out, 'foreground-' + seconds + '.json'), JSON.stringify(report, null, 2))
}
function memory(browserIds) {
  const rows = execFileSync('ps', ['-axo', 'pid=,ppid=,rss='], { encoding: 'utf8' })
    .trim()
    .split('\n')
    .map((line) => line.trim().split(/\s+/).map(Number))
  const job = new Set([service.pid])
  for (let level = 0; level < 4; level++) for (const [pid, ppid] of rows) if (job.has(ppid)) job.add(pid)
  const rss = (set) => rows.filter(([pid]) => set.has(pid)).reduce((total, row) => total + row[2], 0) / 1024
  return { jobMiB: rss(job), browserMiB: rss(new Set(browserIds)) }
}
try {
  const [url] = await once(lines, 'line')
  if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(url)) throw Error('unexpected console address')
  browser = await chromium.launch({
    channel: process.env.MB_HEADLESS_CHROMIUM ? undefined : 'chrome',
    headless: true,
    args: ['--disable-background-networking', '--enable-unsafe-swiftshader'],
  })
  report.version = browser.version()
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN' })
  const inspector = await page.context().newCDPSession(page)
  const browserSession = await browser.newBrowserCDPSession()
  await inspector.send('Performance.enable')
  page.on('pageerror', (e) => report.errors.push(String(e)))
  page.on('request', (r) => {
    if (!r.url().startsWith(url + '/') && !r.url().startsWith('blob:'))
      report.errors.push('unexpected external request')
  })
  const button = (name) => page.getByRole('button', { name, exact: true })
  await page.goto(url + '/#lab')
  await page.locator('#lab-budget').click()
  await page.getByRole('option', { name: /长实验/ }).click()
  await page.getByLabel('并行环境数').fill(String(envs))
  await page.getByText('高级设置', { exact: true }).click()
  await page.getByLabel('工作进程', { exact: true }).fill(String(workers))
  await page.getByLabel('保存间隔（轮）', { exact: true }).fill(envs === 1 ? '500' : '50')
  await button('开始训练').click()
  await page.locator('#confirm').click()
  await page.locator('canvas[data-sample-seq]').waitFor({ timeout: 30000 })
  await page.waitForTimeout(2200)
  await page.evaluate(() => {
    const canvas = document.querySelector('canvas[data-sample-seq]')
    const stamp = document.querySelector('.live-stamp')
    if (document.hidden) throw Error('observation requires foreground')
    const start = performance.now()
    let seq = 0,
      received = 0,
      previous = start
    const draws = [],
      gaps = [],
      messages = []
    window.observing = true
    function check(now) {
      if (!window.observing) return
      const elapsed = performance.now() - start
      if (document.hidden || !canvas.isConnected) throw Error('observer lost foreground or canvas')
      const n = +canvas.dataset.sampleSeq
      if (n > seq && stamp.dataset.state === '实时采样') {
        draws.push([elapsed, n, performance.now() - Number(canvas.dataset.sampleTime)])
        seq = n
      }
      const latest = +stamp.dataset.seq
      if (latest > received) {
        messages.push([elapsed, latest])
        received = latest
      }
      if (now > previous) gaps.push([elapsed, now - previous])
      previous = now
      requestAnimationFrame(check)
    }
    requestAnimationFrame(check)
    window.measure = (a, b) => {
      const slice = (data) => data.filter(([t]) => t >= a * 1000 && t < b * 1000)
      const stats = (data) => {
        const sorted = data.sort((a, b) => a - b)
        return {
          p50: sorted[Math.floor(data.length * 0.5)],
          p95: sorted[Math.ceil(data.length * 0.95) - 1],
          max: sorted.at(-1),
        }
      }
      const visible = slice(draws)
      return {
        start: a,
        stop: b,
        renderer: canvas.dataset.renderer,
        frames: visible.length,
        hz: visible.length / (b - a),
        ageMs: stats(visible.map((r) => r[2])),
        paintIntervalMs: stats(slice(gaps).map((r) => r[1])),
        receivedHz: slice(messages).length / (b - a),
        seq: seq,
        elapsed: (performance.now() - start) / 1000,
        trainingSamples: Number(document.querySelector('progress')?.value),
        mode: stamp.dataset.state,
      }
    }
  })
  const t = Date.now()
  for (let s = 0; s <= seconds; s += Math.min(30, seconds - s || 30)) {
    if (s) await page.waitForTimeout(Math.max(0, t + 1000 * s - Date.now()))
    const { metrics } = await inspector.send('Performance.getMetrics')
    const cpu = Object.fromEntries(metrics.map((r) => [r.name, r.value]))
    const { processInfo } = await browserSession.send('SystemInfo.getProcessInfo')
    const mem = memory(processInfo.map((row) => row.id))
    const row = {
      time: s,
      ...mem,
      heapMiB: cpu.JSHeapUsedSize / 2 ** 20,
      nodes: cpu.Nodes,
      documents: cpu.Documents,
    }
    if (s) row.display = await page.evaluate((s) => window.measure(Math.max(0, s - 30), s), s)
    if (s === 60) report.firstMinute = await page.evaluate(() => window.measure(0, 60))
    if (s === seconds) report.whole = await page.evaluate((s) => window.measure(0, s), s)
    if (s === 60 || s === seconds)
      await page.screenshot({
        path: resolve(out, 'foreground-' + seconds + (s === seconds ? '' : '-first-minute') + '.png'),
      })
    report.resources.push(row)
    console.log(JSON.stringify(row))
    save()
  }
  await page.evaluate(() => {
    window.observing = false
  })
  await button('停止并保存').click()
  await page.locator('#confirm').click()
  await button('回放对比与结果').waitFor({ timeout: 25000 })
  report.stopped = true
  const latest = report.resources.at(-1).display
  if (latest.mode !== '实时采样' || latest.trainingSamples <= 0) report.errors.push('no live training at end')

  const result = report.firstMinute || report.whole
  report.targetMet = result.hz >= 8 && result.ageMs.p95 < 500 && !report.errors.length
  console.log(JSON.stringify({ first: result, ok: report.targetMet }))
  if (!report.targetMet) process.exitCode = 1
} finally {
  save()
  await browser?.close()
  if (service.exitCode === null) {
    const closed = once(service, 'exit')
    service.kill('SIGTERM')
    await closed
  }
}

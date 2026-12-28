// Record a real experiment from make console without opening a user's run history.
// The temporary launcher shares the built code and immutable assets only.
import { chromium, expect } from '@playwright/test'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdtempSync, mkdirSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { resolve } from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../../', import.meta.url))
const output = resolve(root, process.env.MB_LAB_OUTPUT || 'runs/lab-validation')
mkdirSync(output, { recursive: true })
const directory = mkdtempSync(resolve(tmpdir(), 'mb-lab-walkthrough-'))
for (const name of ['.venv', 'Makefile', 'mb', 'src', 'training', 'web']) {
  symlinkSync(resolve(root, name), resolve(directory, name))
}
const service = spawn('make', ['console', 'ARGS=--port 0'], { cwd: directory, detached: true })
service.stderr.pipe(process.stderr)
const lines = createInterface({ input: service.stdout })
let browser, context, page
const started = Date.now()
const errors = []
const log = (text) => console.log(((Date.now() - started) / 1000).toFixed(1) + ' s', text)
const save = (name, object) => writeFileSync(resolve(output, name + '.json'), JSON.stringify(object, null, 2))
try {
  let url = ''
  for await (const line of lines) {
    const link = line.match(/http:\/\/127\.0\.0\.1:\d+\//)
    if (link) {
      url = link[0]
      break
    }
  }
  if (!url) throw Error('make console exited before printing the loopback address')
  log('make console ' + url)
  browser = await chromium.launch({
    channel: process.env.MB_HEADLESS_CHROMIUM ? undefined : 'chrome',
    headless: true,
    args: ['--disable-background-networking', '--enable-unsafe-swiftshader'],
  })
  const size = { width: 1440, height: 900 }
  context = await browser.newContext({
    viewport: size,
    locale: 'zh-CN',
    recordVideo: { dir: directory, size },
  })
  page = await context.newPage()
  const button = (name) => page.getByRole('button', { name, exact: true })
  const click = async (name) => {
    await button(name).click()
    log(name)
  }
  const confirm = async () => {
    await page.locator('#confirm').click()
  }
  const wait = (ms) => page.waitForTimeout(ms)
  const screenshot = async (name, count = 1) => {
    await expect(page.locator('.lab .rig[data-renderer=cad]')).toHaveCount(count)
    await page.mouse.move(20, 180)
    await wait(1000)
    await page.screenshot({ path: resolve(output, name + '.png') })
    log('CAD ' + name)
  }
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('request', (r) => {
    if (!r.url().startsWith(new URL(url).origin + '/') && !r.url().startsWith('blob:'))
      errors.push('external request')
    if (/\/api\/(command|bench|benchprepare|sign|edit|profile|units)$/.test(r.url()))
      errors.push('unexpected control or profile access')
  })
  await page.goto(url)
  await expect(page.locator('[data-page="overview"]')).toBeVisible()
  await page.locator('nav a[href="#lab"]').click()
  await screenshot('lab-home')
  await click('打开浅蹲示例')
  await expect(page.getByTestId('cursor')).toContainText('75 / 150')
  await expect(page.locator('.axis-tools h2')).toContainText('右膝 · ID 24')
  await page.getByLabel('关键帧 0', { exact: true }).click()
  await click('播放参考动作')
  await expect(button('播放参考动作')).toBeVisible({ timeout: 6000 })
  const key = page.getByLabel('关键帧 85', { exact: true })
  const box = await key.boundingBox()
  const rail = await page.locator('.lab-rail').boundingBox()
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  await page.mouse.down()
  await page.mouse.move(rail.x + (95 * rail.width) / 150, box.y + box.height / 2, { steps: 24 })
  await page.mouse.up()
  await expect(page.getByLabel('关键帧 95', { exact: true })).toBeVisible()
  await page.getByLabel('动作名称').fill('浅蹲与起身 · 停留 0.6 秒')
  await click('保存新版本')
  await expect(page.getByText('已保存 · v1')).toBeVisible()
  await page.locator('.lab-rail').press('Shift+ArrowLeft')
  await page.locator('.lab-rail').press('Shift+ArrowLeft')
  await expect(page.getByTestId('cursor')).toContainText('75 / 150')
  await screenshot('lab-editor')
  await click('物理试跑')
  await wait(680)
  const trial = page.waitForResponse((r) => r.url().endsWith('/api/labreport'))
  await confirm()
  await expect(page.locator('.lab-facts')).toContainText('0.39722 rad', { timeout: 15000 })
  const baseline = await (await trial).json()
  expect(baseline.episodes.map((e) => e.states)).toEqual([151, 151])
  save('trial-browser', baseline)
  await screenshot('lab-trial')
  await click('训练此动作')
  await click('开始训练')
  await expect(page.locator('#modal')).toContainText('98,304 个样本')
  await wait(1150)
  await confirm()
  await expect(page.locator('.live-stamp')).toHaveAttribute('data-state', '实时采样', { timeout: 25000 })
  await expect(page.locator('.lab table')).toBeVisible({ timeout: 20000 })
  await screenshot('lab-training')
  await page.getByLabel('采样环境').selectOption('1')
  await wait(1300)
  await click('策略评估')
  await expect(page.locator('.stage-source')).toContainText('关闭探索')
  await wait(2100)
  await page.locator('#lab-play').click()
  await screenshot('lab-evaluation')
  await page.locator('#lab-play').click()
  await wait(1300)
  await click('实时采样')
  const terms = page.getByLabel('查看分项曲线')
  await terms.evaluate((node) => node.scrollIntoView({ behavior: 'smooth', block: 'center' }))
  await wait(1400)
  await terms.selectOption('track')
  await wait(2000)
  await page.getByLabel('10 点均值').check()
  await wait(1400)
  await terms.selectOption('weight_delta')
  await wait(1600)
  await terms.selectOption('slip')
  await wait(1300)
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'smooth' }))
  await wait(1000)
  await click('暂停训练')
  await expect(button('继续训练')).toBeEnabled({ timeout: 15000 })
  await wait(900)
  await click('继续训练')
  await expect(button('暂停训练')).toBeEnabled({ timeout: 10000 })
  await wait(900)
  await click('策略评估')
  await expect(page.locator('.stage-source')).toContainText('关闭探索')
  await wait(3000)
  await click('实时采样')
  await button('回放对比与结果').waitFor({ timeout: 100000 })
  await page
    .locator('.lab table')
    .evaluate((node) => node.scrollIntoView({ behavior: 'smooth', block: 'center' }))
  await wait(1900)
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'smooth' }))
  await wait(900)
  const report = page.waitForResponse((r) => r.url().endsWith('/api/labreport'))
  await click('回放对比与结果')
  const experiment = await (await report).json()
  expect(experiment.state).toBe('completed')
  expect(experiment.manifest.clip.sha256).toBe(baseline.manifest.clip.sha256)
  expect(experiment.weights_updated).toBe(true)
  expect(experiment.total_samples).toBe(98304)
  expect(experiment.evaluated.at(-1)).toBe(512)
  expect(experiment.release_eligible).toBe(false)
  save('track-browser', experiment)
  log('Final evaluation ' + JSON.stringify(experiment.evaluation))
  await click('对比无修正版本')
  await expect(page.locator('.lab-screens .rig[data-renderer=cad]')).toHaveCount(2)
  await wait(900)
  await page.locator('#lab-play').click()
  await wait(4000)
  const scrub = page.locator('.lab-rail')
  const r = await scrub.boundingBox()
  await scrub.click({ position: { x: (r.width * 75) / 175, y: 12 } })
  await expect(page.getByTestId('cursor')).toContainText('75 / 175')
  await click('B 组')
  await screenshot('lab-replay', 2)
  await click('下一帧')
  await wait(400)
  await click('上一帧')
  await page.locator('.lab-summary').first().scrollIntoViewIfNeeded()
  await wait(2200)
  await page.evaluate(() => window.scrollTo(0, 0))
  await wait(900)
  expect(errors).toEqual([])
  log('PASS ' + browser.version())
} finally {
  if (page && errors.length) console.error(errors)
  const video = page?.video()
  await context?.close()
  if (video) await video.saveAs(resolve(output, 'lab-browser.webm'))
  await browser?.close()
  if (service.exitCode === null) {
    const exit = once(service, 'exit')
    process.kill(-service.pid, 'SIGTERM')
    await exit
  }
  rmSync(directory, { recursive: true, force: true })
}

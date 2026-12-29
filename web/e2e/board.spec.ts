import { expect } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { test } from './fixture'

test('无 HAT 也能查看板端状态，取消确认不会请求设备', async ({ page, boot }) => {
  const calls: string[] = []
  page.on('request', (r) => {
    if (r.url().endsWith('/api/boardrun')) calls.push(r.postDataJSON().task)
  })
  await boot('no-hat', 'bench')
  await page.locator('#board-status').click()
  await expect(page.locator('.board-panel')).toContainText('未接 HAT')
  await page.locator('#board-probe').click()
  await expect(page.locator('#modal')).toContainText('zero-01')
  await expect(page.locator('#modal')).toContainText('/dev/i2c-3')
  await page.locator('#cancel').click()
  await expect(page.locator('#board-probe')).toBeEnabled()
  expect(calls).toEqual([])
  await page.locator('#board-probe').click()
  await page.locator('#confirm').click()
  await expect(page.locator('#board-result')).toContainText('读取失败')
  expect(calls).toEqual(['probe'])
  for (const width of [1024, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 840 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
  }
})

test('模拟板端只读检查，完整记录导出与连接中断', async ({ page, boot }) => {
  await boot('board', 'bench')
  await page.locator('#board-status').click()
  await page.locator('#board-probe').click()
  await page.locator('#confirm').click()
  await expect(page.locator('#board-result')).toContainText('芯片 ID 相符')
  for (const [ids, reason] of [
    ['254', '0–253'],
    ['15,', '0–253'],
    ['15,015', '不能重复'],
    ['15,253', '本机关节表'],
    [Array.from({ length: 20 }, (_, i) => i).join(','), '最多读取'],
  ]) {
    await page.locator('#board-ids').fill(ids)
    await expect(page.locator('#board-ids-error')).toContainText(reason)
    await expect(page.locator('#board-inspect')).toBeDisabled()
    await expect(page.locator('#board-result')).toContainText('芯片 ID 相符')
  }
  await page.locator('#board-ids').fill('15,16')
  await expect(page.locator('#board-inspect')).toBeDisabled()
  await page.locator('#board-unique').check()
  await page.locator('#board-inspect').click()
  await expect(page.locator('#modal')).toContainText('15, 16')
  await expect(page.locator('#modal')).toContainText('/dev/ttyS2')
  await page.locator('#confirm').click()
  const result = page.locator('#board-result')
  await expect(result).toContainText('已采集 · 未验收')
  await expect(result).toContainText('ID 16')
  await result.getByRole('button', { name: '导出记录' }).click()
  const download = page.waitForEvent('download')
  await page.locator('#confirm').click()
  const data = JSON.parse(await readFile(await (await download).path(), 'utf-8'))
  expect(data.simulation).toBe(true)
  expect(data.motion_enabled).toBe(false)
  expect(data.raw.length).toBeGreaterThan(0)
  expect(data.ticket).toBeUndefined()
  await page.route('**/api/boardstatus', (route) =>
    route.fulfill({ status: 400, json: { error: '模拟连接中断' } }),
  )
  await page.locator('#board-status').click()
  await expect(page.locator('.board-panel')).toContainText('状态未知')
  await expect(result).toHaveCount(0)
  await expect(page.locator('#board-probe')).toHaveCount(0)
})

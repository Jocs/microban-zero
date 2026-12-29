import { test as base, expect, type Page } from '@playwright/test'
import { createInterface } from 'node:readline'
import { once } from 'node:events'
import { spawn } from 'node:child_process'
import { resolve } from 'node:path'

type Mode =
  | 'board'
  | 'no-hat'
  | 'lab'
  | 'bench'
  | 'no_torch'
  | 'empty'
  | 'records'
  | 'readonly'
  | 'shadow'
  | 'truncated'
export const test = base.extend<{ boot: (mode?: Mode, page?: string) => Promise<string> }>({
  boot: async ({ page, context }, use) => {
    const errors: string[] = []
    const external: string[] = []
    const requests: string[] = []
    context.on('request', (r) => {
      if (!r.url().startsWith('http://127.0.0.1:') && !r.url().startsWith('blob:')) external.push(r.url())
      if (r.url().endsWith('/api/command')) requests.push(r.postDataJSON().action)
    })
    page.on('pageerror', (e) => errors.push(e.message))
    const processes: ReturnType<typeof spawn>[] = []
    try {
      await use(async (mode = 'empty', route = 'overview') => {
        const child = spawn('../.venv/bin/python', ['-u', 'e2e/serve.py', mode], {
          env: { ...process.env, PYTHONPATH: resolve('../src') + ':' + resolve('..') },
        })
        processes.push(child)
        child.stderr.on('data', (buf) => process.stderr.write(buf))
        for await (const line of createInterface({ input: child.stdout })) {
          if (!line.startsWith('http://')) continue
          await page.goto(line + '/#' + route)
          await expect(page.locator('h1')).toBeVisible()
          return line
        }
        throw Error('Console did not start')
      })
    } finally {
      await page.close()
      for (const p of processes)
        if (p.exitCode === null) {
          const exit = once(p, 'exit')
          p.kill('SIGTERM')
          await exit
        }
      expect(errors).toEqual([])
      expect(external).toEqual([])
      if (!test.info().title.includes('仿真操控')) expect(requests).toEqual([])
    }
  },
})
export async function nav(page: Page, name: string) {
  await page.locator('nav a[href="#' + name + '"]').click()
  await expect(page.locator('[data-page="' + name + '"]')).toBeVisible()
}
export async function choose(page: Page, id: string, name: string | RegExp) {
  const control = page.locator('#' + id)
  await control.click()
  await expect(control).toHaveAttribute('aria-expanded', 'true')
  await page.getByRole('option', { name }).first().click()
  await expect(control).toHaveAttribute('aria-expanded', 'false')
}

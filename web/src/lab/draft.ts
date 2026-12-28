import { useEffect, useRef, useState } from 'react'
import { api, message } from '../core'
import { useFeedback } from '../ui'
import { clipId, type Clip, type Stored } from './types'

type Document = {
  base?: Stored
  clip: Clip
  serial: number
  undo: Clip[]
  redo: Clip[]
  dirty: boolean
  state: string
  error?: string
}
const savedState = (s?: Stored) =>
  !s ? '未保存' : s.draft ? '草稿已保存' : s.id === 'sample' ? '只读示例' : '已保存 · v' + s.version

// Keep the editor's buffer above route changes. A late draft response can update
// a revision token, but must never replace edits made while it was in flight.
export function useDraft() {
  const [doc, set] = useState<Document>()
  const current = useRef<Document | undefined>(undefined)
  const serial = useRef(0)
  const writing = useRef<Promise<Stored | undefined> | null>(null)
  const publishing = useRef(false)
  const { show } = useFeedback()
  const merge = (fields: Partial<Document>) => {
    current.current = { ...current.current, ...fields } as Document
    set(current.current)
  }
  async function open(base: Stored | undefined, clip?: Clip) {
    if (
      current.current?.dirty &&
      !(await show(
        '离开正在编辑的动作',
        '未写入的修改会丢失。可先关闭此窗口并另存。',
        '放弃未保存修改',
        true,
      ))
    )
      return false
    if (!base && !clip) {
      current.current = undefined
      set(undefined)
      return true
    }
    merge({
      base,
      clip: clip ?? base!.clip,
      serial: ++serial.current,
      undo: [],
      redo: [],
      dirty: !!clip,
      state: clip ? '未保存' : savedState(base),
      error: undefined,
    })
    return true
  }
  function change(clip: Clip, coalesce = false) {
    const d = current.current!
    merge({
      clip,
      undo: coalesce ? d.undo : [...d.undo.slice(-79), d.clip],
      redo: [],
      dirty: true,
      state: '未保存',
      error: undefined,
    })
  }
  function undo(reverse = false) {
    const d = current.current!
    const src = reverse ? d.redo : d.undo
    if (!src.length) return
    merge({
      clip: src.at(-1)!,
      undo: reverse ? [...d.undo, d.clip] : src.slice(0, -1),
      redo: reverse ? src.slice(0, -1) : [...d.redo, d.clip],
      dirty: true,
      state: '未保存',
      error: undefined,
    })
  }
  async function save(draft = false, asNew = false): Promise<Stored | undefined> {
    const requested = current.current
    if (!requested) return
    if (writing.current) {
      if (!draft && publishing.current) return writing.current
      await writing.current
      const active = current.current
      if (active?.serial !== requested.serial || (active.dirty && active.clip !== requested.clip)) return
      if (draft && (!active.dirty || active.state !== '未保存')) return
      return save(draft, asNew)
    }
    const d = requested
    const base = d.base
    const fresh = asNew || base?.id === 'sample' || !base
    const parent = base?.version ? clipId(base) : base?.parent
    const params = {
      clip: d.clip,
      id: fresh ? undefined : base.id,
      expected: fresh ? undefined : base.expected,
      draft,
      parent,
    }
    merge({ state: '保存中', error: undefined })
    publishing.current = !draft
    writing.current = api<Stored>('labsave', params)
      .then((row) => {
        const latest = current.current
        if (latest?.serial !== d.serial) return
        if (latest.clip === d.clip) merge({ base: row, clip: row.clip, state: savedState(row), dirty: false })
        else merge({ base: row, state: '未保存' })
        return row
      })
      .catch((e) => {
        const error = message(e)
        if (current.current?.serial === d.serial)
          merge({ error, state: error.includes('冲突') ? '版本冲突' : '保存失败' })
        return undefined
      })
      .finally(() => {
        writing.current = null
        publishing.current = false
      })
    return writing.current
  }
  useEffect(() => {
    if (!doc?.dirty || doc.state !== '未保存' || doc.base?.unseen_draft) return
    const timer = setTimeout(() => void save(true), 1000)
    return () => clearTimeout(timer)
  }, [doc])
  useEffect(() => {
    if (!doc?.dirty) return
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [doc?.dirty])
  return { doc, open, change, undo, save }
}

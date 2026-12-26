import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { X, type LucideIcon } from 'lucide-react'
import { label, message, type Joint } from './core'
import { Dropdown } from './Dropdown'

interface Prompt {
  title: string
  content: ReactNode
  action?: string
  danger: boolean
  resolve: (yes: boolean) => void
}
interface Feedback {
  show: (title: string, content: ReactNode, action?: string, danger?: boolean) => Promise<boolean>
  notify: (text: string, error?: boolean) => void
  close: () => void
}
const Context = createContext<Feedback | null>(null)
export const useFeedback = () => useContext(Context)!
export function FeedbackProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<{ text: string; error: boolean }>()
  const [prompt, setPrompt] = useState<Prompt>()
  const dialog = useRef<HTMLDialogElement>(null)
  const timer = useRef<number>(0)
  const notify = useCallback((text: string, error = false) => {
    setToast({ text, error })
    clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setToast(undefined), error ? 7000 : 2800)
  }, [])
  const show = useCallback(
    (title: string, content: ReactNode, action?: string, danger = false) =>
      new Promise<boolean>((resolve) => {
        setPrompt({ title, content, action, danger, resolve })
      }),
    [],
  )
  const close = () => dialog.current?.close('cancel')
  useEffect(() => {
    if (!prompt) return
    dialog.current!.returnValue = ''
    dialog.current!.showModal()
    dialog.current!.querySelector('#modal-body')!.scrollTop = 0
  }, [prompt])
  return (
    <Context.Provider value={{ show, notify, close }}>
      {children}
      <dialog
        ref={dialog}
        id="modal"
        aria-labelledby="modal-title"
        onClose={(e) => {
          prompt?.resolve(e.currentTarget.returnValue === 'ok')
          setPrompt(undefined)
        }}
      >
        <div className="panel-head">
          <h2 id="modal-title">{prompt?.title}</h2>
          <button className="quiet square" id="dismiss" onClick={close} aria-label="关闭">
            <X size={18} />
          </button>
        </div>
        <div id="modal-body">{prompt?.content}</div>
        {prompt?.action && (
          <div id="modal-actions" className="bar">
            <button id="cancel" onClick={close}>
              取消
            </button>
            <button
              id="confirm"
              className={prompt.danger ? 'danger' : 'primary'}
              onClick={() => dialog.current?.close('ok')}
            >
              {prompt.action}
            </button>
          </div>
        )}
      </dialog>
      {toast && (
        <div role="status" id="toast" className={toast.error ? 'error' : ''}>
          {toast.text}
        </div>
      )}
    </Context.Provider>
  )
}

type ButtonProps = Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, 'onClick'> & {
  icon?: LucideIcon
  onClick?: () => unknown
}
export function Button({ icon: Icon, children, onClick, disabled, ...attrs }: ButtonProps) {
  const [pending, setPending] = useState(false)
  const { notify } = useFeedback()
  const perform = async () => {
    try {
      const work = onClick?.()
      if (work instanceof Promise) {
        setPending(true)
        await work
      }
    } catch (err) {
      notify(message(err), true)
    } finally {
      setPending(false)
    }
  }
  return (
    <button
      type="button"
      {...attrs}
      onClick={perform}
      disabled={pending || disabled}
      aria-busy={pending || undefined}
    >
      {Icon && <Icon size={18} aria-hidden />}
      {children}
    </button>
  )
}
export function Panel({
  title,
  icon: Icon,
  extra,
  className = '',
  children,
}: {
  title: string
  icon: LucideIcon
  extra?: ReactNode
  className?: string
  children: ReactNode
}) {
  return (
    <section className={'panel ' + className}>
      <div className="panel-head">
        <h2>
          <Icon size={20} aria-hidden />
          {title}
        </h2>
        {extra}
      </div>
      {children}
    </section>
  )
}
export function Tag({ children, tone = '' }: { children: ReactNode; tone?: string }) {
  return <span className={'tag ' + tone}>{children}</span>
}
export function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="facts">
      {rows.map(([k, v]) => (
        <div key={k}>
          <dt>{k}</dt>
          <dd>{v ?? '—'}</dd>
        </div>
      ))}
    </dl>
  )
}
export function Raw({
  value,
  title = '原始详情',
  open = false,
}: {
  value: unknown
  title?: string
  open?: boolean
}) {
  return (
    <details open={open}>
      <summary>{title}</summary>
      <pre>{JSON.stringify(value, null, 2)}</pre>
    </details>
  )
}
export function JointSelect({
  joints,
  index,
  select,
  bench = false,
}: {
  joints: Joint[]
  index: number
  select: (i: number) => void
  bench?: boolean
}) {
  return (
    <Dropdown
      id={bench ? 'axis' : 'joint-select'}
      label={bench ? '标定关节' : '查看关节'}
      value={index}
      onChange={select}
      options={joints.map((j, i) => ({ value: i, label: label(j), hint: 'ID ' + j.id }))}
    />
  )
}

import { useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown, type LucideIcon } from 'lucide-react'

type Option<T> = { value: T; label: string; hint?: string; description?: string }
type Props<T> = {
  id: string
  label: string
  value: T
  options: Option<T>[]
  onChange: (value: T) => void
  placeholder?: string
  icon?: LucideIcon
  input?: { maxLength: number; onChange: (text: string) => void }
}

// The panels clip their contents and the expanded viewer is fixed. Keep the popup
// in viewport coordinates, clear of the sticky status bar and its stop button.
function position(anchor: HTMLElement, list: HTMLElement) {
  const rect = anchor.getBoundingClientRect()
  const view = window.visualViewport
  const x = view?.offsetLeft ?? 0
  const y = view?.offsetTop ?? 0
  const width = view?.width ?? document.documentElement.clientWidth
  const height = view?.height ?? window.innerHeight
  const header = anchor.closest('.expanded')
    ? 0
    : (document.querySelector('header')?.getBoundingClientRect().bottom ?? 0)
  const edge = 10,
    gap = 6
  const top = Math.max(y, header) + edge
  const bottom = y + height - edge
  if (rect.bottom <= top || rect.top >= bottom || rect.right <= x || rect.left >= x + width) return false
  list.style.minWidth = Math.min(rect.width, width - 2 * edge) + 'px'
  list.style.maxWidth = width - 2 * edge + 'px'
  const above = rect.top - top - gap
  const below = bottom - rect.bottom - gap
  const limit = 334
  const border = 2 * list.clientTop
  const up = below < Math.min(limit, list.scrollHeight + border) && above > below
  const room = Math.min(limit, up ? above : below)
  if (room < 35) return false
  // Stop at a full row, including when a record has a second line or wraps.
  let fit = 0
  for (const row of list.children as HTMLCollectionOf<HTMLElement>) {
    const height = row.offsetTop + row.offsetHeight + 4 + border
    if (height > room) break
    fit = height
  }
  list.style.maxHeight = (fit || room) + 'px'
  const left = Math.min(rect.left, x + width - edge - list.offsetWidth)
  list.style.left = Math.max(x + edge, left) + 'px'
  list.style.top = (up ? rect.top - gap - list.offsetHeight : rect.bottom + gap) + 'px'
  return true
}

function revealCursor(list: HTMLElement) {
  const item = list.querySelector<HTMLElement>('[data-highlight]')
  if (!item) return
  const start = item.offsetTop - 4
  const end = item.offsetTop + item.offsetHeight + 4
  if (start < list.scrollTop) list.scrollTop = start
  else if (end > list.scrollTop + list.clientHeight) list.scrollTop = end - list.clientHeight
}

export function Dropdown<T extends string | number>({
  id,
  label,
  value,
  options,
  onChange,
  placeholder,
  icon: Icon,
  input,
}: Props<T>) {
  const trigger = useRef<HTMLInputElement | HTMLButtonElement | null>(null)
  const list = useRef<HTMLDivElement>(null)
  const search = useRef({ text: '', at: 0 })
  const [filter, setFilter] = useState('')
  const [cursor, setCursor] = useState<number | null>(null)
  const open = cursor !== null
  const selected = options.findIndex((o) => o.value === value)
  const option = options[selected]
  const items = filter ? options.filter((o) => o.label.toLowerCase().includes(filter)) : options
  const listId = id + '-listbox'
  const active = cursor !== null && items[cursor] ? listId + '-' + cursor : undefined

  function close() {
    setCursor(null)
    setFilter('')
    search.current.text = ''
  }
  function show() {
    setFilter('')
    setCursor(selected < 0 && !input ? 0 : selected)
  }
  function choose(item: Option<T>) {
    close()
    trigger.current?.focus({ preventScroll: true })
    if (item.value !== value) onChange(item.value)
  }

  useLayoutEffect(() => {
    if (!open) return
    const anchor = trigger.current!,
      menu = list.current!
    let height = 0
    const update = () => {
      if (!position(anchor, menu)) return close()
      if (menu.clientHeight !== height) {
        height = menu.clientHeight
        revealCursor(menu)
      }
    }
    const outside = (event: PointerEvent) => {
      if (!menu.contains(event.target as Node) && !anchor.contains(event.target as Node)) close()
    }
    const scroll = (event: Event) => {
      if (event.target !== menu) update()
    }
    // Tab focus can land behind the sticky header after scrolling a long form.
    if (!position(anchor, menu)) {
      anchor.scrollIntoView({ block: 'center' })
      update()
    }
    const resize = new ResizeObserver(update)
    resize.observe(anchor)
    resize.observe(menu)
    // Loading and fault banners can shift the trigger without resizing it.
    resize.observe(document.body)
    const listeners = new AbortController()
    const signal = listeners.signal
    document.addEventListener('pointerdown', outside, { capture: true, signal })
    window.addEventListener('scroll', scroll, { capture: true, signal })
    window.addEventListener('resize', update, { signal })
    window.addEventListener('blur', close, { signal })
    window.visualViewport?.addEventListener('resize', update, { signal })
    window.visualViewport?.addEventListener('scroll', update, { signal })
    return () => {
      listeners.abort()
      resize.disconnect()
    }
  }, [open, items.length])

  useLayoutEffect(() => {
    if (active && list.current) revealCursor(list.current)
  }, [active])

  function keyDown(event: KeyboardEvent) {
    if (event.nativeEvent.isComposing || event.ctrlKey || event.metaKey) return
    const { key } = event
    if (key === 'Tab') {
      close()
      return
    }
    if (key === 'Escape' && open) close()
    else if (key === 'ArrowDown' || key === 'ArrowUp') {
      if (!open) show()
      else if (items.length)
        setCursor(Math.max(0, Math.min(items.length - 1, cursor + (key === 'ArrowDown' ? 1 : -1))))
    } else if (!input && (key === 'Home' || key === 'End')) {
      setCursor(key === 'Home' ? 0 : items.length - 1)
    } else if (key === 'Enter' || (!input && key === ' ')) {
      if (!open) {
        if (input) return
        show()
      } else if (items[cursor]) choose(items[cursor])
      else close()
    } else if (!input && !event.altKey && key.length === 1) {
      const now = performance.now()
      const text = (now - search.current.at < 650 ? search.current.text : '') + key.toLowerCase()
      search.current = { text, at: now }
      const i = items.findIndex((o) => (o.label + ' ' + (o.hint ?? '')).toLowerCase().includes(text))
      if (i !== -1) setCursor(i)
    } else return
    event.preventDefault()
    event.stopPropagation()
  }

  const props = {
    id,
    ref: (element: HTMLInputElement | HTMLButtonElement | null) => {
      trigger.current = element
    },
    role: 'combobox',
    'aria-label': label,
    'aria-expanded': open,
    'aria-controls': open ? listId : undefined,
    'aria-activedescendant': active,
    'aria-haspopup': 'listbox' as const,
    onKeyDown: keyDown,
    onBlur: close,
  }
  const arrow = <ChevronDown className="dropdown-arrow" size={16} strokeWidth={2.5} aria-hidden />
  return (
    <>
      {input ? (
        <span className="dropdown-input">
          <input
            {...props}
            autoComplete="off"
            aria-autocomplete="list"
            maxLength={input.maxLength}
            value={value}
            onClick={open ? close : show}
            onChange={(e) => {
              input.onChange(e.target.value)
              setFilter(e.target.value.trim().toLowerCase())
              setCursor(-1)
            }}
          />
          {arrow}
        </span>
      ) : (
        <button
          {...props}
          type="button"
          className="dropdown"
          value={value}
          onClick={(e) => {
            e.currentTarget.focus({ preventScroll: true })
            if (open) close()
            else show()
          }}
        >
          {Icon && <Icon size={17} aria-hidden />}
          <span className="dropdown-value">
            {option?.label ?? placeholder ?? String(value)}
            {option?.hint && ' · ' + option.hint}
          </span>
          {arrow}
        </button>
      )}
      {open &&
        createPortal(
          <div
            role="listbox"
            id={listId}
            ref={list}
            aria-label={label}
            className="dropdown-menu"
            onMouseDown={(e) => e.preventDefault()}
          >
            {items.map((item, i) => (
              <div
                role="option"
                id={listId + '-' + i}
                key={item.value}
                aria-selected={item.value === value}
                data-highlight={cursor === i || undefined}
                onClick={() => choose(item)}
              >
                <span>
                  {item.label}
                  {item.description && <small>{item.description}</small>}
                </span>
                {item.hint && <span className="dropdown-hint">{item.hint}</span>}
                <Check size={16} strokeWidth={3} aria-hidden />
              </div>
            ))}
            {!items.length && (
              <div className="dropdown-empty" role="option" aria-disabled="true">
                未找到档案，可新建
              </div>
            )}
          </div>,
          document.body,
        )}
    </>
  )
}

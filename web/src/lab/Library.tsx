import { useRef, useState } from 'react'
import { ArrowUpFromLine, BookOpen, FilePlus2, FolderOpen, Play, Save } from 'lucide-react'
import { api, date, message, saveBlob } from '../core'
import { Button, Panel, Tag, useFeedback } from '../ui'
import { useStation } from '../station'
import { useLab, useRead } from './context'
import { atTime, type Clip, type ClipItem, type Page, type Stored } from './types'

export function download(value: unknown, name: string) {
  saveBlob(new Blob([JSON.stringify(value)], { type: 'application/json' }), name + '.json')
}
export function Pager({
  total,
  size,
  offset,
  go,
}: {
  total: number
  size: number
  offset: number
  go: (n: number) => void
}) {
  return (
    <div className="lab-bar lab-pager">
      <span>共 {total} 条</span>
      {total > size && (
        <>
          <Button className="small" onClick={() => go(offset - size)} disabled={!offset}>
            上一页
          </Button>
          <b>
            {Math.floor(offset / size) + 1} / {Math.ceil(total / size)}
          </b>
          <Button className="small" onClick={() => go(offset + size)} disabled={offset + size >= total}>
            下一页
          </Button>
        </>
      )}
    </div>
  )
}

export function Library() {
  const { info, edit, replay } = useLab()
  const { config } = useStation()
  const { notify } = useFeedback()
  const input = useRef<HTMLInputElement>(null)
  const [search, filter] = useState('')
  const [offset, go] = useState(0)
  const { data, error } = useRead<Page<ClipItem>>('lablist', { kind: 'clips', search, offset, limit: 12 })
  async function load(file: File) {
    try {
      if (file.size > 32768) throw Error('动作 JSON 最大 32 KiB')
      const raw = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())
      const clip = await api<Clip>('labimport', { raw })
      await edit(undefined, clip)
    } catch (e) {
      notify(message(e), true)
    }
  }
  function create() {
    const { template, physics } = info!
    const keys = [0, 150].map((frame) => ({ frame, q_rad: config.joints.map(() => 0) }))
    return edit(undefined, {
      ...template.clip,
      physics,
      joint_order: config.joints.map((j) => j.name),
      name: '新动作',
      end_frame: 150,
      keys,
    })
  }
  return (
    <Panel title="本机动作库" icon={BookOpen} extra={<Tag>50 Hz · 整身关键帧</Tag>}>
      <div className="pad lab-stack">
        <div className="lab-bar">
          <Button icon={Play} className="primary" onClick={() => edit(info!.template)}>
            打开浅蹲示例
          </Button>
          <Button icon={FilePlus2} onClick={create}>
            新建动作
          </Button>
          <Button icon={ArrowUpFromLine} onClick={() => input.current?.click()}>
            导入动作 JSON
          </Button>
          <input
            type="file"
            hidden
            ref={input}
            accept=".json"
            onChange={(e) => {
              const f = e.target.files?.[0]
              if (f) void load(f)
              e.target.value = ''
            }}
          />
          <input
            type="search"
            className="push"
            aria-label="筛选动作"
            placeholder="搜索动作名称"
            value={search}
            onChange={(e) => {
              filter(e.target.value)
              go(0)
            }}
          />
        </div>
        {error && <p className="lab-error">{error}</p>}
        {data && !data.total && (
          <p className="empty">
            {search ? '没有匹配的动作' : '这里还没有动作。打开浅蹲示例，选中膝关节并拖动关键帧，保存第一版。'}
          </p>
        )}
        <div className="lab-cards">
          {data?.items.map((item) => (
            <article key={item.id}>
              <h3>{item.name}</h3>
              <p>
                {atTime(item.end_frame)} · {item.version ? 'v' + item.version : '未发布'}{' '}
                {item.draft ? ' · 有草稿' : ''} · {item.compatible ? '模型兼容' : '模型不符'}
              </p>
              <small>{date(item.updated)}</small>
              <div className="lab-bar">
                <Button
                  icon={FolderOpen}
                  className="small"
                  onClick={async () => edit(await api<Stored>('labclip', { id: item.id, draft: true }))}
                >
                  {item.compatible ? '编辑' : '查看原始数据'}
                </Button>
                {item.trial ? (
                  <Button className="small quiet" onClick={() => replay(item.trial)}>
                    上次试跑 #{item.trial.slice(0, 6)}
                  </Button>
                ) : (
                  <small>还没有试跑</small>
                )}
              </div>
            </article>
          ))}
        </div>
        {data && <Pager total={data.total} size={12} offset={offset} go={go} />}
      </div>
    </Panel>
  )
}

export function Versions() {
  const { editor, edit } = useLab()
  const { doc, save } = editor
  const base = doc!.base
  const { show, notify } = useFeedback()
  async function load(version?: number) {
    if (!base) return
    const data = await api<Stored>('labclip', { id: base.id, version, draft: !version })
    await edit(data)
  }
  const old = !!base && base.version < base.latest && !base.draft
  return (
    <div className="lab-bar">
      {base && base.latest > 0 && base.id !== 'sample' && (
        <select
          aria-label="历史版本"
          value={base.draft ? 0 : base.version}
          onChange={(e) => load(+e.target.value).catch((e) => notify(message(e), true))}
        >
          {base.draft && <option value={0}>草稿</option>}
          {Array.from({ length: base.latest }, (_, i) => base.latest - i).map((v) => (
            <option key={v} value={v}>
              版本 {v}
            </option>
          ))}
        </select>
      )}
      <Tag tone={doc?.error ? 'bad' : ''}>{doc?.state}</Tag>
      {base?.unseen_draft && (
        <span className="lab-note">此动作已有草稿，已暂停自动保存。重载可继续编辑草稿，当前修改可另存为新动作。</span>
      )}
      {base && base.id !== 'sample' && (
        <Button className="quiet small" onClick={() => load()}>
          重载
        </Button>
      )}
      <Button
        className="small"
        icon={Save}
        disabled={base?.unseen_draft}
        onClick={async () => {
          if (
            old &&
            !(await show(
              '恢复旧版本',
              '将当前内容保存为 v' + (base.latest + 1) + '，所有旧版本都会保留。',
              '恢复为新版本',
            ))
          )
            return
          return save()
        }}
      >
        {old ? '恢复为新版本' : '保存新版本'}
      </Button>
      {base && base.id !== 'sample' && (
        <Button className="quiet small" onClick={() => save(false, true)}>
          另存为新动作
        </Button>
      )}
    </div>
  )
}

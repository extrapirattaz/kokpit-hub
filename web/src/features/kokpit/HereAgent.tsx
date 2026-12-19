// An agent on this computer (Windows app only): Claude Code or Codex, installed here, works in a folder chosen here on
// a model of the server. The app runs it (apps/windows/src/runner.rs); this page sends the request and shows what the
// harness prints. The runs live in this module, so they go on while the person looks at another page.
import { useEffect, useState, useSyncExternalStore } from 'react'
import { FolderOpen, Play, ShieldCheck, Square } from 'lucide-react'
import { useT } from '@/i18n'
import { Badge, Button, Card, Select, Textarea } from '@/components/ui'
import { Section } from '@/components/shell/Page'
import { useTalk } from './api'
import { ask, newId, onAppMessage, useAppFolders } from './appBridge'
import { FullAccessToggle } from './WorkToggles'

const FULL_KEY = 'kokpit-here-full'

type Line = { kind: 'text' | 'tool' | 'note' | 'error'; text: string }
type Run = { id: string; harness: string; model: string; dir: string; prompt: string; lines: Line[]; err: string[]; state: 'running' | 'done' | 'failed'; code?: number }
type Store = { runs: Run[] }

let store: Store = { runs: [] }
const subscribers = new Set<() => void>()
const set = (next: Partial<Store>) => {
  store = { ...store, ...next }
  subscribers.forEach((f) => f())
}
const subscribe = (f: () => void) => {
  subscribers.add(f)
  return () => void subscribers.delete(f)
}
const patch = (id: string, f: (r: Run) => Run) => set({ runs: store.runs.map((r) => (r.id === id ? f(r) : r)) })

type Event = {
  type?: string
  is_error?: boolean
  result?: string
  message?: { content?: { type: string; text?: string; name?: string; input?: Record<string, unknown> }[] } | string
  item?: { type?: string; text?: string; command?: string; message?: string; severity?: string; changes?: { kind?: string; path?: string }[] }
  error?: { message?: string }
}
const short = (input: Record<string, unknown> = {}) => String(input.file_path ?? input.command ?? input.path ?? input.pattern ?? JSON.stringify(input)).slice(0, 160)

/** What a line of the harness says to a person: Claude Code's stream-json or Codex's --json; anything else as is. */
export function readLine(harness: string, text: string): Line[] {
  let ev: Event
  try {
    ev = JSON.parse(text) as Event
  } catch {
    return text.trim() ? [{ kind: 'note', text }] : []
  }
  if (harness === 'claude') {
    if (ev.type === 'assistant' && typeof ev.message === 'object')
      return (ev.message.content || []).flatMap((c): Line[] =>
        c.type === 'text' && c.text?.trim() ? [{ kind: 'text', text: c.text }] : c.type === 'tool_use' ? [{ kind: 'tool', text: `${c.name} ${short(c.input)}` }] : [],
      )
    return ev.type === 'result' && ev.is_error ? [{ kind: 'error', text: String(ev.result || 'error') }] : []
  }
  const it = ev.item
  if (ev.type === 'item.completed' && it) {
    if (it.type === 'agent_message' && it.text) return [{ kind: 'text', text: it.text }]
    if (it.type === 'command_execution') return [{ kind: 'tool', text: `$ ${it.command}` }]
    if (it.type === 'file_change') return [{ kind: 'tool', text: (it.changes || []).map((c) => `${c.kind} ${c.path}`).join(', ') }]
    if (it.type === 'error' && it.severity !== 'warning') return [{ kind: 'error', text: it.message || '' }]
  }
  if (ev.type === 'turn.failed' || ev.type === 'error') return [{ kind: 'error', text: ev.error?.message || (typeof ev.message === 'string' ? ev.message : text) }]
  return []
}

if (typeof window !== 'undefined' && window.ipc)
  onAppMessage((m) => {
    const run = store.runs.find((r) => r.id === m.id)
    if (!run) return
    const text = typeof m.text === 'string' ? m.text : ''
    const code = typeof m.code === 'number' ? m.code : -1
    if (m.kind === 'out') patch(m.id, (r) => ({ ...r, lines: [...r.lines, ...readLine(r.harness, text)] }))
    else if (m.kind === 'err') patch(m.id, (r) => ({ ...r, err: [...r.err, text].slice(-20) }))
    else if (m.kind === 'end')
      patch(m.id, (r) => ({ ...r, state: code === 0 ? 'done' : 'failed', code, err: m.error ? [...r.err, m.error] : r.err }))
  })

// the models that answer tools well through these harnesses come first (tried with both on 16/12/2026)
const PREFERRED = ['gpt-oss:120b', 'gpt-oss:20b']

export function HereAgent() {
  const t = useT()
  const app = window.__KOKPIT_DEVICE__
  const runners = app?.runners || []
  const { runs } = useSyncExternalStore(subscribe, () => store)
  const { list: folders, picked } = useAppFolders()
  const { data: talk } = useTalk()
  const models = (talk?.models || []).filter((m) => (m.machine || 'here') === 'here').map((m) => m.id)
  const [harness, setHarness] = useState(runners[0]?.id || '')
  const [model, setModel] = useState('')
  const [dir, setDir] = useState('')
  const [prompt, setPrompt] = useState('')
  const [full, setFull] = useState(() => localStorage.getItem(FULL_KEY) === '1')
  useEffect(() => ask({ op: 'folders', id: newId() }), [])
  const folder = dir || picked || folders[0] || ''
  const chosen = model || PREFERRED.find((m) => models.includes(m)) || models[0] || ''
  if (!window.ipc || !runners.length) return null

  const start = () => {
    const id = newId()
    set({ runs: [{ id, harness, model: chosen, dir: folder, prompt, lines: [], err: [], state: 'running' }, ...store.runs] })
    ask({ op: 'run', id, harness, model: chosen, dir: folder, prompt, full })
    setPrompt('')
  }
  return (
    <Section title={t('kok.here.title')} description={t('kok.here.desc')}>
      <Card className="grid gap-3 p-4">
        <div className="grid gap-3 md:grid-cols-[1fr_auto_auto_auto]">
          <Select value={folder} onValueChange={setDir} aria-label={t('kok.here.folder')} placeholder={t('kok.here.folder')} options={folders.map((f) => ({ value: f, label: f }))} />
          <Button variant="outline" onClick={() => ask({ op: 'pick', id: newId() })}>
            <FolderOpen />
            {t('kok.here.pick')}
          </Button>
          <Select value={harness} onValueChange={setHarness} aria-label={t('kok.here.harness')} className="md:w-36" options={runners.map((r) => ({ value: r.id, label: r.name }))} />
          <Select value={chosen} onValueChange={setModel} aria-label={t('kok.here.model')} className="md:w-56" options={models.map((m) => ({ value: m, label: m }))} />
        </div>
        <Textarea value={prompt} onChange={(e) => setPrompt(e.target.value)} placeholder={t('kok.here.prompt')} rows={3} />
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <FullAccessToggle server={false} on={full} onChange={(on) => (setFull(on), localStorage.setItem(FULL_KEY, on ? '1' : '0'))} />
          <span className="text-muted-foreground">{t(app?.admin ? 'kok.here.admin' : 'kok.here.notAdmin')}</span>
          <Button size="sm" variant="outline" onClick={() => ask({ op: app?.admin ? 'normal' : 'elevate', id: newId() })}>
            <ShieldCheck />
            {t(app?.admin ? 'kok.here.toNormal' : 'kok.here.toAdmin')}
          </Button>
        </div>
        <Button className="justify-self-end" onClick={start} disabled={!folder || !harness || !chosen || !prompt.trim()}>
          <Play />
          {t('kok.here.run')}
        </Button>
      </Card>
      {runs.map((r) => (
        <Card key={r.id} className="grid gap-2 p-4 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium">{runners.find((x) => x.id === r.harness)?.name || r.harness}</span>
            <span className="text-muted-foreground">· {r.model} · <span className="font-mono text-xs">{r.dir}</span></span>
            <Badge variant={r.state === 'running' ? 'muted' : r.state === 'done' ? 'success' : 'destructive'} className="ml-auto">
              {r.state === 'running' ? t('kok.here.running') : r.state === 'done' ? t('kok.here.done') : t('kok.here.failed', { code: r.code ?? -1 })}
            </Badge>
            {r.state === 'running' && (
              <Button size="sm" variant="outline" onClick={() => ask({ op: 'stop', id: r.id })}>
                <Square />
                {t('kok.here.stop')}
              </Button>
            )}
          </div>
          <p className="whitespace-pre-wrap text-muted-foreground">{r.prompt}</p>
          {r.lines.map((l, i) => (
            <p key={i} className={l.kind === 'text' ? 'whitespace-pre-wrap' : l.kind === 'error' ? 'text-destructive' : 'font-mono text-xs text-muted-foreground'}>
              {l.text}
            </p>
          ))}
          {r.state === 'failed' && r.err.length > 0 && <pre className="overflow-x-auto font-mono text-xs whitespace-pre-wrap text-destructive">{r.err.join('\n')}</pre>}
        </Card>
      ))}
    </Section>
  )
}

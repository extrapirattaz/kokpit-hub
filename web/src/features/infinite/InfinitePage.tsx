// Infinite (/infinite, the third mode of ModeBar.tsx): a chat with a model of this server, with or without a sandbox,
// that exists only while this page is open. What is said is sealed here (crypto.ts) and read by one protected process
// (room.ts); leaving the page ends both. Nothing is put in the browser's storage, in the drafts nor in the query cache.
// "Save the conversation" keeps it, sealed by the person's passphrase; it is seen here only.
import * as React from 'react'
import { ArrowUp, Box, Check, ChevronRight, Download, KeyRound, Lock, MessageCirclePlus, PanelLeft, Save, ShieldCheck, Square, Trash2, TriangleAlert } from 'lucide-react'
import { useLang, useT, type TKey } from '@/i18n'
import { cn } from '@/lib/utils'
import { useCompact } from '@/stores/media'
import { fmtBytes, fmtRelative } from '@/lib/format'
import { Button, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, EmptyState, FormField, SecretInput, Select, Spinner, Textarea, Tooltip, confirm, toast } from '@/components/ui'
import { Markdown, PLAIN_BLOCKS } from '@/components/ui/markdown'
import { useDocumentTitle } from '@/components/shell/Page'
import { InfiniteIcon } from './InfiniteIcon'
import { fromB64, newId, newVault, openSaved, openVault, sealSaved, type Sealed } from './crypto'
import { Room, forgetAll, keepSaved, keepVault, overview, readSaved, removeSaved, type BoxFile, type Overview, type Said } from './room'

type Step = { command: string; output: string }
type Turn = { role: 'user' | 'assistant'; content: string; steps?: Step[]; files?: BoxFile[] }
type Head = { title: string; updated: number }
type Open = { id: string; turns: Turn[]; box: boolean }

const MIN_PASSPHRASE = 12
const TITLE_CHARS = 60
/** Links and images stay text: following one would tell another site something of the conversation. */
const INERT: React.ComponentProps<typeof Markdown>['components'] = {
  ...PLAIN_BLOCKS,
  a: ({ href, children }) => <span className="underline decoration-dotted" title={href}>{children}</span>,
  img: ({ alt, src }) => <span className="text-muted-foreground">[{alt || String(src || '')}]</span>,
}
/** What the browser may not do with a text typed here: check it on a server, complete it, remember it. */
const PRIVATE = { spellCheck: false, autoComplete: 'off', autoCorrect: 'off', autoCapitalize: 'off', 'data-gramm': 'false', 'data-lpignore': 'true', writingsuggestions: 'false' } as React.ComponentProps<'textarea'>

const blank = (): Open => ({ id: newId(), turns: [], box: false })

export default function InfinitePage() {
  const t = useT()
  const lang = useLang()
  useDocumentTitle('Infinite')
  const [info, setInfo] = React.useState<Overview | null>(null)
  const [failed, setFailed] = React.useState(false)
  const [key, setKey] = React.useState<CryptoKey | null>(null)
  const [heads, setHeads] = React.useState<(Head & { id: string })[]>([])
  const [open, setOpen] = React.useState<Open>(blank)
  const [listShown, setListShown] = React.useState(false)
  // the passphrase window, and what waits for it
  const [asking, setAsking] = React.useState<((key: CryptoKey | null) => void) | null>(null)

  const load = React.useCallback(async (k: CryptoKey | null) => {
    try {
      const got = await overview()
      setInfo(got)
      if (!k) return
      const read = await Promise.allSettled(got.saved.map(async (s) => ({ id: s.id, ...(await openSaved<Head>(k, `${s.id}:head`, s.head)) })))
      setHeads(read.flatMap((r) => (r.status === 'fulfilled' ? [r.value] : [])).sort((a, b) => b.updated - a.updated))
    } catch {
      setFailed(true)
    }
  }, [])
  React.useEffect(() => void load(null), [load])
  // put aside whole by the browser (Back would show it again as it was left): it starts over
  React.useEffect(() => {
    const back = (e: PageTransitionEvent) => e.persisted && location.reload()
    window.addEventListener('pageshow', back)
    return () => window.removeEventListener('pageshow', back)
  }, [])

  const unlock = () => (key ? Promise.resolve(key) : new Promise<CryptoKey | null>((resolve) => setAsking(() => resolve)))
  const unlocked = (k: CryptoKey | null) => {
    asking?.(k)
    setAsking(null)
    if (!k) return
    setKey(k)
    void load(k)
  }

  async function save(turns: Turn[], box: boolean): Promise<boolean> {
    const k = await unlock()
    if (!k) return false
    const title = (turns.find((m) => m.role === 'user')?.content || '').trim().split('\n')[0].slice(0, TITLE_CHARS)
    try {
      const { id } = open
      await keepSaved(id, await sealSaved(k, `${id}:head`, { title, updated: Date.now() / 1000 }), await sealSaved(k, `${id}:body`, { turns: turns.map((m) => ({ ...m, files: undefined })), box }))
      await load(k)
      return true
    } catch (e) {
      toast.error(t('infinite.saveFailed'), (e as Error).message)
      return false
    }
  }

  /** Another conversation in its place: what was not saved of this one goes, so it is asked. */
  const unsaved = React.useRef(false)
  const mayLeave = async () => !unsaved.current || confirm({ title: t('infinite.drop'), description: t('infinite.dropDesc'), destructive: true, confirmText: t('infinite.dropGo') })

  async function read(id: string) {
    if (!(await mayLeave())) return
    try {
      const body = await openSaved<Omit<Open, 'id'>>(key!, `${id}:body`, (await readSaved(id)).body as Sealed)
      setOpen({ ...body, id })
      setListShown(false)
    } catch {
      toast.error(t('infinite.readFailed'))
    }
  }

  async function remove(id: string) {
    if (!(await confirm({ title: t('infinite.delete'), description: t('infinite.deleteDesc'), destructive: true }))) return
    await removeSaved(id).catch((e) => toast.error(t('infinite.deleteFailed'), (e as Error).message))
    if (id === open.id) setOpen(blank())
    void load(key)
  }

  if (!window.isSecureContext || failed)
    return <EmptyState icon={TriangleAlert} tone="error" title={t(failed ? 'infinite.unavailable' : 'infinite.insecure')} description={t(failed ? 'infinite.unavailableDesc' : 'infinite.insecureDesc')} />
  if (!info) return <div className="grid flex-1 place-items-center"><Spinner /></div>

  return (
    <div className="relative flex min-h-0 flex-1" data-testid="infinite">
      <aside className={cn('flex w-64 shrink-0 flex-col border-r bg-sidebar max-md:absolute max-md:inset-0 max-md:z-30 max-md:w-full', !listShown && 'max-md:hidden')}>
        <div className="grid gap-2 p-2">
          <Button variant="outline" className="justify-start" onClick={async () => { if (await mayLeave()) (setOpen(blank()), setListShown(false)) }}>
            <MessageCirclePlus /> {t('infinite.new')}
          </Button>
          <p className="px-2 pt-2 text-xs font-medium text-muted-foreground">{t('infinite.saved')}</p>
        </div>
        {info.saved.length > 0 && !key ? (
          <div className="grid gap-2 px-4 text-sm text-muted-foreground">
            <p>{t('infinite.locked', { n: info.saved.length })}</p>
            <Button size="sm" onClick={() => void unlock()} data-testid="infinite-unlock"><KeyRound /> {t('infinite.unlock')}</Button>
          </div>
        ) : heads.length === 0 ? (
          <p className="px-4 text-sm text-muted-foreground">{t('infinite.noSaved')}</p>
        ) : (
          <ul className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
            {heads.map((h) => (
              <li key={h.id} className="flex items-center gap-1">
                <button type="button" onClick={() => void read(h.id)} aria-current={h.id === open.id ? 'page' : undefined}
                  className={cn('grid min-w-0 flex-1 gap-0.5 rounded-md px-2.5 py-2 text-left text-sm outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring', h.id === open.id && 'bg-accent')}>
                  <span className="truncate font-medium">{h.title || t('infinite.untitled')}</span>
                  <span className="text-xs text-muted-foreground">{fmtRelative(h.updated, lang)}</span>
                </button>
                <Button size="icon-sm" variant="ghost" aria-label={`${t('infinite.delete')} ${h.title}`} onClick={() => void remove(h.id)}><Trash2 /></Button>
              </li>
            ))}
          </ul>
        )}
      </aside>
      <Conversation key={open.id} start={open} info={info} onSave={save} unsaved={unsaved} onList={() => setListShown(true)} />
      {asking && <Passphrase info={info} onDone={unlocked} onReset={() => (setKey(null), setHeads([]), void load(null))} />}
    </div>
  )
}

/** One conversation and its protected process: both end when it leaves the screen. */
function Conversation({ start, info, unsaved, onSave, onList }: { start: Open; info: Overview; unsaved: React.RefObject<boolean>; onSave: (turns: Turn[], box: boolean) => Promise<boolean>; onList: () => void }) {
  const t = useT()
  const [room, setRoom] = React.useState<Room | null>(null)
  const [problem, setProblem] = React.useState('')
  const [turns, setTurns] = React.useState<Turn[]>(start.turns)
  const compact = useCompact()
  const [text, setText] = React.useState('')
  const [model, setModel] = React.useState(info.models[0]?.id || '')
  const [box, setBox] = React.useState(start.box && info.box)
  const [busy, setBusy] = React.useState(false)
  const [older, setOlder] = React.useState(0)
  const [kept, setKept] = React.useState(start.turns.length)      // the turns already saved
  const [saving, setSaving] = React.useState(false)
  const [shield, setShield] = React.useState(false)
  const stop = React.useRef<AbortController | null>(null)
  const asked = React.useRef(false)                                // the model's server has read something of it
  const end = React.useRef<HTMLDivElement>(null)
  const chosen = info.models.find((m) => m.id === model)

  React.useEffect(() => {
    let gone = false
    let mine: Room | null = null
    const leave = async () => {
      gone = true
      stop.current?.abort()
      const it = mine
      mine = null
      if (it && !(await it.close()) && asked.current) toast.info(t('infinite.notForgotten'), t('infinite.notForgottenDesc'))
    }
    Room.open().then(
      (r) => {
        mine = r
        if (gone) void leave()
        else setRoom(r)
      },
      (e) => !gone && setProblem((e as { code?: string }).code || 'no_room'),
    )
    const hide = () => void leave()
    window.addEventListener('pagehide', hide)
    return () => {
      window.removeEventListener('pagehide', hide)
      void leave()
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  React.useEffect(() => {
    if (turns.length) end.current?.scrollIntoView({ block: 'end' })
  }, [turns])

  const last = (change: (m: Turn) => Turn) => setTurns((all) => all.map((m, i) => (i === all.length - 1 ? change(m) : m)))
  function hear(s: Said) {
    if (s.delta) last((m) => ({ ...m, content: m.content + s.delta }))
    if (s.command !== undefined) last((m) => ({ ...m, steps: [...(m.steps || []), { command: s.command!, output: s.output || '' }] }))
    if (s.files) last((m) => ({ ...m, files: s.files }))
    if (s.older) setOlder(s.older)
    if (s.error) toast.error(t(`infinite.error.${s.error}` as TKey))
  }

  async function send() {
    const said = text.trim()
    if (!said || busy || !room || !chosen) return
    const next: Turn[] = [...turns, { role: 'user', content: said }]
    setText('')
    setOlder(0)
    setBusy(true)
    setTurns([...next, { role: 'assistant', content: '' }])
    asked.current = true
    const abort = (stop.current = new AbortController())
    try {
      await room.ask(chosen.id, next.map(({ role, content }) => ({ role, content })).filter((m) => m.content), box, hear, abort.signal)
    } catch (e) {
      const code = (e as Error).message
      if (!abort.signal.aborted) {
        toast.error(t(code === 'closed' || code === 'sealed' ? 'infinite.error.closed' : 'infinite.error.server_unreachable'))
        if (code === 'closed') setProblem('closed')
      }
    } finally {
      stop.current = null
      setBusy(false)
      setTurns((all) => all.filter((m, i) => i < all.length - 1 || m.content || m.steps))      // no answer at all: no empty line
    }
  }

  async function download(f: BoxFile) {
    try {
      const url = URL.createObjectURL(new Blob([fromB64(await room!.file(f.path))]))
      const a = Object.assign(document.createElement('a'), { href: url, download: f.path.split('/').pop() })
      document.body.append(a)      // in the page: the phone app reads the name on its way
      a.click()
      a.remove()
      setTimeout(() => URL.revokeObjectURL(url), 10_000)
    } catch {
      toast.error(t('infinite.error.file'))
    }
  }

  async function save() {
    setSaving(true)
    if (await onSave(turns, box)) setKept(turns.length)
    setSaving(false)
  }

  const files = turns.at(-1)?.files || []
  const dirty = turns.length > 0 && turns.length !== kept
  React.useEffect(() => {
    unsaved.current = dirty
    return () => void (unsaved.current = false)
  }, [dirty, unsaved])
  return (
    <section className="flex min-w-0 flex-1 flex-col">
      <header className="flex min-h-[var(--header-h)] shrink-0 items-center gap-2 border-b px-4 max-md:px-3">
        <Button size="icon-sm" variant="ghost" className="md:hidden" aria-label={t('infinite.saved')} onClick={onList}><PanelLeft /></Button>
        <InfiniteIcon className="size-6 shrink-0 text-primary" />
        <h1 className="flex-1 truncate text-[15px] font-semibold">Infinite</h1>
        <Button size="sm" variant="ghost" onClick={() => setShield(true)} aria-label={t('infinite.shield')} data-testid="infinite-shield">
          {room ? <ShieldCheck className="text-primary" /> : <Spinner />} <span className="max-sm:hidden">{t(room ? 'infinite.shield' : 'infinite.starting')}</span>
        </Button>
        <Button size="sm" variant="outline" disabled={!dirty || busy} loading={saving} onClick={() => void save()} aria-label={t('infinite.save')} data-testid="infinite-save">
          {kept > 0 && !dirty ? <Check /> : <Save />} <span className="max-sm:hidden">{t(kept > 0 ? (dirty ? 'infinite.saveMore' : 'infinite.isSaved') : 'infinite.save')}</span>
        </Button>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto grid w-full max-w-3xl grid-cols-1 gap-5 px-4 py-6">
          {problem ? (
            <EmptyState icon={TriangleAlert} tone="error" title={t(problem === 'closed' ? 'infinite.error.closed' : problem === 'too_many' ? 'infinite.tooMany' : 'infinite.noRoom')} description={t('infinite.noRoomDesc')} />
          ) : turns.length === 0 && (
            <div className="grid justify-items-center gap-3 py-12 text-center">
              <InfiniteIcon className="size-20 text-primary" />
              <h2 className="text-lg font-semibold">{t('infinite.empty')}</h2>
              <p className="max-w-lg text-sm text-muted-foreground">{t(info.models.length ? 'infinite.emptyDesc' : 'infinite.noModel')}</p>
            </div>
          )}
          {turns.map((m, i) =>
            m.role === 'user' ? (
              <div key={i} className="ml-auto max-w-[85%] rounded-2xl bg-muted px-4 py-2.5 text-[15px] whitespace-pre-wrap [overflow-wrap:anywhere]">{m.content}</div>
            ) : (
              <div key={i} className="grid min-w-0 grid-cols-1 gap-2">
                {m.steps?.map((s, n) => <StepLine key={n} step={s} />)}
                {m.content ? <Markdown components={INERT}>{m.content}</Markdown> : busy && i === turns.length - 1 && <Spinner />}
              </div>
            ),
          )}
          {!busy && files.length > 0 && (
            <div className="grid gap-1.5 rounded-lg border p-3" data-testid="infinite-files">
              <p className="text-xs text-muted-foreground">{t('infinite.files')}</p>
              <div className="flex flex-wrap gap-2">
                {files.map((f) => (
                  <Button key={f.path} size="sm" variant="outline" onClick={() => void download(f)}>
                    <Download /> <span className="max-w-56 truncate">{f.path}</span> <span className="text-xs text-muted-foreground">{fmtBytes(f.size)}</span>
                  </Button>
                ))}
              </div>
            </div>
          )}
          {older > 0 && <p className="text-sm text-muted-foreground" role="status">{t('infinite.older', { n: older })}</p>}
          <div ref={end} />
        </div>
      </div>
      <div className="mx-auto w-full max-w-3xl px-4 pb-4 max-md:px-2 max-md:pb-2">
        <div className="grid gap-2 rounded-2xl border bg-card p-3 shadow-xs max-md:gap-1 max-md:p-1.5">
          <Textarea {...PRIVATE} value={text} onChange={(e) => setText(e.target.value)} minRows={compact ? 1 : 2} maxRows={12} placeholder={t('infinite.placeholder')} aria-label={t('infinite.placeholder')}
            className="border-0 bg-transparent shadow-none focus-visible:ring-0" data-testid="infinite-text"
            onKeyDown={(e) => {
              if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return
              e.preventDefault()
              void send()
            }} />
          <div className="flex min-w-0 flex-wrap items-center gap-2 max-md:flex-nowrap max-md:gap-1">
            <Tooltip content={t(info.box ? 'infinite.boxTip' : 'infinite.boxOff')}>
              <button type="button" aria-pressed={box} disabled={!info.box || busy} onClick={() => setBox(!box)} data-testid="infinite-box"
                className={cn('inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50', box ? 'bg-primary/12 text-primary hover:bg-primary/20' : 'text-muted-foreground hover:bg-accent hover:text-foreground')}>
                <Box className="size-3.5 max-md:size-4" /> <span className="max-md:sr-only">{t('infinite.box')}</span>
              </button>
            </Tooltip>
            <Select disabled={busy} value={chosen?.id || ''} onValueChange={setModel} aria-label={t('infinite.model')} placeholder={t('infinite.model')}
              className="h-8 min-w-40 flex-1 max-md:min-w-0 md:w-56 md:flex-none" options={info.models.map((m) => ({ value: m.id, label: m.loaded ? `${m.name || m.id} · ${t('sessions.model.ready')}` : m.name || m.id }))} />
            <div className="ml-auto">
              {busy ? (
                <Button size="icon" variant="outline" aria-label={t('infinite.stop')} onClick={() => stop.current?.abort()}><Square /></Button>
              ) : (
                <Button size="icon" aria-label={t('infinite.send')} disabled={!text.trim() || !room || !!problem || !chosen} onClick={() => void send()}><ArrowUp /></Button>
              )}
            </div>
          </div>
        </div>
      </div>
      <Dialog open={shield} onOpenChange={setShield}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t('infinite.shield')}</DialogTitle>
            <DialogDescription>{t('infinite.shieldDesc')}</DialogDescription>
          </DialogHeader>
          <ul className="grid gap-2 text-sm">
            <Held ok={!!room} text={t('infinite.held.sealed')} />
            <Held ok={!!room?.held.dump} text={t('infinite.held.dump')} />
            <Held ok={!!room?.held.swap} text={t('infinite.held.swap')} />
            <Held ok={!!room?.held.box_swap} text={t('infinite.held.boxSwap')} />
            <Held ok={!!chosen?.erases} text={t('infinite.held.erases')} />
          </ul>
          <div className="grid gap-1.5 rounded-lg bg-muted p-3 text-sm">
            <p className="font-medium">{t('infinite.limits')}</p>
            <p className="text-muted-foreground">{t('infinite.limitsDesc')}</p>
          </div>
        </DialogContent>
      </Dialog>
    </section>
  )
}

function Held({ ok, text }: { ok: boolean; text: string }) {
  const t = useT()
  return (
    <li className="flex items-start gap-2">
      {ok ? <Check className="mt-0.5 size-4 shrink-0 text-primary" /> : <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" />}
      <span>{text}{!ok && <span className="text-muted-foreground"> · {t('infinite.held.no')}</span>}</span>
    </li>
  )
}

function StepLine({ step }: { step: Step }) {
  return (
    <details className="group min-w-0 rounded-lg border bg-card text-sm">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 outline-none focus-visible:ring-2 focus-visible:ring-ring">
        <ChevronRight className="size-3.5 shrink-0 transition-transform group-open:rotate-90" />
        <code className="truncate font-mono text-xs">{step.command}</code>
      </summary>
      <pre className="max-h-80 overflow-auto border-t px-3 py-2 font-mono text-xs whitespace-pre-wrap [overflow-wrap:anywhere]">{step.command}{'\n\n'}{step.output}</pre>
    </details>
  )
}

/** Chooses the passphrase the first time, asks for it afterwards. */
function Passphrase({ info, onDone, onReset }: { info: Overview; onDone: (key: CryptoKey | null) => void; onReset: () => void }) {
  const t = useT()
  const first = !info.vault
  const [words, setWords] = React.useState('')
  const [again, setAgain] = React.useState('')
  const [wrong, setWrong] = React.useState('')
  const [busy, setBusy] = React.useState(false)
  const ready = first ? words.length >= MIN_PASSPHRASE && words === again : !!words

  async function go(e: React.FormEvent) {
    e.preventDefault()
    if (!ready || busy) return
    setBusy(true)
    setWrong('')
    try {
      if (!info.vault) {
        const made = await newVault(words)
        await keepVault(made.vault)
        return onDone(made.key)
      }
      onDone(await openVault(words, info.vault))
    } catch (err) {
      setWrong(first ? (err as Error).message : t('infinite.pass.wrong'))
      setBusy(false)
    }
  }

  async function lost() {
    if (!(await confirm({ title: t('infinite.pass.lost'), description: t('infinite.pass.lostDesc'), destructive: true, confirmText: t('infinite.pass.lostGo') }))) return
    try {
      await forgetAll()
      onReset()
      onDone(null)
    } catch (err) {
      setWrong((err as Error).message)
    }
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onDone(null)}>
      <DialogContent>
        <form onSubmit={(e) => void go(e)} className="grid gap-4" autoComplete="off">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2"><Lock className="size-4" /> {t(first ? 'infinite.pass.new' : 'infinite.pass.ask')}</DialogTitle>
            <DialogDescription>{t(first ? 'infinite.pass.newDesc' : 'infinite.pass.askDesc')}</DialogDescription>
          </DialogHeader>
          <FormField label={t('infinite.pass.label')} hint={first ? t('infinite.pass.hint', { n: MIN_PASSPHRASE }) : undefined} error={wrong || undefined}>
            <SecretInput autoFocus value={words} onChange={(e) => setWords(e.target.value)} autoComplete="new-password" data-testid="infinite-pass" />
          </FormField>
          {first && (
            <FormField label={t('infinite.pass.again')} error={again && again !== words ? t('infinite.pass.differ') : undefined}>
              <SecretInput value={again} onChange={(e) => setAgain(e.target.value)} autoComplete="new-password" data-testid="infinite-pass-again" />
            </FormField>
          )}
          <DialogFooter>
            {!first && <Button type="button" variant="ghost" className="sm:mr-auto" onClick={() => void lost()}>{t('infinite.pass.lost')}</Button>}
            <Button type="submit" loading={busy} disabled={!ready}>{t(first ? 'infinite.pass.create' : 'infinite.unlock')}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

// Chat (/chat): the owner talks with the local models, the plain model and nothing else; "Tools and Internet" turns
// a chat into an ephemeral one in a sandbox (searches, commands, files) that leaves nothing once closed.
// Advisers (/advisers, `advisers`): the same page, the conversations with an adviser and the advisers themselves.
// The conversations stay on this server (kokpit.db); dictation goes to the local Whisper.
import * as React from 'react'
import { useSearchParams } from 'react-router'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowUp, Globe, MessageCirclePlus, Square, Trash2 } from 'lucide-react'
import { useLang, useT } from '@/i18n'
import { cn } from '@/lib/utils'
import { fmtRelative } from '@/lib/format'
import { Button, EmptyState, Select, Spinner, Textarea, Tooltip, confirm, toast } from '@/components/ui'
import { Markdown } from '@/components/ui/markdown'
import { api } from '@/lib/api'
import { PageHeader } from '@/components/shell/Page'
import { PageList } from '@/components/shell/PageList'
import { VoiceButton } from '@/features/voice/VoiceButton'
import { sendTalk, talkKey, toolsChat, useHideTalk, useMachines, useNewTalk, useTalk, useTalkChat, type ChatMessage } from './api'
import { AdvisersManager, useAdviserName } from './AdvisersManager'

const MODEL_KEY = 'kokpit-talk-model'
const POLL_MS = 1500

export default function TalkPage({ advisers = false }: { advisers?: boolean }) {
  const t = useT()
  const lang = useLang()
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const id = params.get('c')
  const { data: talk } = useTalk()
  const { data: chat } = useTalkChat(id)
  const create = useNewTalk()
  const nameOf = useAdviserName()
  const hide = useHideTalk()
  const [adviser, setAdviser] = React.useState(() => params.get('a') || '')
  const [model, setModel] = React.useState(() => localStorage.getItem(MODEL_KEY) || '')
  // the ephemeral chat with tools: only in this page's memory, its sandbox closed with it
  const [tools, setTools] = React.useState(false)
  const [eph, setEph] = React.useState<{ sid: string; messages: ChatMessage[] } | null>(null)
  const ephSid = React.useRef('')
  const ephGen = React.useRef(0)            // a chat closed while its first message is on the way
  const [text, setText] = React.useState('')
  const [live, setLive] = React.useState<ChatMessage[]>([])
  const [waiting, setWaiting] = React.useState<number | null>(null)
  const [busy, setBusy] = React.useState(false)
  const stop = React.useRef<AbortController | null>(null)
  const end = React.useRef<HTMLDivElement>(null)
  const models = talk?.models || []
  const chosen = models.some((m) => m.id === model) ? model : models[0]?.id || ''
  const { data: machines } = useMachines()
  const several = new Set(models.map((m) => m.machine || 'here')).size > 1
  const where = (key = 'here') => machines?.machines.find((x) => x.key === key)?.label || key
  const list = (talk?.advisers || []).filter(Boolean)
  const pickedAdviser = advisers ? (list.some((a) => a.id === adviser) ? adviser : '') : ''
  const ready = tools ? !!talk?.tools : !!chosen && (!advisers || !!id || !!pickedAdviser)
  const chats = (talk?.chats || []).filter((c) => (c.mode === 'advisers') === advisers)
  const messages = tools ? [...(eph?.messages || []), ...live] : [...(chat?.messages || []), ...live]

  // closing the ephemeral chat: its sandbox and its conversation go (also when the page goes away)
  const closeEph = React.useCallback(() => {
    ephGen.current += 1
    if (ephSid.current) void toolsChat.close(ephSid.current)
    ephSid.current = ''
    setEph(null)
  }, [])
  React.useEffect(() => {
    // a real close only: an app sent to the background (kept in the back/forward cache) keeps its chat
    const hide = (e: PageTransitionEvent) => !e.persisted && closeEph()
    window.addEventListener('pagehide', hide)
    return () => {
      window.removeEventListener('pagehide', hide)
      closeEph()
    }
  }, [closeEph])

  React.useEffect(() => {
    end.current?.scrollIntoView({ block: 'end' })
  }, [messages.length, live])

  // the lines being written belong to the chat on screen: another chat starts without them
  const open = (c: string | null) => {
    setLive([])
    closeEph()
    if (c) setTools(false)
    setParams(c ? { c } : {}, { replace: false })
  }

  async function sendTools(body: string) {
    setText('')
    setBusy(true)
    const user: ChatMessage = { role: 'user', content: body, model: '', created: Date.now() / 1000 }
    setLive([user, { role: 'assistant', content: '', model: t('work.box.label'), created: Date.now() / 1000 }])
    const abort = new AbortController()
    stop.current = abort
    let answer = ''
    const gen = ephGen.current
    try {
      const { sid } = await toolsChat.send(body, ephSid.current)
      if (gen !== ephGen.current) return void toolsChat.close(sid)     // closed meanwhile: its sandbox goes too
      ephSid.current = sid
      abort.signal.addEventListener('abort', () => void api.post(`/api/sessions/${sid}/stop`).catch(() => undefined))
      for (;;) {
        await new Promise((r) => setTimeout(r, POLL_MS))
        if (abort.signal.aborted || ephSid.current !== sid) break
        const r = await toolsChat.read(sid)
        if (r.state === 'running') continue
        answer = r.answer || r.error || ''
        break
      }
      if (ephSid.current === sid) {
        const reply: ChatMessage[] = answer ? [{ role: 'assistant', content: answer, model: t('work.box.label'), created: Date.now() / 1000 }] : []
        setEph((e) => ({ sid, messages: [...(e?.messages || []), user, ...reply] }))
      }
    } catch (e) {
      toast.error(t('kok.talk.failed'), (e as Error).message)
    } finally {
      setBusy(false)
      stop.current = null
      setLive([])
    }
  }

  async function send() {
    const body = text.trim()
    if (!body || !ready || busy) return
    if (tools) return sendTools(body)
    let cid = id
    if (!cid) {
      try {
        cid = (await create.mutateAsync({ mode: advisers ? 'advisers' : 'chat', adviser: pickedAdviser })).id
      } catch {
        return                                   // already shown by the mutation
      }
      open(cid)
    }
    setText('')
    setBusy(true)
    setLive([
      { role: 'user', content: body, model: '', created: Date.now() / 1000 },
      { role: 'assistant', content: '', model: chosen, created: Date.now() / 1000 },
    ])
    const abort = new AbortController()
    stop.current = abort
    try {
      await sendTalk(
        cid,
        body,
        chosen,
        (line) => {
          if (line.queued !== undefined) setWaiting(line.queued)
          if (line.delta) {
            setWaiting(null)
            setLive((l) => l.map((m, i) => (i === l.length - 1 ? { ...m, content: m.content + line.delta } : m)))
          }
          if (line.error) toast.error(t('kok.talk.failed'), line.message)
        },
        abort.signal,
      )
    } catch (e) {
      if ((e as Error).name !== 'AbortError') toast.error(t('kok.talk.failed'), (e as Error).message)
    } finally {
      setBusy(false)
      setWaiting(null)
      stop.current = null
      await qc.invalidateQueries({ queryKey: talkKey })
      setLive([])
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageList id={advisers ? 'advisers' : 'chat'} label={t(advisers ? 'nav.advisers' : 'nav.chat')}>
        <div className="p-2">
          <Button variant="outline" className="w-full justify-start" onClick={() => open(null)}>
            <MessageCirclePlus />
            {t('kok.talk.new')}
          </Button>
        </div>
        <ul className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
          {chats.map((c) => (
            <li key={c.id} className="group relative">
              <button
                type="button"
                onClick={() => open(c.id)}
                aria-current={c.id === id ? 'page' : undefined}
                className={cn('grid w-full gap-0.5 rounded-md px-2.5 py-2 text-left text-sm hover:bg-muted', c.id === id && 'bg-accent text-foreground')}
              >
                <span className="truncate pr-6 font-medium">{c.title === 'New conversation' ? t('kok.talk.untitled') : c.title}</span>
                <span className="text-xs text-muted-foreground">
                  {advisers && `${nameOf(list.find((a) => a.id === c.adviser) || { id: c.adviser, name: c.adviser })} · `}{fmtRelative(c.updated, lang)}
                </span>
              </button>
              <button
                type="button"
                aria-label={t('kok.talk.delete')}
                className="absolute top-2 right-1.5 hidden rounded p-1 text-muted-foreground hover:text-foreground group-hover:block"
                onClick={async () => {
                  if (!(await confirm({ title: t('kok.talk.delete'), description: t('kok.talk.deleteDesc') }))) return
                  hide.mutate(c.id)
                  if (c.id === id) open(null)
                }}
              >
                <Trash2 className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
      </PageList>
      <PageHeader
        title={chat && !tools ? (chat.title === 'New conversation' ? t('kok.talk.untitled') : chat.title) : t(advisers ? 'nav.advisers' : 'nav.chat')}
        description={t(tools ? 'kok.talk.toolsDesc' : advisers ? 'kok.advisers.pageDesc' : 'kok.talk.desc')}
      />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto grid w-full max-w-3xl gap-5 px-4 py-6">
          {messages.length === 0 && advisers && !id ? (
            <AdvisersManager onTalk={(a) => (setAdviser(a), setParams({ a }))} />
          ) : messages.length === 0 ? (
            <EmptyState title={t(tools ? 'kok.talk.toolsEmpty' : 'kok.talk.empty')}
              description={tools ? t('kok.talk.toolsDesc') : models.length ? t('kok.talk.emptyDesc') : t('kok.talk.noModel')} />
          ) : (
            messages.map((m, i) =>
              m.role === 'user' ? (
                <div key={i} className="ml-auto max-w-[85%] rounded-2xl bg-muted px-4 py-2.5 text-[15px] whitespace-pre-wrap">
                  {m.content}
                </div>
              ) : (
                <div key={i} className="grid gap-1">
                  {m.content ? <Markdown>{m.content}</Markdown> : <Spinner />}
                  <span className="text-xs text-muted-foreground">{m.model}</span>
                </div>
              ),
            )
          )}
          {waiting !== null && <p className="text-sm text-muted-foreground">{t('kok.talk.queued', { n: waiting })}</p>}
          <div ref={end} />
        </div>
      </div>
      <div className="mx-auto w-full max-w-3xl px-4 pb-4">
        <div className="relative grid gap-2 rounded-2xl border bg-card p-3 shadow-xs">
          <Textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            minRows={2}
            maxRows={12}
            placeholder={t('kok.talk.placeholder')}
            aria-label={t('kok.talk.placeholder')}
            className="border-0 bg-transparent shadow-none focus-visible:ring-0"
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                void send()
              }
            }}
          />
          {tools && <p className="px-1 text-xs text-muted-foreground">{t('kok.talk.toolsNote')}</p>}
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            {advisers && !id && (
              <Select value={pickedAdviser} onValueChange={setAdviser} aria-label={t('kok.talk.adviser')} placeholder={t('kok.talk.adviser')}
                className="h-8 w-36 shrink-0 sm:w-44" options={list.map((a) => ({ value: a.id, label: nameOf(a) }))} />
            )}
            {!advisers && (
              <Tooltip content={t(talk?.tools ? 'kok.talk.toolsTip' : 'kok.talk.toolsOff')}>
                <button
                  type="button"
                  aria-pressed={tools}
                  disabled={!talk?.tools || busy}
                  data-testid="chat-tools"
                  onClick={() => {
                    if (tools) closeEph()
                    else if (id) open(null)
                    setTools(!tools)
                  }}
                  className={cn('inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium whitespace-nowrap transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50',
                    tools ? 'bg-primary/12 text-primary hover:bg-primary/20' : 'text-muted-foreground hover:bg-accent hover:text-foreground')}
                >
                  <Globe className="size-3.5" /> {t('kok.talk.tools')}
                </button>
              </Tooltip>
            )}
            <Select
              disabled={tools}
              value={chosen}
              onValueChange={(v) => {
                setModel(v)
                localStorage.setItem(MODEL_KEY, v)
              }}
              aria-label={t('kok.talk.model')}
              placeholder={t('kok.talk.model')}
              className="h-8 min-w-40 flex-1 sm:w-56 sm:flex-none"
              options={models.map((m) => ({ value: m.id, label: several ? `${m.id} · ${where(m.machine)}` : m.id }))}
            />
            <div className="ml-auto flex items-center gap-2">
            <VoiceButton onTranscript={(heard) => setText((x) => (x ? `${x} ${heard}` : heard))} draftKey="kokpit-talk" />
            {busy ? (
              <Button size="icon" variant="outline" aria-label={t('kok.talk.stop')} onClick={() => stop.current?.abort()}>
                <Square />
              </Button>
            ) : (
              <Button size="icon" aria-label={t('kok.talk.send')} disabled={!text.trim() || !ready} onClick={() => void send()}>
                <ArrowUp />
              </Button>
            )}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

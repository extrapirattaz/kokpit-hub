// The chats kept from before Chat and Work became one page (/chat?c=<id>), with a model or with an adviser: read, and gone
// on with, by the plain model (no harness, no files). Chat itself is /sessions; a model without tools answers here too
// (direct.ts gives its first message in the page's state). Without a chat asked, the address leads to a new conversation.
// The conversations stay on this server (kokpit.db); dictation goes to the local Whisper.
import * as React from 'react'
import { Navigate, useLocation, useNavigate, useSearchParams } from 'react-router'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowUp, MessageCirclePlus, Square, Trash2 } from 'lucide-react'
import { useLang, useT, type TKey } from '@/i18n'
import { cn } from '@/lib/utils'
import { fmtRelative } from '@/lib/format'
import { Button, Select, Spinner, Textarea, confirm, toast } from '@/components/ui'
import { Markdown } from '@/components/ui/markdown'
import { PageHeader } from '@/components/shell/Page'
import { PageList } from '@/components/shell/PageList'
import { VoiceButton } from '@/features/voice/VoiceButton'
import { useFocusProject } from '@/features/desktop/focus'
import { useCompact } from '@/stores/media'
import { StatsBar } from '@/features/stats/StatsBar'
import { prepareTalk, sendTalk, talkKey, useHideTalk, useMachines, useTalk, useTalkChat, type ChatMessage, type TalkLine } from './api'
import { QuestionCard } from './QuestionCard'
import { questionsIn } from './projectRules'
import { useTopicOf } from './ModeBar'
import { prefillDraft } from '@/pages/sessions/store'
import { ContextMenu } from './ContextMenu'

const MODEL_KEY = 'kokpit-talk-model'

/** What a tool looks up, in a few words: the first of its arguments. */
function lookedUp(about = ''): string {
  try {
    const first = Object.values(JSON.parse(about) as Record<string, unknown>)[0]
    return typeof first === 'string' || typeof first === 'number' ? String(first) : ''
  } catch {
    return ''                                    // cut short by the server: the name of the tool is enough
  }
}

export default function TalkPage() {
  const [params] = useSearchParams()
  const project = useFocusProject() || ''
  const topicOf = useTopicOf()
  const id = params.get('c')
  if (!id) return <Navigate to={`/chat?path=${encodeURIComponent(project && topicOf(project))}&new=1`} replace />
  return <Talk key={id} id={id} />
}

function Talk({ id }: { id: string }) {
  const t = useT()
  const lang = useLang()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const asked = useLocation().state as { say?: string; model?: string } | null
  const { data: talk } = useTalk()
  const { data: chat } = useTalkChat(id)
  const hide = useHideTalk()
  const [model, setModel] = React.useState(() => asked?.model || localStorage.getItem(MODEL_KEY) || '')
  const project = useFocusProject() || ''
  const [text, setText] = React.useState('')
  const [converting, setConverting] = React.useState<[number, number] | null>(null)
  const [looking, setLooking] = React.useState('')
  const [live, setLive] = React.useState<ChatMessage[]>([])
  const [waiting, setWaiting] = React.useState<number | null>(null)
  const [busy, setBusy] = React.useState(false)
  const stop = React.useRef<AbortController | null>(null)
  const end = React.useRef<HTMLDivElement>(null)
  const models = talk?.models || []
  const chosen = asked?.model === model || models.some((m) => m.id === model) ? model : models[0]?.id || ''
  const { data: machines } = useMachines()
  const several = new Set(models.map((m) => m.machine || 'here')).size > 1
  const where = (key = 'here') => machines?.machines.find((x) => x.key === key)?.label || key
  const chats = (talk?.chats || []).filter((c) => (c.project || '') === project || c.id === id)
  const compact = useCompact()
  const messages = [...(chat?.messages || []), ...live]
  const titleOf = (title: string) => (title === 'New conversation' ? t('kok.talk.untitled') : title)
  const topicOf = useTopicOf()
  const continueInChat = () => {
    if (busy || !chat || !messages.length) return
    // Keep an extractive summary local and editable. Never put private messages in a URL or auto-send them.
    const path = project ? topicOf(project) : ''
    const first = messages.findIndex((m) => m.role === 'user')
    const summary = messages.flatMap((m, i) => {
      if (i !== first && i < messages.length - 6) return []
      const body = m.content.trim().replace(/\s+/g, ' ')
      if (!body) return []
      const excerpt = body.length <= 640 ? body : body.slice(0, 360) + ' … ' + body.slice(-240)
      return [m.role + ' › ' + excerpt]
    })
    prefillDraft('new:' + path, [titleOf(chat.title), ...summary].join('\n\n'))
    navigate('/chat?path=' + encodeURIComponent(path) + '&new=1')
  }
  const fresh = () => void navigate('/chat?new=1')

  React.useEffect(() => {
    if (messages.length) end.current?.scrollIntoView({ block: 'end' })
  }, [messages.length, live, converting, looking])

  const onLine = (line: TalkLine) => {
    if (line.queued !== undefined) setWaiting(line.queued)
    if (line.converting) {
      setWaiting(null)
      setConverting(line.converting)
    }
    if (line.tool) setLooking([t(`kok.talk.tool.${line.tool}` as TKey), lookedUp(line.about)].filter(Boolean).join(' : '))
    if (line.delta) {
      setWaiting(null)
      setConverting(null)
      setLooking('')
      setLive((l) => l.map((m, i) => (i === l.length - 1 ? { ...m, content: m.content + line.delta } : m)))
    }
    if (line.error) toast.error(t('kok.talk.failed'), line.message)
  }

  /** Another model in this conversation: it reads a long one again now, and the page says so. */
  async function pick(v: string) {
    setModel(v)
    localStorage.setItem(MODEL_KEY, v)
    setBusy(true)
    const abort = new AbortController()
    stop.current = abort
    try {
      await prepareTalk(id, v, onLine, abort.signal)
    } catch (e) {
      if ((e as Error).name !== 'AbortError') toast.error(t('kok.talk.failed'), (e as Error).message)
    } finally {
      setBusy(false)
      setWaiting(null)
      setConverting(null)
      stop.current = null
    }
  }

  async function send(said = text, by = chosen) {
    const body = said.trim()
    if (!body || !by || busy) return
    if (said === text) setText('')               // an answer pressed on a card leaves what is being typed
    setBusy(true)
    setLive([
      { role: 'user', content: body, model: '', created: Date.now() / 1000 },
      { role: 'assistant', content: '', model: by, created: Date.now() / 1000 },
    ])
    const abort = new AbortController()
    stop.current = abort
    try {
      await sendTalk(id, body, by, onLine, abort.signal)
    } catch (e) {
      if ((e as Error).name !== 'AbortError') {
        toast.error(t('kok.talk.failed'), (e as Error).message)
        setText((typed) => typed || body)      // refused: the message is not lost
      }
    } finally {
      setBusy(false)
      setWaiting(null)
      setConverting(null)
      setLooking('')
      stop.current = null
      await qc.cancelQueries({ queryKey: talkKey })     // a first load still on its way would show the chat without this answer
      await qc.invalidateQueries({ queryKey: talkKey })
      setLive([])
    }
  }

  // the first message, typed in Chat: sent once, then taken out of the page's state (a reload does not send it again)
  const said = React.useRef(false)
  React.useEffect(() => {
    if (!asked?.say || said.current) return
    said.current = true
    void navigate(`/chat?c=${id}`, { replace: true, state: asked.model ? { model: asked.model } : null })
    void send(asked.say, asked.model || chosen)
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageList id="chat" label={t('kok.talk.earlier')}>
        <div className="p-2">
          <Button variant="outline" className="w-full justify-start" onClick={fresh}>
            <MessageCirclePlus />
            {t('kok.talk.new')}
          </Button>
        </div>
        <ul className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
          {chats.map((c) => (
            <li key={c.id} className="group relative">
              <button
                type="button"
                onClick={() => void navigate(`/chat?c=${c.id}`)}
                aria-current={c.id === id ? 'page' : undefined}
                className={cn('grid w-full gap-0.5 rounded-md px-2.5 py-2 text-left text-sm hover:bg-muted', c.id === id && 'bg-accent text-foreground')}
              >
                <span className="truncate pr-6 font-medium pointer-coarse:pr-8">{titleOf(c.title)}</span>
                <span className="text-xs text-muted-foreground">{fmtRelative(c.updated, lang)}</span>
              </button>
              <button
                type="button"
                aria-label={t('kok.talk.delete')}
                className="absolute top-2 right-1.5 hidden rounded p-1 text-muted-foreground hover:text-foreground group-hover:block group-focus-within:block pointer-coarse:top-0.5 pointer-coarse:right-0 pointer-coarse:block pointer-coarse:p-3"
                onClick={async () => {
                  if (!(await confirm({ title: t('kok.talk.delete'), description: t('kok.talk.deleteDesc') }))) return
                  hide.mutate(c.id)
                  if (c.id === id) fresh()
                }}
              >
                <Trash2 className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
      </PageList>
      <PageHeader title={chat ? titleOf(chat.title) : t('nav.chat')} description={t('kok.talk.directDesc')}
        actions={messages.length > 0 && <Button variant="outline" size="sm" title={t('slash.handoff')} disabled={busy} onClick={continueInChat}>{t('common.continue')}</Button>} />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto grid w-full max-w-3xl grid-cols-1 gap-5 px-4 py-6">
          {messages.map((m, i) =>
            m.role === 'user' ? (
              <div key={i} className="ml-auto max-w-[85%] rounded-2xl bg-muted px-4 py-2.5 text-[15px] whitespace-pre-wrap">
                {m.content}
              </div>
            ) : (
              <div key={i} className="grid min-w-0 grid-cols-1 gap-1">
                {m.content ? questionsIn(m.content).map((part, n) =>
                  typeof part === 'string' ? <Markdown key={n}>{part}</Markdown>
                    : <QuestionCard key={n} q={part} onAnswer={i === messages.length - 1 && !busy ? (answer) => void send(answer) : undefined} />) : <Spinner />}
                <span className="text-xs text-muted-foreground">{m.model}</span>
              </div>
            ),
          )}
          {looking && <p className="truncate text-sm text-muted-foreground" role="status">{looking}</p>}
          {converting && (
            <div className="flex items-start gap-3 rounded-lg border bg-card p-3 text-sm" role="status" data-testid="converting">
              <Spinner />
              <div>
                <p className="font-medium">{t('kok.talk.converting')}{converting[1] > 1 && ` ${Math.min(converting[0] + 1, converting[1])}/${converting[1]}`}</p>
                <p className="text-muted-foreground">{t('kok.talk.convertingDesc')}</p>
              </div>
            </div>
          )}
          {waiting !== null && <p className="text-sm text-muted-foreground">{t('kok.talk.queued', { n: waiting })}</p>}
          <StatsBar path={`/api/kokpit/talk/${id}`} model={chosen} running={busy} since={messages.findLast((m) => m.role === 'user')?.created} />
          <div ref={end} />
        </div>
      </div>
      <div className="mx-auto w-full max-w-3xl px-4 pb-4 max-md:px-2 max-md:pb-2">
        <div className="relative grid gap-2 rounded-2xl border bg-card p-3 shadow-xs max-md:gap-1 max-md:p-1.5">
          <Textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            minRows={compact ? 1 : 2}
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
          <div className="flex min-w-0 flex-wrap items-center gap-2 max-md:flex-nowrap max-md:gap-1">
            <Select
              disabled={busy}
              value={chosen}
              onValueChange={(v) => void pick(v)}
              aria-label={t('kok.talk.model')}
              placeholder={t('kok.talk.model')}
              className="h-8 min-w-40 flex-1 max-md:min-w-0 md:w-56 md:flex-none"
              options={models.map((m) => ({ value: m.id, label: [m.name || m.id, several && where(m.machine), m.loaded && t('sessions.model.ready')].filter(Boolean).join(' · ') }))}
            />
            <ContextMenu chat model={chosen} />
            <div className="ml-auto flex items-center gap-2 max-md:gap-1">
              <VoiceButton onTranscript={(heard) => setText((x) => (x ? `${x} ${heard}` : heard))} draftKey="kokpit-talk" />
              {busy ? (
                <Button size="icon" variant="outline" aria-label={t('kok.talk.stop')} onClick={() => stop.current?.abort()}>
                  <Square />
                </Button>
              ) : (
                <Button size="icon" aria-label={t('kok.talk.send')} disabled={!text.trim() || !chosen} onClick={() => void send()}>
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

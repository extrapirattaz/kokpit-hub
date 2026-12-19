// Talk (/chat): the owner talks with the local models, like the members do from their phone, without tools: Chat,
// Work, Code or an adviser. The conversations stay on this server (kokpit.db); dictation goes to the local Whisper.
import * as React from 'react'
import { useSearchParams } from 'react-router'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowUp, MessageCirclePlus, Square, Trash2 } from 'lucide-react'
import { useLang, useT, type TKey } from '@/i18n'
import { cn } from '@/lib/utils'
import { fmtRelative } from '@/lib/format'
import { Button, EmptyState, Select, Spinner, Textarea, confirm, toast } from '@/components/ui'
import { Markdown } from '@/components/ui/markdown'
import { PageHeader } from '@/components/shell/Page'
import { PageList } from '@/components/shell/PageList'
import { VoiceButton } from '@/features/voice/VoiceButton'
import { sendTalk, talkKey, useHideTalk, useMachines, useNewTalk, useTalk, useTalkChat, type ChatMessage } from './api'

const MODES = ['chat', 'work', 'code'] as const
const MODEL_KEY = 'kokpit-talk-model'
const HARNESS_KEY = 'kokpit-talk-harness'

export default function TalkPage() {
  const t = useT()
  const lang = useLang()
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const id = params.get('c')
  const { data: talk } = useTalk()
  const { data: chat } = useTalkChat(id)
  const create = useNewTalk()
  const hide = useHideTalk()
  const [mode, setMode] = React.useState<string>('chat')
  const [adviser, setAdviser] = React.useState('')
  const [model, setModel] = React.useState(() => localStorage.getItem(MODEL_KEY) || '')
  const [picked, setPicked] = React.useState(() => localStorage.getItem(HARNESS_KEY) || '')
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
  const harness = picked === 'hermes' && talk?.hermes ? 'hermes' : ''
  const ready = !!(harness || chosen)
  const messages = [...(chat?.messages || []), ...live]

  React.useEffect(() => {
    end.current?.scrollIntoView({ block: 'end' })
  }, [messages.length, live])

  // the lines being written belong to the chat on screen: another chat starts without them
  const open = (c: string | null) => {
    setLive([])
    setParams(c ? { c } : {}, { replace: false })
  }

  async function send() {
    const body = text.trim()
    if (!body || !ready || busy) return
    let cid = id
    if (!cid) {
      try {
        cid = (await create.mutateAsync({ mode: adviser ? 'advisers' : mode, adviser })).id   // an adviser has its own mode
      } catch {
        return                                   // already shown by the mutation
      }
      open(cid)
    }
    setText('')
    setBusy(true)
    setLive([
      { role: 'user', content: body, model: '', created: Date.now() / 1000 },
      { role: 'assistant', content: '', model: harness || chosen, created: Date.now() / 1000 },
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
        harness,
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
      <PageList id="chat" label={t('nav.chat')}>
        <div className="p-2">
          <Button variant="outline" className="w-full justify-start" onClick={() => open(null)}>
            <MessageCirclePlus />
            {t('kok.talk.new')}
          </Button>
        </div>
        <ul className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
          {(talk?.chats || []).map((c) => (
            <li key={c.id} className="group relative">
              <button
                type="button"
                onClick={() => open(c.id)}
                aria-current={c.id === id ? 'page' : undefined}
                className={cn('grid w-full gap-0.5 rounded-md px-2.5 py-2 text-left text-sm hover:bg-muted', c.id === id && 'bg-accent text-foreground')}
              >
                <span className="truncate pr-6 font-medium">{c.title === 'New conversation' ? t('kok.talk.untitled') : c.title}</span>
                <span className="text-xs text-muted-foreground">
                  {t(`kok.feature.${c.mode}` as TKey)} · {fmtRelative(c.updated, lang)}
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
      <PageHeader title={chat ? (chat.title === 'New conversation' ? t('kok.talk.untitled') : chat.title) : t('nav.chat')} description={t('kok.talk.desc')} />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto grid w-full max-w-3xl gap-5 px-4 py-6">
          {messages.length === 0 ? (
            <EmptyState title={t('kok.talk.empty')} description={models.length ? t('kok.talk.emptyDesc') : t('kok.talk.noModel')} />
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
          {harness === 'hermes' && <p className="px-1 text-xs text-muted-foreground">{t('kok.talk.hermesNote')}</p>}
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            {!id && (
              <Select value={mode} onValueChange={setMode} aria-label={t('kok.talk.mode')} className="h-8 w-24 shrink-0 sm:w-32" options={MODES.map((m) => ({ value: m, label: t(`kok.feature.${m}` as TKey) }))} />
            )}
            {!id && !!talk?.advisers.length && (
              <Select value={adviser || 'none'} onValueChange={(v) => setAdviser(v === 'none' ? '' : v)} aria-label={t('kok.talk.adviser')} className="h-8 w-32 shrink-0 sm:w-40"
                options={[{ value: 'none', label: t('kok.talk.noAdviser') }, ...talk.advisers.map((a) => ({ value: a.id, label: a.name }))]} />
            )}
            {talk?.hermes && (
              <Select
                value={harness || 'direct'}
                onValueChange={(v) => {
                  setPicked(v)
                  localStorage.setItem(HARNESS_KEY, v)
                }}
                aria-label={t('kok.talk.harness')}
                className="h-8 w-28 shrink-0 sm:w-36"
                options={[{ value: 'direct', label: t('kok.talk.direct') }, { value: 'hermes', label: 'Hermès' }]}
              />
            )}
            <Select
              disabled={!!harness}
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

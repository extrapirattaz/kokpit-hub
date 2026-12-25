// Chat (/chat): the owner talks with the local models, the plain model and nothing else; "Tools and Internet" turns
// a chat into an ephemeral one in a sandbox (searches, commands, files to download) that leaves nothing once closed.
// Advisers (/advisers, `advisers`): the same page, the conversations with an adviser and the advisers themselves. An
// adviser reads the Internet; allowed to (the switch under the conversation), it prepares screens for the owner
// (prepared.ts). One click makes any of them an agent (AgentMaker.tsx).
// In a project (projectMode.ts) both show its conversations only, and two more advisers know it: one takes care of the
// ideas and asks questions shown as cards (QuestionCard.tsx), one answers about the project.
// The conversations stay on this server (kokpit.db); dictation goes to the local Whisper.
import * as React from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowUp, Bot, Download, Globe, MessageCirclePlus, MousePointerClick, Square, Trash2, UsersRound } from 'lucide-react'
import { useLang, useT, type TKey } from '@/i18n'
import { cn } from '@/lib/utils'
import { fmtBytes, fmtRelative } from '@/lib/format'
import { Button, EmptyState, Select, Spinner, Textarea, Tooltip, confirm, toast } from '@/components/ui'
import { Markdown } from '@/components/ui/markdown'
import { api } from '@/lib/api'
import { PageHeader } from '@/components/shell/Page'
import { PageList } from '@/components/shell/PageList'
import { VoiceButton } from '@/features/voice/VoiceButton'
import { prepareTalk, sendTalk, talkKey, toolsChat, useHideTalk, useMachines, useNewTalk, useTalk, useTalkChat, type BoxFile, type ChatMessage, type TalkLine } from './api'
import { AgentAvatarIcon } from '@/features/agents/Avatar'
import { AdvisersManager, AdviserTiles, useAdviserName, useAdviserText } from './AdvisersManager'
import { AgentMaker, useAdviserAgent, type AgentDraft } from './AgentMaker'
import { QuestionCard } from './QuestionCard'
import { questionsIn } from './projectRules'
import { useTopicOf } from './ModeBar'
import { useCompact } from '@/stores/media'
import { useFocusProject } from '@/features/desktop/focus'
import { askModel } from './link'
import { ContextMenu } from './ContextMenu'
import { StatsBar } from '@/features/stats/StatsBar'
import { clearPrepared, prepareConversation, installUrl, preparedFor, type TalkAction } from './prepared'

const MODEL_KEY = 'kokpit-talk-model'
const CONTROL_KEY = 'kokpit-adviser-control'
const POLL_MS = 1500
/** The screens an adviser may show (server kokpit_tools.SCREENS). */
const SCREENS: Record<string, string> = { home: '/', overview: '/overview', connection: '/connection', chat: '/chat', sessions: '/sessions', agents: '/agents', advisers: '/advisers', 'local-models': '/local-models', machines: '/machines', files: '/files', connectors: '/connectors', plugins: '/connectors?tab=plugins', skills: '/connectors?tab=skills', mcp: '/connectors?tab=mcp', telegram: '/connectors?tab=messaging&app=telegram', discord: '/connectors?tab=messaging&app=discord', whatsapp: '/connectors?tab=messaging&app=whatsapp', people: '/people', settings: '/settings' }
const CHIP = 'inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium whitespace-nowrap transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50'

/** What a tool looks up, in a few words: the first of its arguments. */
function lookedUp(about = ''): string {
  try {
    const first = Object.values(JSON.parse(about) as Record<string, unknown>)[0]
    return typeof first === 'string' || typeof first === 'number' ? String(first) : ''
  } catch {
    return ''                                    // cut short by the server: the name of the tool is enough
  }
}

/** What is being typed in a new conversation, per project: changing tab or page does not lose it. */
const drafts = new Map<string, string>()

/** Asked anew from a menu (`fresh`, ModeBar.tsx), the page starts over even when it is the one on screen. */
export default function TalkPage(props: { advisers?: boolean }) {
  const fresh = (useLocation().state as { fresh?: number } | null)?.fresh
  const last = React.useRef(fresh)
  if (fresh) last.current = fresh                // the page's own addresses do not carry it: they change nothing
  return <Talk key={last.current} {...props} />
}

function Talk({ advisers = false }: { advisers?: boolean }) {
  const t = useT()
  const lang = useLang()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const [prepared] = React.useState(() => (advisers ? null : preparedFor('chat')))
  React.useEffect(clearPrepared, [])
  const id = params.get('c')
  const { data: talk } = useTalk()
  const { data: chat } = useTalkChat(id)
  const create = useNewTalk()
  const nameOf = useAdviserName()
  const textOf = useAdviserText()
  const hide = useHideTalk()
  const adviser = params.get('a') || ''
  const [model, setModel] = React.useState(() => (prepared?.mode === 'chat' && prepared.model) || localStorage.getItem(MODEL_KEY) || '')
  // the ephemeral chat with tools: only in this page's memory, its sandbox closed with it
  const [tools, setTools] = React.useState(prepared?.mode === 'sandbox')
  // the harness and the model an adviser picked for it; without them, the server's Work model
  const [box, setBox] = React.useState(() => (prepared?.mode === 'sandbox' ? { model: prepared.model, harness: prepared.harness } : null))
  const [eph, setEph] = React.useState<{ sid: string; messages: ChatMessage[]; files: BoxFile[] } | null>(null)
  const ephSid = React.useRef('')
  const ephGen = React.useRef(0)            // a chat closed while its first message is on the way
  const project = useFocusProject() || ''
  const topicOf = useTopicOf()
  const draftKey = `${project}:${advisers}`
  const [text, setText] = React.useState(prepared?.message || drafts.get(draftKey) || '')
  React.useEffect(() => void drafts.set(draftKey, text), [draftKey, text])
  // an answer that ends after the page was left moves nothing on the screen
  const here = React.useRef(true)
  React.useEffect(() => {
    here.current = true
    return () => void (here.current = false)
  }, [])
  const [control, setControl] = React.useState(() => localStorage.getItem(CONTROL_KEY) === '1')
  const [converting, setConverting] = React.useState<[number, number] | null>(null)
  const [looking, setLooking] = React.useState('')
  const [agent, setAgent] = React.useState<AgentDraft | null>(null)
  const [newAdviser, setNewAdviser] = React.useState<{ name: string; text: string } | null>(null)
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
  const list = [...(project ? talk?.helpers || [] : []), ...(talk?.advisers || [])]
  const pickedAdviser = advisers ? (list.some((a) => a.id === adviser) ? adviser : '') : ''
  const ready = tools ? !!talk?.tools : !!chosen && (!advisers || !!id || !!pickedAdviser)
  const chats = (talk?.chats || []).filter((c) => (c.mode === 'advisers') === advisers && (c.project || '') === project)
  const compact = useCompact()
  const talkingTo = advisers ? list.find((a) => a.id === (id ? chat?.adviser : pickedAdviser)) : undefined
  const { go: toAgent, making } = useAdviserAgent(project)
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
    if (messages.length) end.current?.scrollIntoView({ block: 'end' })
  }, [messages.length, live, converting, looking])

  // the lines being written belong to the chat on screen: another chat starts without them
  const open = (c: string | null) => {
    setLive([])
    closeEph()
    if (c) setTools(false)
    setNewAdviser(null)
    setParams(c ? { c } : talkingTo ? { a: talkingTo.id } : {}, { replace: false })
  }

  const talkTo = (a: string) => setParams(a ? { a } : {})

  async function sendTools(body: string) {
    setText('')
    setBusy(true)
    const user: ChatMessage = { role: 'user', content: body, model: '', created: Date.now() / 1000 }
    setLive([user, { role: 'assistant', content: '', model: t('work.box.label'), created: Date.now() / 1000 }])
    const abort = new AbortController()
    stop.current = abort
    let answer = ''
    let files: BoxFile[] = []
    const gen = ephGen.current
    try {
      const { sid } = await toolsChat.send(body, ephSid.current, box)
      if (gen !== ephGen.current) return void toolsChat.close(sid)     // closed meanwhile: its sandbox goes too
      ephSid.current = sid
      abort.signal.addEventListener('abort', () => void api.post(`/api/sessions/${sid}/stop`).catch(() => undefined))
      for (;;) {
        await new Promise((r) => setTimeout(r, POLL_MS))
        if (abort.signal.aborted || ephSid.current !== sid) break
        const r = await toolsChat.read(sid)
        if (r.state === 'running') continue
        answer = r.answer || r.error || ''
        files = r.files || []
        break
      }
      if (ephSid.current === sid) {
        const reply: ChatMessage[] = answer ? [{ role: 'assistant', content: answer, model: t('work.box.label'), created: Date.now() / 1000 }] : []
        setEph((e) => ({ sid, messages: [...(e?.messages || []), user, ...reply], files }))
      }
    } catch (e) {
      toast.error(t('kok.talk.failed'), (e as Error).message)
    } finally {
      setBusy(false)
      stop.current = null
      setLive([])
    }
  }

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

  /** What the adviser prepared, once its answer is complete. Nothing is sent: the owner presses the button. */
  function run(a: TalkAction) {
    if (a.do === 'screen' && a.screen === 'project') return void navigate(project ? `/project/${project}` : '/project')
    if (a.do === 'screen') return void (SCREENS[a.screen] && navigate(SCREENS[a.screen]))
    if (a.do === 'model') return void askModel(a, t)
    if (a.do === 'install') return void navigate(installUrl(a))
    toast.info(t('kok.talk.prepared'))
    if (a.do === 'agent') setAgent({ display: a.name, mission: a.text })
    else if (a.do === 'adviser') {
      open(null)
      setNewAdviser({ name: a.name, text: a.text })
    } else if (a.do === 'conversation') navigate(prepareConversation({ ...a, topic: project && topicOf(project) }))
  }

  /** Another model in this conversation: it reads a long one again now, and the page says so. */
  async function pick(v: string) {
    setModel(v)
    localStorage.setItem(MODEL_KEY, v)
    if (!id || tools) return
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

  async function send(said = text) {
    const body = said.trim()
    if (!body || !ready || busy) return
    if (tools) return sendTools(body)
    let cid = id
    if (!cid) {
      try {
        cid = (await create.mutateAsync({ mode: advisers ? 'advisers' : 'chat', adviser: pickedAdviser, project })).id
      } catch {
        return                                   // already shown by the mutation
      }
      open(cid)
    }
    if (said === text) setText('')               // an answer pressed on a card leaves what is being typed
    setBusy(true)
    setLive([
      { role: 'user', content: body, model: '', created: Date.now() / 1000 },
      { role: 'assistant', content: '', model: chosen, created: Date.now() / 1000 },
    ])
    const abort = new AbortController()
    stop.current = abort
    const todo: TalkAction[] = []
    try {
      await sendTalk(
        cid,
        body,
        chosen,
        (line) => {
          if (line.action) todo.push(line.action)
          onLine(line)
        },
        abort.signal,
        advisers && control,
      )
    } catch (e) {
      if ((e as Error).name !== 'AbortError') toast.error(t('kok.talk.failed'), (e as Error).message)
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
    const last = todo.at(-1)                     // one screen at a time: the last one it asked for
    if (last && here.current && !abort.signal.aborted) run(last)
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageList id={advisers ? 'advisers' : 'chat'} label={t(advisers ? (project ? 'nav.helpers' : 'nav.advisers') : 'nav.chat')}>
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
                <span className="truncate pr-6 font-medium pointer-coarse:pr-8">{c.title === 'New conversation' ? t('kok.talk.untitled') : c.title}</span>
                <span className="text-xs text-muted-foreground">
                  {advisers && `${nameOf(list.find((a) => a.id === c.adviser) || { id: c.adviser, name: c.adviser })} · `}{fmtRelative(c.updated, lang)}
                </span>
              </button>
              <button
                type="button"
                aria-label={t('kok.talk.delete')}
                className="absolute top-2 right-1.5 hidden rounded p-1 text-muted-foreground hover:text-foreground group-hover:block pointer-coarse:top-0.5 pointer-coarse:right-0 pointer-coarse:block pointer-coarse:p-3"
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
        title={chat && !tools ? (chat.title === 'New conversation' ? t('kok.talk.untitled') : chat.title) : t(advisers ? (project ? 'nav.helpers' : 'nav.advisers') : 'nav.chat')}
        description={t(tools ? 'kok.talk.toolsDesc' : advisers ? (project ? 'kok.helper.pageDesc' : 'kok.advisers.pageDesc') : project ? 'kok.helper.chatDesc' : 'kok.talk.desc')}
        leading={talkingTo && <AgentAvatarIcon avatar={talkingTo.avatar} size={32} animate={busy} />}
        actions={talkingTo && (
          <Button size="sm" variant="outline" title={t('kok.advisers.agentTip')} loading={making === talkingTo.id} onClick={() => void toAgent(talkingTo)}>
            <Bot /> <span className="max-sm:hidden">{t('kok.advisers.agent')}</span>
          </Button>
        )}
      />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto grid w-full max-w-3xl grid-cols-1 gap-5 px-4 py-6">
          {messages.length === 0 && talkingTo ? (
            <div className="grid justify-items-center gap-3 py-10 text-center" data-testid="adviser-hello">
              <AgentAvatarIcon avatar={talkingTo.avatar} size={96} animate />
              <h2 className="text-lg font-semibold">{nameOf(talkingTo)}</h2>
              <p className="max-w-lg text-sm text-muted-foreground">{textOf(talkingTo)}</p>
              {!id && (
                <Button size="sm" variant="ghost" onClick={() => talkTo('')}>
                  <UsersRound /> {t('kok.advisers.all')}
                </Button>
              )}
            </div>
          ) : messages.length === 0 && advisers && !id && project ? (
            <AdviserTiles project={project} onTalk={talkTo} />
          ) : messages.length === 0 && advisers && !id ? (
            <AdvisersManager key={newAdviser?.name || ''} draft={newAdviser} onAgent={(a) => void toAgent(a)} making={making} onTalk={talkTo} />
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
                <div key={i} className="relative grid min-w-0 grid-cols-1 gap-1">
                  {talkingTo && <AgentAvatarIcon avatar={talkingTo.avatar} size={28} className="absolute top-0 -left-10 max-lg:hidden" />}
                  {m.content ? questionsIn(m.content).map((part, n) =>
                    typeof part === 'string' ? <Markdown key={n}>{part}</Markdown>
                      : <QuestionCard key={n} q={part} onAnswer={i === messages.length - 1 && !busy ? (answer) => void send(answer) : undefined} />) : <Spinner />}
                  <span className="text-xs text-muted-foreground">{m.model}</span>
                </div>
              ),
            )
          )}
          {tools && !busy && !!eph?.files.length && (
            <div className="grid gap-1.5 rounded-lg border p-3" data-testid="box-files">
              <p className="text-xs text-muted-foreground">{t('kok.talk.files')}</p>
              <div className="flex flex-wrap gap-2">
                {eph.files.map((f) => (
                  <Button key={f.path} size="sm" variant="outline" asChild>
                    <a href={toolsChat.fileUrl(eph.sid, f.path)} download>
                      <Download /> <span className="max-w-56 truncate">{f.path}</span> <span className="text-xs text-muted-foreground">{fmtBytes(f.size)}</span>
                    </a>
                  </Button>
                ))}
              </div>
            </div>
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
          {id && !tools && <StatsBar path={`/api/kokpit/talk/${id}`} model={chosen} running={busy} since={messages.findLast((m) => m.role === 'user')?.created} />}
          <div ref={end} />
        </div>
      </div>
      {/* a phone on the list of the advisers: the whole screen for it, one is picked there first */}
      {!(compact && advisers && !id && !pickedAdviser) && <div className="mx-auto w-full max-w-3xl px-4 pb-4 max-md:px-2 max-md:pb-2">
        <div className="relative grid gap-2 rounded-2xl border bg-card p-3 shadow-xs max-md:gap-1 max-md:p-1.5">
          <Textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            minRows={compact ? 1 : 2}
            maxRows={12}
            placeholder={t(pickedAdviser === 'idea' && project && !id ? 'kok.helper.ideaPlaceholder' : 'kok.talk.placeholder')}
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
          <div className="flex min-w-0 flex-wrap items-center gap-2 max-md:flex-nowrap max-md:gap-1">
            {advisers && !id && !compact && (
              <Select value={pickedAdviser} onValueChange={talkTo} aria-label={t('kok.talk.adviser')} placeholder={t('kok.talk.adviser')}
                className="h-8 w-36 shrink-0 sm:w-44" options={list.map((a) => ({ value: a.id, label: nameOf(a) }))} />
            )}
            {advisers && (
              <Tooltip content={t('kok.advisers.controlTip')}>
                <button
                  type="button"
                  aria-pressed={control}
                  data-testid="adviser-control"
                  onClick={() => {
                    localStorage.setItem(CONTROL_KEY, control ? '0' : '1')
                    setControl(!control)
                  }}
                  className={cn(CHIP, control ? 'bg-primary/12 text-primary hover:bg-primary/20' : 'text-muted-foreground hover:bg-accent hover:text-foreground')}
                >
                  <MousePointerClick className="size-3.5 max-md:size-4" /> <span className="max-md:sr-only">{t('kok.advisers.control')}</span>
                </button>
              </Tooltip>
            )}
            {!advisers && (!project || tools) && (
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
                    setBox(null)
                  }}
                  className={cn(CHIP, tools ? 'bg-primary/12 text-primary hover:bg-primary/20' : 'text-muted-foreground hover:bg-accent hover:text-foreground')}
                >
                  <Globe className="size-3.5 max-md:size-4" /> <span className="max-md:sr-only">{t('kok.talk.tools')}</span>
                </button>
              </Tooltip>
            )}
            <Select
              disabled={tools || busy}
              value={tools && box ? box.model : chosen}
              onValueChange={(v) => void pick(v)}
              aria-label={t('kok.talk.model')}
              placeholder={t('kok.talk.model')}
              className="h-8 min-w-40 flex-1 max-md:min-w-0 md:w-56 md:flex-none"
              options={tools && box ? [{ value: box.model, label: `${box.harness} · ${box.model}` }]
                : models.map((m) => ({ value: m.id, label: several ? `${m.name || m.id} · ${where(m.machine)}` : m.name || m.id }))}
            />
            <ContextMenu chat model={tools && box ? box.model : chosen} />
            <div className="ml-auto flex items-center gap-2 max-md:gap-1">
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
      </div>}
      <AgentMaker open={!!agent} onOpenChange={(o) => !o && setAgent(null)} initial={agent} project={project} />
    </div>
  )
}

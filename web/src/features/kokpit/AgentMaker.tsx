// Kokpit's agent maker. "Create an agent": a name, its brain (a local model of this server), what it may reach, and
// its mission if the owner already has one. The agent is made empty (no role: agents.MANAGER_NEW); the mission, sent as
// its first message, has it write its own role, its schedules ("every morning at 8") and its first skills, then its
// conversation opens. Without a mission it asks in that conversation. Skills (skills/<name>/SKILL.md of its folder)
// are written and improved by the agent itself (agents.SKILLS_NOTE), as the Hermes agent does.
// The home lists the agents: what each does, whether it works now, its next run and how many skills it has.
import * as React from 'react'
import { Link, useNavigate } from 'react-router'
import { Bot, Dices, Plus, Sparkles } from 'lucide-react'
import { useLang, useT } from '@/i18n'
import { errorMessage, isApiError } from '@/lib/api'
import { agentRoute, useAgents, useCreateAgent, useCreateProject, useCreateTopic, useRunAgent, useSaveSettings, useSettings, useWorkspace, useChatModels } from '@/lib/queries'
import type { Agent, AgentAvatar, AgentInput } from '@/lib/types'
import { SLUG_RE, slugify } from '@/lib/utils'
import { fmtRelative } from '@/lib/format'
import { Button, Card, FormField, Input, Select, Sheet, SheetBody, SheetContent, SheetDescription, SheetHeader, SheetTitle, StatusDot, Switch, Textarea, toast } from '@/components/ui'
import { Callout } from '@/features/common'
import { AgentAvatarIcon, randomAvatar } from '@/features/agents/Avatar'
import { FolderInputField } from '@/features/agents/folders'
import { statusOf } from '@/features/agents/parts'
import { useAdviserName } from './AdvisersManager'
import { useKno, useMachines, type AdviserFace } from './api'

// shortcut: measured on 16/12/2026 with Claude Code on Ollama 0.40 (gpt-oss calls its tools, qwen3-coder:30b writes
// them as text); the first one installed is picked, the owner can take any other. Update when another model is tried.
const AGENT_BRAINS = ['ollama/gpt-oss:120b', 'ollama/gpt-oss:20b']
const WEB_TOOLS = ['WebFetch', 'WebSearch']
// a workspace with no topic yet (a new server): the agents get a project of their own, made when the owner clicks
/** Where the first agent goes when there is no topic for it yet: made with it. */
const newHome = (project?: string | null) => ({ project: project || 'agents', topic: 'general', path: `projects/${project || 'agents'}/topics/general` })

type Access = { internet: boolean; browser: boolean; ask: boolean; devices: string[] }

/** The body of POST /api/agents for these choices (exported for its test). */
export function agentBody(o: { where: string; display: string; avatar: AgentAvatar; brain: string; access: Access; folder?: string; role?: string; name?: string }): AgentInput {
  const { internet, browser, ask, devices } = o.access
  return {
    topic_path: o.where,
    name: o.name || slugify(o.display).slice(0, 48),
    display_name: o.display.trim(),
    folder: (o.folder || '').trim(),
    description: o.role || '',
    avatar: o.avatar,
    model: o.brain ? (/^(ollama|delta|llamacpp|sglang|vllm|dwarfstar)\//.test(o.brain) ? o.brain : `ollama/${o.brain}`) : '',
    // Kokpit: an agent always works on the computer itself, never in a sandbox
    sandbox: false,
    disallowed_tools: internet ? [] : WEB_TOOLS,
    ...(browser ? { browser: { enabled: true } } : {}),
    devices,
    approvals: ask,
  }
}

function Row({ title, hint, checked, onChange, id }: { title: string; hint: string; checked: boolean; onChange: (v: boolean) => void; id: string }) {
  return (
    // the label names the switch without wrapping it: a click inside a label bound to it would toggle it twice
    <div className="flex items-start justify-between gap-4 py-2.5">
      <label htmlFor={id} className="grid cursor-pointer gap-0.5">
        <span className="text-sm font-medium">{title}</span>
        <span className="text-xs text-muted-foreground">{hint}</span>
      </label>
      <Switch id={id} checked={checked} onCheckedChange={onChange} data-testid={id} />
    </div>
  )
}

export type AgentDraft = { display: string; mission: string }
const FREE: Access = { internet: true, browser: false, ask: false, devices: [] }

/** Where an agent can live (the topics of `project`, else of every one), the brains it can have, and `make`. */
function useMaker(project?: string | null) {
  const t = useT()
  const { data: ws } = useWorkspace()
  const { data: chatModels } = useChatModels()
  const { data: settings } = useSettings()
  const saveSettings = useSaveSettings()
  const create = useCreateAgent()
  const newProject = useCreateProject()
  const newTopic = useCreateTopic()
  const topics = React.useMemo(() => {
    const all = (ws?.projects || []).filter((p) => p.name !== 'system' && (!project || p.name === project)).flatMap((p) => p.topics.map((x) => ({ value: `projects/${p.name}/topics/${x.name}`, label: `${p.name} / ${x.name}` })))
    return all.length || !ws ? all : [{ value: newHome(project).path, label: project ? `${project} / general` : t('kok.agents.newHome') }]
  }, [ws, t, project])
  // The model includes its serving backend and is compatible with the selected harness.
  const brains = React.useMemo(() => (chatModels?.models || []).filter((m) => !m.missing && !/embed|rerank|ocr/i.test(m.id)).map((m) => m.id), [chatModels])
  return {
    topics,
    brains,
    /** already in memory */
    ready: new Set((chatModels?.models || []).filter((m) => m.loaded).map((m) => m.id)),
    home: (topics.find((x) => x.value === 'projects/general/topics/inbox') || topics[0])?.value || '',
    brain: AGENT_BRAINS.find((b) => brains.includes(b)) || brains[0] || '',
    busy: create.isPending || saveSettings.isPending || newProject.isPending || newTopic.isPending,
    make: async (body: Parameters<typeof agentBody>[0]) => {
      if (settings && !settings.agents_page) await saveSettings.mutateAsync({ agents_page: true })
      const home = newHome(project)
      if (body.where === home.path && !ws?.projects.some((p) => p.name === home.project && p.topics.some((x) => x.name === home.topic))) {
        if (!ws?.projects.some((p) => p.name === home.project)) await newProject.mutateAsync({ name: home.project })
        await newTopic.mutateAsync({ project: home.project, name: home.topic })
      }
      return create.mutateAsync(agentBody(body))
    },
  }
}

/** One click makes a helper an agent of this project (its role, its face) and opens it; already made, it opens it.
 *  `go` is undefined until the agents and the project are known. */
export function useAdviserAgent(project?: string | null) {
  const t = useT()
  const navigate = useNavigate()
  const nameOf = useAdviserName()
  const maker = useMaker(project)
  const { data: agents } = useAgents()
  const [making, setMaking] = React.useState('')
  const go = async (a: AdviserFace) => {
    if (making) return
    const display = nameOf(a)
    const name = slugify(display).slice(0, 48) || a.id
    const there = agents?.agents.find((x) => x.name === name && `projects/${x.project}/topics/${x.topic}` === maker.home)
    if (there) return void navigate(agentRoute(there))
    setMaking(a.id)
    try {
      const made = await maker.make({ where: maker.home, name, display, avatar: a.avatar, brain: maker.brain, access: FREE, role: a.role })
      toast.success(t('kok.advisers.made', { name: display }), t('kok.advisers.madeDesc'))
      void navigate(agentRoute(made))
    } catch (e) {
      toast.error(t('kok.advisers.notMade'), errorMessage(e))
    } finally {
      setMaking('')
    }
  }
  return { go: maker.home && agents ? go : undefined, making }
}

/** `initial`: what an adviser, or its card, already knows of the agent. */
export function AgentMaker({ open, onOpenChange, initial, project }: { open: boolean; onOpenChange: (o: boolean) => void; initial?: AgentDraft | null; /** made in this project */ project?: string | null }) {
  const t = useT()
  const navigate = useNavigate()
  const { data: machines } = useMachines()
  const { data: kno } = useKno()
  const { data: settings } = useSettings()
  const run = useRunAgent()
  const { topics, brains, ready, home, brain: best, make, busy: making } = useMaker(project)
  const devices = (machines?.machines || []).filter((m) => m.kind === 'device')
  const [display, setDisplay] = React.useState('')
  const [avatar, setAvatar] = React.useState<AgentAvatar>(() => randomAvatar())
  const [where, setWhere] = React.useState('')
  const [folder, setFolder] = React.useState('')
  const [brain, setBrain] = React.useState('')
  const [mission, setMission] = React.useState('')
  const [access, setAccess] = React.useState<Access>(FREE)
  const [error, setError] = React.useState('')
  React.useEffect(() => {
    if (!open || !initial) return
    setDisplay(initial.display)
    setMission(initial.mission)
  }, [open, initial])
  React.useEffect(() => {
    if (!topics.some((x) => x.value === where) && topics.length) setWhere(home)
  }, [where, topics, home])
  React.useEffect(() => {
    if (!brain && best) setBrain(best)
  }, [brain, best])
  const set = (k: keyof Access) => (v: boolean) => setAccess((a) => ({ ...a, [k]: v }))
  const slug = slugify(display).slice(0, 48)
  const ok = !!where && !!display.trim() && SLUG_RE.test(slug) && !!brain
  const busy = making || run.isPending

  const go = async () => {
    setError('')
    try {
      const a = await make({ where, display, avatar, brain, access, folder })
      // its first message: the agent sets itself up (role, schedules, skills) in its own conversation
      if (mission.trim()) await run.mutateAsync({ path: a.path, text: mission.trim() })
      onOpenChange(false)
      navigate(agentRoute(a))
    } catch (e) {
      setError(isApiError(e) && e.code === 'exists' ? t('agents.create.exists') : errorMessage(e))
    }
  }

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="md:w-[560px]" data-testid="kok-agent-maker">
        <SheetHeader>
          <SheetTitle>{t('kok.agents.makeTitle')}</SheetTitle>
          <SheetDescription>{t('kok.agents.makeDesc')}</SheetDescription>
        </SheetHeader>
        <SheetBody>
          <form className="grid gap-5" onSubmit={(e) => (e.preventDefault(), ok && !busy && go())}>
            <div className="flex items-end gap-3">
              <AgentAvatarIcon avatar={avatar} size={48} animate />
              <FormField label={t('agents.create.name')} className="min-w-0 flex-1" error={display.trim() && !SLUG_RE.test(slug) ? t('agents.create.nameLatin') : undefined}>
                <Input value={display} onChange={(e) => setDisplay(e.target.value)} maxLength={60} placeholder={t('kok.agents.namePlaceholder')} autoFocus data-testid="kok-agent-name" />
              </FormField>
              <Button type="button" variant="outline" size="icon" onClick={() => setAvatar(randomAvatar())} aria-label={t('agents.avatar.random')} title={t('agents.avatar.random')}>
                <Dices />
              </Button>
            </div>
            <div className="grid items-start gap-3 sm:grid-cols-2">
              <FormField label={t('kok.agents.brain')} hint={t('kok.agents.brainHint')}>
                <Select value={brain || undefined} onValueChange={setBrain} placeholder={t('kok.agents.noBrain')} options={brains.map((m) => ({ value: m, label: ready.has(m) ? `${m} · ${t('sessions.model.ready')}` : m }))} disabled={!brains.length} aria-label={t('kok.agents.brain')} />
              </FormField>
              <FormField label={t('kok.agents.where')}>
                <Select value={where || undefined} onValueChange={setWhere} options={topics} aria-label={t('kok.agents.where')} />
              </FormField>
            </div>
            <FolderInputField project={where.split('/')[1] || ''} value={folder} onChange={setFolder} />
            <FormField label={t('kok.agents.mission')} hint={t('kok.agents.missionHint')}>
              <Textarea minRows={4} maxRows={12} value={mission} onChange={(e) => setMission(e.target.value)} placeholder={t('kok.agents.missionPlaceholder')} data-testid="kok-agent-mission" />
            </FormField>
            <fieldset className="grid">
              <legend className="mb-1 text-sm font-medium">{t('kok.agents.access')}</legend>
              <div className="divide-y rounded-lg border px-3">
                <Row id="kok-acc-internet" title={t('kok.agents.internet')} hint={t('kok.agents.internetHint')} checked={access.internet} onChange={set('internet')} />
                {settings?.browser_feature && <Row id="kok-acc-browser" title={t('kok.agents.browser')} hint={t('kok.agents.browserHint')} checked={access.browser} onChange={set('browser')} />}
                <Row id="kok-acc-ask" title={t('kok.agents.ask')} hint={t('kok.agents.askHint')} checked={access.ask} onChange={set('ask')} />
                {devices.map((d) => (
                  <Row
                    key={d.key}
                    id={`kok-acc-dev-${d.key}`}
                    title={t('kok.agents.device', { name: d.label })}
                    hint={t('kok.agents.deviceHint')}
                    checked={access.devices.includes(d.key)}
                    onChange={(v) => setAccess((a) => ({ ...a, devices: v ? [...a.devices, d.key] : a.devices.filter((x) => x !== d.key) }))}
                  />
                ))}
              </div>
            </fieldset>
            <p className="text-xs text-muted-foreground">{kno?.connected ? t('kok.agents.knoOn') : t('kok.agents.knoOff')}</p>
            {!brains.length && <Callout tone="warning">{t('kok.agents.noModels')}</Callout>}
            {error && <Callout tone="error">{error}</Callout>}
            <div>
              <Button type="submit" disabled={!ok} loading={busy} data-testid="kok-agent-go">
                <Sparkles /> {mission.trim() ? t('kok.agents.goMission') : t('kok.agents.go')}
              </Button>
            </div>
          </form>
        </SheetBody>
      </SheetContent>
    </Sheet>
  )
}

/** The agents on the home page: each one's job, whether it works now, its next run and its skills. */
export function HomeAgents() {
  const t = useT()
  const lang = useLang()
  const { data: settings } = useSettings()
  const { data } = useAgents(!!settings?.agents_page)
  const [open, setOpen] = React.useState(false)
  const list = settings?.agents_page ? data?.agents || [] : []
  return (
    <section className="mb-6 grid gap-3" aria-label={t('kok.agents.title')}>
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-sm font-medium text-muted-foreground">{t('kok.agents.title')}</h2>
        <Button size="sm" onClick={() => setOpen(true)} data-testid="kok-agent-new">
          <Plus /> {t('kok.agents.new')}
        </Button>
      </div>
      {list.length === 0 ? (
        <Card className="flex items-center gap-3 p-4 text-sm text-muted-foreground">
          <Bot className="size-5 shrink-0 text-primary" />
          {t('kok.agents.empty')}
        </Card>
      ) : (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,17rem),1fr))] gap-4">
          {list.map((a) => (
            <AgentTile key={a.path} a={a} lang={lang} />
          ))}
        </div>
      )}
      <AgentMaker open={open} onOpenChange={setOpen} />
    </section>
  )
}

function AgentTile({ a, lang }: { a: Agent; lang: string }) {
  const t = useT()
  const st = statusOf(a, t, lang)
  const skills = a.skills?.length || 0
  return (
    <Link to={agentRoute(a)} className="min-w-0 rounded-xl focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none" data-testid="kok-agent-tile">
      <Card className="grid h-full gap-2 p-4 transition-colors hover:bg-fill-1">
        <span className="flex items-center gap-2.5">
          <AgentAvatarIcon avatar={a.avatar} size={32} />
          <span className="min-w-0 flex-1 truncate font-semibold">{a.display_name}</span>
          <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <StatusDot tone={st.tone} pulse={st.pulse} />
            {st.text}
          </span>
        </span>
        <span className="line-clamp-2 max-h-10 text-sm text-muted-foreground">{a.description || t('kok.agents.noRole')}</span>
        <span className="flex flex-wrap gap-x-3 text-xs text-muted-foreground">
          <span>{a.next_run ? t('kok.agents.next', { when: fmtRelative(a.next_run, lang) }) : t('kok.agents.noSchedule')}</span>
          <span>{t('kok.agents.skills', { n: skills })}</span>
          {a.model && <span className="truncate">{a.model.replace(/^ollama\//, '')}</span>}
        </span>
      </Card>
    </Link>
  )
}

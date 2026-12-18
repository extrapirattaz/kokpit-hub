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
import { agentRoute, useAgents, useAgentSandbox, useCreateAgent, useCreateProject, useCreateTopic, useRunAgent, useSaveSettings, useSettings, useWorkspace } from '@/lib/queries'
import type { Agent, AgentAvatar, AgentInput } from '@/lib/types'
import { SLUG_RE, slugify } from '@/lib/utils'
import { fmtRelative } from '@/lib/format'
import { Button, Card, FormField, Input, Select, Sheet, SheetBody, SheetContent, SheetDescription, SheetHeader, SheetTitle, StatusDot, Switch, Textarea } from '@/components/ui'
import { Callout } from '@/features/common'
import { AgentAvatarIcon, randomAvatar } from '@/features/agents/Avatar'
import { statusOf } from '@/features/agents/parts'
import { useKno, useMachines, usePeople } from './api'

// shortcut: measured on 16/12/2026 with Claude Code on Ollama 0.40 (gpt-oss calls its tools, qwen3-coder:30b writes
// them as text); the first one installed is picked, the owner can take any other. Update when another model is tried.
const AGENT_BRAINS = ['gpt-oss:120b', 'gpt-oss:20b']
const WEB_TOOLS = ['WebFetch', 'WebSearch']
// a workspace with no topic yet (a new server): the agents get a project of their own, made when the owner clicks
const NEW_HOME = { project: 'agents', topic: 'general', path: 'projects/agents/topics/general' }

type Access = { internet: boolean; readOnly: boolean; browser: boolean; ask: boolean; devices: string[] }

/** The body of POST /api/agents for these choices (exported for its test). */
export function agentBody(o: { where: string; display: string; avatar: AgentAvatar; brain: string; access: Access }): AgentInput {
  const { internet, readOnly, browser, ask, devices } = o.access
  return {
    topic_path: o.where,
    name: slugify(o.display).slice(0, 48),
    display_name: o.display.trim(),
    description: '',
    avatar: o.avatar,
    model: o.brain ? `ollama/${o.brain}` : '',
    // read only: its runs write only in its own folder (reports, skills) and see no secret; their commands reach
    // only the sites the owner grants (agent_guard.policy). Its conversation with the owner is never walled, so it
    // still writes its role, schedules and skills there.
    sandbox: readOnly || !internet,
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

export function AgentMaker({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const t = useT()
  const navigate = useNavigate()
  const { data: ws } = useWorkspace()
  const { data: people } = usePeople()
  const { data: machines } = useMachines()
  const { data: kno } = useKno()
  const { data: settings } = useSettings()
  const saveSettings = useSaveSettings()
  const create = useCreateAgent()
  const run = useRunAgent()
  const topics = React.useMemo(() => {
    const all = (ws?.projects || []).filter((p) => p.name !== 'system').flatMap((p) => p.topics.map((x) => ({ value: `projects/${p.name}/topics/${x.name}`, label: `${p.name} / ${x.name}` })))
    return all.length || !ws ? all : [{ value: NEW_HOME.path, label: t('kok.agents.newHome') }]
  }, [ws, t])
  const newProject = useCreateProject()
  const newTopic = useCreateTopic()
  // this server's models: one on another machine is not reached by the agent's engine (ollama/ = this server)
  const brains = React.useMemo(() => (people?.models || []).filter((m) => !people?.added.includes(m)), [people])
  const devices = (machines?.machines || []).filter((m) => m.kind === 'device')
  const [display, setDisplay] = React.useState('')
  const [avatar, setAvatar] = React.useState<AgentAvatar>(() => randomAvatar())
  const [where, setWhere] = React.useState('')
  const [brain, setBrain] = React.useState('')
  const [mission, setMission] = React.useState('')
  const [access, setAccess] = React.useState<Access>({ internet: true, readOnly: false, browser: false, ask: false, devices: [] })
  const [error, setError] = React.useState('')
  React.useEffect(() => {
    if (!where && topics.length) setWhere((topics.find((x) => x.value === 'projects/general/topics/inbox') || topics[0]).value)
  }, [where, topics])
  React.useEffect(() => {
    if (!brain && brains.length) setBrain(AGENT_BRAINS.find((b) => brains.includes(b)) || brains[0])
  }, [brain, brains])
  const set = (k: keyof Access) => (v: boolean) => setAccess((a) => ({ ...a, [k]: v }))
  // read only or no Internet puts its runs in the server's sandbox: say at once when this server cannot run it
  const boxed = access.readOnly || !access.internet
  const { data: box } = useAgentSandbox(open && boxed)
  const slug = slugify(display).slice(0, 48)
  const ok = !!where && !!display.trim() && SLUG_RE.test(slug) && !!brain
  const busy = create.isPending || run.isPending || saveSettings.isPending || newProject.isPending || newTopic.isPending

  const go = async () => {
    setError('')
    try {
      if (settings && !settings.agents_page) await saveSettings.mutateAsync({ agents_page: true })
      if (where === NEW_HOME.path && !ws?.projects.some((p) => p.name === NEW_HOME.project && p.topics.some((x) => x.name === NEW_HOME.topic))) {
        if (!ws?.projects.some((p) => p.name === NEW_HOME.project)) await newProject.mutateAsync({ name: NEW_HOME.project })
        await newTopic.mutateAsync({ project: NEW_HOME.project, name: NEW_HOME.topic })
      }
      const a = await create.mutateAsync(agentBody({ where, display, avatar, brain, access }))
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
                <Select value={brain || undefined} onValueChange={setBrain} placeholder={t('kok.agents.noBrain')} options={brains.map((m) => ({ value: m, label: m }))} disabled={!brains.length} aria-label={t('kok.agents.brain')} />
              </FormField>
              <FormField label={t('kok.agents.where')}>
                <Select value={where || undefined} onValueChange={setWhere} options={topics} aria-label={t('kok.agents.where')} />
              </FormField>
            </div>
            <FormField label={t('kok.agents.mission')} hint={t('kok.agents.missionHint')}>
              <Textarea minRows={4} maxRows={12} value={mission} onChange={(e) => setMission(e.target.value)} placeholder={t('kok.agents.missionPlaceholder')} data-testid="kok-agent-mission" />
            </FormField>
            <fieldset className="grid">
              <legend className="mb-1 text-sm font-medium">{t('kok.agents.access')}</legend>
              <div className="divide-y rounded-lg border px-3">
                <Row id="kok-acc-internet" title={t('kok.agents.internet')} hint={t(access.readOnly && access.internet ? 'kok.agents.internetAsk' : 'kok.agents.internetHint')} checked={access.internet} onChange={set('internet')} />
                <Row id="kok-acc-readonly" title={t('kok.agents.readOnly')} hint={t('kok.agents.readOnlyHint')} checked={access.readOnly} onChange={set('readOnly')} />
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
            {boxed && box && !box.ok && <Callout tone="warning">{t('agents.sandbox.missingTitle')} {t('agents.sandbox.missingDesc')}</Callout>}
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
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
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
    <Link to={agentRoute(a)} className="rounded-xl focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none" data-testid="kok-agent-tile">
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

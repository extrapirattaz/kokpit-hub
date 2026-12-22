// Project mode's pages: /project, the projects to open, and /project/<name>, one project: where its folder is and which
// computers keep it, its helpers, its conversations, its agents and the ideas written in it.
import * as React from 'react'
import { Link, useParams } from 'react-router'
import { Bot, CircleHelp, FileText, Folder, FolderOpen, FolderSync, Lightbulb, MessageCircle, Plus, Settings2 } from 'lucide-react'
import { useLang, useT } from '@/i18n'
import { errorMessage } from '@/lib/api'
import { fmtRelative } from '@/lib/format'
import { AGENT_PATH_RE, agentRoute, useAgents, useSessions, useSettings, useWorkspace } from '@/lib/queries'
import { Button, Card, DropdownMenu, DropdownMenuContent, DropdownMenuTrigger, EmptyState, Spinner, StatusDot, WithContextMenu } from '@/components/ui'
import { Page, Section } from '@/components/shell/Page'
import { AgentAvatarIcon } from '@/features/agents/Avatar'
import { useProjectPage, useTalk } from './api'
import { usePickFolder } from './appBridge'
import { canSync, keepFolder, thisDevice } from './FolderSync'
import { CreateItems, useOpenProject } from './ModeBar'
import { useProjectMode } from './projectMode'

const SHOWN = 8
const LINE = 'flex items-center gap-2.5 rounded-md px-2.5 py-2 text-sm outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring pointer-coarse:py-3'

export default function ProjectPage() {
  const { name } = useParams()
  return name ? <OneProject key={name} name={name} /> : <AllProjects />
}

function AllProjects() {
  const t = useT()
  const open = useOpenProject()
  const ask = useProjectMode((s) => s.ask)
  const { data: ws } = useWorkspace()
  const projects = (ws?.projects || []).filter((p) => p.name !== 'system')
  return (
    <Page title={t('kok.project.all')} description={t('kok.project.allDesc')}
      actions={<Button size="sm" onClick={() => ask({ what: 'project', project: '' })}><Plus /> {t('shell.mode.newProject')}</Button>}>
      {!ws ? <Spinner /> : !projects.length ? <EmptyState title={t('kok.project.none')} description={t('kok.project.allDesc')} /> : (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,17rem),1fr))] gap-3">
          {projects.map((p) => (
            <button key={p.name} type="button" onClick={() => open(p.name)} className="rounded-xl text-left outline-none focus-visible:ring-2 focus-visible:ring-ring">
              <Card className="grid h-full gap-1 p-4 hover:bg-fill-1">
                <span className="flex items-center gap-2 font-semibold">{p.emoji ? <span aria-hidden>{p.emoji}</span> : <Folder className="size-4 shrink-0" />}<span className="truncate">{p.name}</span></span>
                <span className="truncate text-xs text-muted-foreground">{p.folder || p.description || t('kok.project.shared')}</span>
              </Card>
            </button>
          ))}
        </div>
      )}
    </Page>
  )
}

function OneProject({ name }: { name: string }) {
  const t = useT()
  const lang = useLang()
  const open = useOpenProject()
  const ask = useProjectMode((s) => s.ask)
  const { data: page, error } = useProjectPage(name)
  const { data: talk } = useTalk()
  const { data: sessions } = useSessions(undefined, false)
  const { data: settings } = useSettings()
  const { data: agents } = useAgents(!!settings?.agents_page)
  const mine = (agents?.agents || []).filter((a) => a.project === name)
  const files = (path = '') => `/files?path=${encodeURIComponent(path)}`
  const recent = [
    ...(talk?.chats || []).filter((c) => c.project === name).map((c) => ({
      id: c.id, title: c.title === 'New conversation' ? t('kok.talk.untitled') : c.title, at: c.updated, icon: c.mode === 'advisers' ? Lightbulb : MessageCircle,
      to: `${c.mode === 'advisers' ? '/advisers' : '/chat'}?c=${c.id}` })),
    ...(sessions || []).filter((s) => s.path.startsWith(`projects/${name}/`) && !AGENT_PATH_RE.test(s.path)).map((s) => ({
      id: s.id, title: s.title, at: s.updated, icon: FolderOpen, to: `/sessions?path=${encodeURIComponent(s.path)}&session=${s.id}` })),
  ].sort((a, b) => b.at - a.at).slice(0, SHOWN)
  if (error) return <Page title={name}><EmptyState title={t('kok.project.failed')} description={errorMessage(error)} /></Page>
  return (
    <WithContextMenu items={<CreateItems project={name} />}>
      <div className="flex min-h-full min-w-0 flex-1 flex-col">
        <Page title={name} description={page?.folder} actions={
          <>
            <Button size="icon-sm" variant="ghost" aria-label={t('shell.mode.settings')} title={t('shell.mode.settings')} onClick={() => ask({ what: 'settings', project: name })}><Settings2 /></Button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild><Button size="sm" data-testid="project-new"><Plus /> {t('kok.project.create')}</Button></DropdownMenuTrigger>
              <DropdownMenuContent align="end"><CreateItems project={name} /></DropdownMenuContent>
            </DropdownMenu>
          </>
        }>
          <div className="grid grid-cols-1 gap-8">
            <div className="grid gap-3 sm:grid-cols-2">
              <Helper icon={Lightbulb} title={t('kok.adviserName.idea')} text={t('kok.helper.ideaDesc')} onClick={() => open(name, '/advisers?a=idea')} />
              <Helper icon={CircleHelp} title={t('kok.adviserName.project')} text={t('kok.helper.projectDesc')} onClick={() => open(name, '/advisers?a=project')} />
            </div>
            <Section title={t('kok.project.folder')} description={t('kok.project.folderDesc')}>
              <Computers name={name} page={page} />
            </Section>
            <Section title={t('kok.project.recent')}>
              {recent.length ? (
                <ul className="grid grid-cols-1 gap-0.5">
                  {recent.map((r) => (
                    <li key={r.id}><Link to={r.to} className={LINE}><r.icon className="size-4 shrink-0 text-muted-foreground" /><span className="min-w-0 flex-1 truncate">{r.title}</span><span className="shrink-0 text-xs text-muted-foreground">{fmtRelative(r.at, lang)}</span></Link></li>
                  ))}
                </ul>
              ) : <p className="text-sm text-muted-foreground">{t('kok.project.noRecent')}</p>}
            </Section>
            <Section title={t('kok.project.ideas')}>
              {page?.ideas.length ? (
                <ul className="grid grid-cols-1 gap-0.5">
                  {page.ideas.map((i) => (
                    <li key={i.path}><Link to={files(i.path)} className={LINE}><FileText className="size-4 shrink-0 text-muted-foreground" /><span className="min-w-0 flex-1 truncate">{i.title}</span><span className="shrink-0 text-xs text-muted-foreground">{fmtRelative(i.at, lang)}</span></Link></li>
                  ))}
                </ul>
              ) : <p className="text-sm text-muted-foreground">{t('kok.project.noIdeas')}</p>}
            </Section>
            <Section title={t('nav.agents')} actions={<Button size="sm" variant="outline" onClick={() => ask({ what: 'agent', project: name })}><Bot /> {t('shell.mode.newAgent')}</Button>}>
              {mine.length ? (
                <ul className="grid grid-cols-1 gap-0.5">
                  {mine.map((a) => (
                    <li key={a.path}><Link to={agentRoute(a)} className={LINE}><AgentAvatarIcon avatar={a.avatar} size={24} /><span className="min-w-0 flex-1 truncate">{a.display_name}</span></Link></li>
                  ))}
                </ul>
              ) : <p className="text-sm text-muted-foreground">{t('kok.project.noAgents')}</p>}
            </Section>
          </div>
        </Page>
      </div>
    </WithContextMenu>
  )
}

function Helper({ icon: Icon, title, text, onClick }: { icon: React.ElementType; title: string; text: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} className="rounded-xl text-left outline-none focus-visible:ring-2 focus-visible:ring-ring">
      <Card className="flex h-full items-start gap-3 p-4 hover:bg-fill-1">
        <Icon className="mt-0.5 size-5 shrink-0 text-primary" />
        <span className="grid gap-1"><span className="font-semibold">{title}</span><span className="text-sm text-muted-foreground">{text}</span></span>
      </Card>
    </button>
  )
}

/** Where the project is: this server, and each computer that keeps it; this computer joins in one click. */
function Computers({ name, page }: { name: string; page?: ReturnType<typeof useProjectPage>['data'] }) {
  const t = useT()
  const lang = useLang()
  const [fail, setFail] = React.useState('')
  const { refetch } = useProjectPage(name)
  const pick = usePickFolder((dir) => {
    setFail('')
    keepFolder(dir, { project: name }).then(() => refetch(), (e) => setFail(errorMessage(e)))
  })
  if (!page) return <Spinner />
  const here = page.computers.some((c) => c.device === thisDevice())
  return (
    <Card className="grid grid-cols-1 gap-2 p-4 text-sm">
      <div className="flex items-center gap-2.5"><StatusDot tone="ok" /><span className="shrink-0 font-medium">{t('kok.project.server')}</span><span className="min-w-0 truncate font-mono text-xs text-muted-foreground" title={page.folder}>{page.folder}</span></div>
      {page.computers.map((c) => (
        <div key={c.device} className="flex flex-wrap items-center gap-x-2.5"><FolderSync className="size-4 shrink-0 text-primary" /><span className="shrink-0 font-medium">{c.device}</span><span className="min-w-0 flex-1 basis-40 truncate font-mono text-xs text-muted-foreground" title={c.dir}>{c.dir}</span><span className="text-xs text-muted-foreground">{c.at ? t('kok.project.syncedAt', { when: fmtRelative(c.at, lang) }) : t('kok.sync.waiting')}</span></div>
      ))}
      {!here && (canSync() ? (
        <Button size="sm" variant="outline" className="justify-self-start" onClick={pick} data-testid="project-join"><FolderOpen /> {t('kok.project.join')}</Button>
      ) : <p className="text-muted-foreground">{t('kok.project.joinHint')}</p>)}
      {fail && <p className="text-destructive">{fail}</p>}
    </Card>
  )
}

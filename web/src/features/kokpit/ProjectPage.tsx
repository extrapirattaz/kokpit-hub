// Project mode's pages: /project, the projects to open, and /project/<name>, one project: where its folder is and which
// computers keep it, its helpers, its conversations, its agents and the ideas written in it.
import * as React from 'react'
import { Link, useParams } from 'react-router'
import { Bot, FileText, Folder, FolderOpen, FolderSync, Lightbulb, MessageCircle, Monitor, Plus, Server, Settings2 } from 'lucide-react'
import { useLang, useT } from '@/i18n'
import { errorMessage } from '@/lib/api'
import { fmtRelative } from '@/lib/format'
import { AGENT_PATH_RE, agentRoute, useAgents, useSessions, useSettings, useWorkspace } from '@/lib/queries'
import { Button, Card, DropdownMenu, DropdownMenuContent, DropdownMenuTrigger, EmptyState, Spinner, WithContextMenu } from '@/components/ui'
import { Page, Section } from '@/components/shell/Page'
import { AgentAvatarIcon } from '@/features/agents/Avatar'
import { byFolder, FolderHead } from '@/features/agents/folders'
import { AdviserTiles } from './AdvisersManager'
import { useProjectPage, useTalk } from './api'
import { canSync, thisDevice } from './FolderSync'
import { CreateItems, useOpenProject } from './ModeBar'
import { inApp, usePlace } from './pc'
import { usePickPcFolder } from './PlacePicker'
import { BUILT_IN } from './ProjectList'
import { useProjectMode } from './projectMode'
import { Synced, SyncDialog } from './SyncDialog'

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
  const projects = (ws?.projects || []).filter((p) => !BUILT_IN.includes(p.name))
  return (
    <Page title={t('kok.project.all')} description={t('kok.project.allDesc')}
      actions={<Button size="sm" onClick={() => ask({ what: 'project', project: '' })}><Plus /> {t('shell.mode.newProject')}</Button>}>
      {!ws ? <Spinner /> : !projects.length ? <EmptyState title={t('kok.project.none')} description={t('kok.project.allDesc')} /> : (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,17rem),1fr))] gap-3">
          {projects.map((p) => (
            <button key={p.name} type="button" onClick={() => open(p.name)} className="rounded-xl text-left outline-none focus-visible:ring-2 focus-visible:ring-ring">
              <Card className="grid h-full gap-1 p-4 hover:bg-fill-1">
                <span className="flex items-center gap-2 font-semibold">{p.emoji ? <span aria-hidden>{p.emoji}</span> : <Folder className="size-4 shrink-0" />}<span className="truncate">{p.name}</span></span>
                <span className="truncate text-xs text-muted-foreground">{p.folder || p.description || t('kok.pc.ownFolder')}</span>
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
            <Section title={t('nav.advisers')} description={t('kok.helper.pageDesc')}>
              <AdviserTiles project={name} onTalk={(a) => open(name, `/advisers?a=${a}`)} />
            </Section>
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
                byFolder(mine).map(({ folder, agents: inside }) => (
                  <React.Fragment key={folder}>
                    {folder && <FolderHead name={folder} count={inside.length} />}
                    <ul className="grid grid-cols-1 gap-0.5">
                      {inside.map((a) => (
                        <li key={a.path}><Link to={agentRoute(a)} className={LINE}><AgentAvatarIcon avatar={a.avatar} size={24} /><span className="min-w-0 flex-1 truncate">{a.display_name}</span></Link></li>
                      ))}
                    </ul>
                  </React.Fragment>
                ))
              ) : <p className="text-sm text-muted-foreground">{t('kok.project.noAgents')}</p>}
            </Section>
          </div>
        </Page>
      </div>
    </WithContextMenu>
  )
}

/** Where the project is: on this server, on the computer whose harnesses work in it, and the sync of both. */
function Computers({ name, page }: { name: string; page?: ReturnType<typeof useProjectPage>['data'] }) {
  const t = useT()
  const [fail, setFail] = React.useState('')
  const [syncing, setSyncing] = React.useState(false)
  const { os, pc } = usePlace(`projects/${name}`)
  const pick = usePickPcFolder()
  if (!page) return <Spinner />
  const row = 'flex flex-wrap items-center gap-x-2.5 gap-y-1'
  const dir = 'min-w-0 flex-1 basis-40 truncate font-mono text-xs text-muted-foreground'
  return (
    <Card className="grid grid-cols-1 gap-3 p-4 text-sm">
      <div className={row}><Server className="size-4 shrink-0 text-muted-foreground" /><span className="shrink-0 font-medium">{os}</span><span className={dir} title={page.folder}>{page.folder}</span></div>
      <div className={row}>
        <Monitor className="size-4 shrink-0 text-muted-foreground" /><span className="shrink-0 font-medium">Windows{pc && ` · ${pc.name}`}</span>
        <span className={dir} title={page.pc?.dir}>{page.pc?.dir || (inApp() ? '' : t('kok.pc.needApp'))}</span>
        {inApp() && <Button size="sm" variant="outline" onClick={() => pick(name).then(() => setFail(''), (e) => setFail(errorMessage(e)))} data-testid="project-pc-folder"><FolderOpen /> {t('kok.proj.herePick')}</Button>}
      </div>
      {page.computers.length > 0 && <div className="grid gap-1 border-t pt-3"><Synced page={page} /></div>}
      {(canSync() ? !page.computers.some((c) => c.device === thisDevice()) : !page.computers.length) && (
        <Button size="sm" className="justify-self-start" onClick={() => setSyncing(true)} data-testid="project-sync"><FolderSync /> {t('kok.pc.syncOpen')}</Button>
      )}
      {fail && <p className="text-destructive">{fail}</p>}
      {syncing && <SyncDialog project={name} onClose={() => setSyncing(false)} />}
    </Card>
  )
}

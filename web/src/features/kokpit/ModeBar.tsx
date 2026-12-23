// The bar above every page: Normal / Project / Infinite (features/infinite, its own page), and in Project mode one tab per open project, as in a browser. A right
// click on a tab (or on the project's page, or its sidebar) creates in that project.
import * as React from 'react'
import { Outlet, useLocation, useNavigate, useNavigationType } from 'react-router'
import { AppWindow, Bot, CircleHelp, FolderKanban, Lightbulb, MessageCircle, Plus, Settings2, X } from 'lucide-react'
import { useT, withGroups } from '@/i18n'
import { cn } from '@/lib/utils'
import { useWorkspace } from '@/lib/queries'
import { useCompact } from '@/stores/media'
import { Button, DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger, Segmented, WithContextMenu } from '@/components/ui'
import { COMMON_PAGES } from '@/components/shell/nav'
import { useFocusProject } from '@/features/desktop/focus'
import { InfiniteIcon } from '@/features/infinite/InfiniteIcon'
import { ask as askApp, newId } from './appBridge'
import { useProjectMode } from './projectMode'
import { INFINITE, modeAt } from './projectRules'

const ProjectWindows = React.lazy(withGroups(['kokpit', 'agents'], () => import('./ProjectWindows').then((m) => ({ default: m.ProjectWindows }))))

/** The conversations of a project live in its first topic. */
export function useTopicOf() {
  const { data: ws } = useWorkspace()
  return (project: string) => ws?.projects.find((p) => p.name === project)?.topics[0]?.path ?? `projects/${project}/topics/main`
}

/** The folder of the project on screen, on the server; '' without one. */
export function useProjectFolder(): string {
  const focus = useFocusProject()
  const { data: ws } = useWorkspace()
  return focus && ws ? ws.projects.find((p) => p.name === focus)?.folder || `${ws.root.replace(/\/$/, '')}/projects/${focus}` : ''
}

/** Opens a project where it was left, or at `to`. */
export function useOpenProject() {
  const navigate = useNavigate()
  // `fresh`: the page starts anew even when it is the one on screen (TalkPage)
  return (project: string, to?: string) =>
    navigate(to ?? useProjectMode.getState().urls[project] ?? `/project/${encodeURIComponent(project)}`, { state: { project, ...(to && { fresh: Date.now() }) } })
}

/** What can be created in a project: the items of its right click and of its "New" button. */
export function CreateItems({ project }: { project: string }) {
  const t = useT()
  const open = useOpenProject()
  const topicOf = useTopicOf()
  const ask = useProjectMode((s) => s.ask)
  const work = `/sessions?path=${encodeURIComponent(topicOf(project))}&new=1`
  const workWindow = () => {
    if (window.__KOKPIT_DEVICE__?.windows) return askApp({ op: 'window', id: newId(), path: work })
    // a blocked popup, or a Windows app older than 0.16: the conversation opens in this window
    if (!window.open(work, '_blank', 'popup,width=1100,height=860')) void open(project, work)
  }
  return (
    <>
      <DropdownMenuItem onSelect={() => open(project, '/chat')}>
        <MessageCircle /> {t('shell.mode.newChat')}
      </DropdownMenuItem>
      <DropdownMenuItem onSelect={() => open(project, work)}>
        <FolderKanban /> {t('shell.mode.newWork')}
      </DropdownMenuItem>
      <DropdownMenuItem onSelect={workWindow}>
        <AppWindow /> {t('shell.mode.newWindow')}
      </DropdownMenuItem>
      <DropdownMenuItem onSelect={() => ask({ what: 'agent', project })}>
        <Bot /> {t('shell.mode.newAgent')}
      </DropdownMenuItem>
      <DropdownMenuSeparator />
      <DropdownMenuItem onSelect={() => open(project, '/advisers?a=idea')}>
        <Lightbulb /> {t('shell.mode.idea')}
      </DropdownMenuItem>
      <DropdownMenuItem onSelect={() => open(project, '/advisers?a=project')}>
        <CircleHelp /> {t('shell.mode.question')}
      </DropdownMenuItem>
    </>
  )
}

/** Touch layout: the switch is in the Menu (TouchTabBar.tsx), the bar only holds the tabs of the open projects. It stays
 *  in Infinite, which has no Menu. */
export function useModeBarShown(): boolean {
  const infinite = useLocation().pathname === INFINITE
  const tabs = useProjectMode((s) => s.on && s.tabs.length > 0)
  return !useCompact() || infinite || tabs
}

/** Normal / Project / Infinite. */
export function ModeSwitch({ className, onPick }: { className?: string; onPick?: () => void }) {
  const t = useT()
  const navigate = useNavigate()
  const open = useOpenProject()
  const { on, active, normalUrl } = useProjectMode()
  const infinite = useLocation().pathname === INFINITE
  return (
    <Segmented
      size="sm"
      className={className}
      aria-label={t('shell.mode.label')}
      value={infinite ? 'infinite' : on ? 'project' : 'normal'}
      onChange={(v) => {
        onPick?.()
        if (v === 'infinite') void navigate(INFINITE)
        else if (v === 'normal') void navigate(normalUrl, { state: { project: null } })
        else if (active) void open(active)
        else void navigate('/project')
      }}
      options={[
        { value: 'normal', label: t('shell.mode.normal') },
        { value: 'project', label: t('shell.mode.project') },
        { value: 'infinite', label: t('shell.mode.infinite'), icon: <InfiniteIcon className="size-4" /> },
      ]}
    />
  )
}

export function ModeBar() {
  const t = useT()
  const navigate = useNavigate()
  const open = useOpenProject()
  const touch = useCompact()
  const shown = useModeBarShown()
  const location = useLocation()
  const type = useNavigationType()
  const { on, active, tabs, asked, ask } = useProjectMode()
  const { data: ws } = useWorkspace()
  const known = (ws?.projects || []).filter((p) => p.name !== 'system')
  const infinite = location.pathname === INFINITE
  const others = known.filter((p) => !tabs.includes(p.name))

  // the address leads: the mode follows it, then remembers it for the tab
  React.useEffect(() => {
    const st = useProjectMode.getState()
    const to = modeAt(location, type, st.on)
    if (to) st.apply(to)
    else if (st.on && location.pathname === '/') return void navigate(st.active ? `/project/${encodeURIComponent(st.active)}` : '/project', { replace: true })
    // the overview and Infinite are no project's page: its tab still comes back where it was left
    if (location.pathname !== INFINITE && !COMMON_PAGES.includes(location.pathname)) st.remember(location.pathname + location.search)
  }, [location]) // eslint-disable-line react-hooks/exhaustive-deps

  const close = (name: string) => {
    const at = tabs.indexOf(name)
    const next = tabs[at + 1] ?? tabs[at - 1]
    useProjectMode.getState().close(name)
    if (name === active) void (next ? open(next) : navigate('/project'))
  }
  // a project removed elsewhere: its tab goes
  const gone = ws && tabs.find((x) => !ws.projects.some((p) => p.name === x))
  React.useEffect(() => {
    if (gone) close(gone)
  }, [gone]) // eslint-disable-line react-hooks/exhaustive-deps

  const windows = asked && (
    <React.Suspense fallback={null}>
      <ProjectWindows />
    </React.Suspense>
  )
  if (!shown) return windows
  return (
    <div data-testid="mode-bar" className="flex shrink-0 items-center gap-2 border-b bg-sidebar px-2 pt-[calc(var(--safe-top)+4px)] pb-1">
      {(!touch || infinite) && <ModeSwitch className="shrink-0 flex-nowrap" />}
      {on && !infinite && (
        <div className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto [scrollbar-width:none]">
          {tabs.map((name) => {
            const p = known.find((x) => x.name === name)
            const running = !!p?.topics.some((x) => x.running)
            return (
              <WithContextMenu
                key={name}
                items={
                  <>
                    <CreateItems project={name} />
                    <DropdownMenuSeparator />
                    <DropdownMenuItem onSelect={() => ask({ what: 'settings', project: name })}>
                      <Settings2 /> {t('shell.mode.settings')}
                    </DropdownMenuItem>
                    <DropdownMenuItem onSelect={() => close(name)}>
                      <X /> {t('shell.mode.close')}
                    </DropdownMenuItem>
                  </>
                }
              >
                <div
                  data-testid={`project-tab-${name}`}
                  onAuxClick={(e) => e.button === 1 && close(name)}
                  className={cn('flex h-8 max-w-52 shrink-0 items-center rounded-md border border-transparent pointer-coarse:h-10', name === active ? 'border-border bg-background text-foreground shadow-xs' : 'text-muted-foreground hover:bg-accent')}
                >
                  <button
                    type="button"
                    aria-current={name === active ? 'page' : undefined}
                    onClick={() => (name === active ? open(name, `/project/${encodeURIComponent(name)}`) : open(name))}
                    className="flex h-full min-w-0 items-center gap-1.5 rounded-md pl-2.5 text-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    {running && <span aria-hidden className="size-2 shrink-0 animate-pulse rounded-full bg-primary" />}
                    {p?.emoji && <span aria-hidden>{p.emoji}</span>}
                    <span className="truncate">{name}</span>
                  </button>
                  <button
                    type="button"
                    aria-label={`${t('shell.mode.close')} ${name}`}
                    onClick={() => close(name)}
                    className="mx-1 flex size-6 shrink-0 pointer-coarse:mx-0 pointer-coarse:size-10 items-center justify-center rounded text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <X className="size-3.5" />
                  </button>
                </div>
              </WithContextMenu>
            )
          })}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon-sm" aria-label={t('shell.mode.open')} title={t('shell.mode.open')} data-testid="project-open">
                <Plus />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" className="max-h-96 overflow-y-auto">
              <DropdownMenuItem onSelect={() => ask({ what: 'project', project: '' })}>
                <Plus /> {t('shell.mode.newProject')}
              </DropdownMenuItem>
              {others.length > 0 && <DropdownMenuSeparator />}
              {others.map((p) => (
                <DropdownMenuItem key={p.name} onSelect={() => open(p.name)}>
                  <FolderKanban /> {p.name}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      )}
      {windows}
    </div>
  )
}

/** The page of the address, started anew for each project; nothing while the mode has not followed the address yet, so
 *  a page never acts for the project just left. */
export function ProjectOutlet() {
  const focus = useFocusProject()
  const on = useProjectMode((s) => s.on)
  const active = useProjectMode((s) => s.active)
  const to = modeAt(useLocation(), useNavigationType(), on)
  if (to && (to.on !== on || (to.on && to.active !== active))) return null
  return <Outlet key={focus || ''} />
}

// Projects and conversations the Auto IA way: "New conversation" opens one, at once; a project is a name with its
// conversations under it; its page offers to clarify it, to try an idea or to read its sources.
import * as React from 'react'
import { Link } from 'react-router'
import { Archive, ArchiveRestore, ChevronDown, ChevronRight, Ellipsis, FileText, Folder, Lightbulb, Link2, MessageSquarePlus, MessagesSquare, Pencil, Plus, Sparkles } from 'lucide-react'
import { useT } from '@/i18n'
import { cn } from '@/lib/utils'
import { appendDraft } from '@/lib/drafts'
import { useEngines, usePatchSession, useSessions, useWorkspace } from '@/lib/queries'
import type { Project, Session } from '@/lib/types'
import { Button, Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle, DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger, Input } from '@/components/ui'
import { LinkProjectDialog, NewProjectDialog } from './ProjectDialog'
import { HARNESS_KEY } from './prepared'
import { useFocusProject } from '@/features/desktop/focus'
import { useTalk } from './api'

const SHOWN = 8
const CLOSED_KEY = 'kokpit-closed-projects'
/** Made with the workspace: the place of conversations without a project, and Kokpit's own. Shown once used. */
export const BUILT_IN = ['general', 'system']
const topicOf = (p: Project) => p.topics[0]?.path ?? `projects/${p.name}/topics/main`
const projectOf = (path: string) => /^projects\/([^/]+)/.exec(path)?.[1] ?? ''

export function ProjectList({
  onOpenSession,
  onNewSession,
  query,
  activePath,
  focusedId,
  head,
  className,
}: {
  onOpenSession: (s: Pick<Session, 'id' | 'path'>) => void
  onNewSession: (path: string) => void
  query?: string
  activePath?: string | null
  focusedId?: string | null
  head?: (actions: React.ReactNode) => React.ReactNode
  className?: string
}) {
  const t = useT()
  const { data: ws } = useWorkspace()
  const { data: sessions } = useSessions(undefined, false)
  const focus = useFocusProject()          // Project mode: this project only
  // the chats from before Chat and Work became one page: the newest one opens, with the list of the others beside it
  const earlier = (useTalk().data?.chats || []).filter((c) => (c.project || '') === (focus || '')).sort((a, b) => b.updated - a.updated)[0]
  const [showArchived, setShowArchived] = React.useState(false)
  const { data: archived } = useSessions(undefined, true, showArchived)
  const [closed, setClosed] = React.useState<string[]>(() => JSON.parse(localStorage.getItem(CLOSED_KEY) || '[]'))
  const [all, setAll] = React.useState('')
  const [creating, setCreating] = React.useState(false)
  const [linking, setLinking] = React.useState<Project | null>(null)
  const [renaming, setRenaming] = React.useState<Session | null>(null)
  const patch = usePatchSession()
  const [find, setFind] = React.useState('')
  const q = (query ?? find).trim().toLowerCase()
  const mine = React.useMemo(
    () => (sessions || []).filter((s) => !s.path.startsWith('agents/') && (!focus || projectOf(s.path) === focus) && (!q || s.title.toLowerCase().includes(q) || s.path.toLowerCase().includes(q))).sort((a, b) => b.updated - a.updated),
    [sessions, q, focus],
  )
  // the ones being worked on first (`mine` is newest first); the others keep the server's order
  const latest = (name: string) => mine.find((s) => projectOf(s.path) === name)?.updated ?? 0
  const projects = (ws?.projects || []).filter((p) => (focus ? p.name === focus : !BUILT_IN.includes(p.name) || latest(p.name) > 0)).sort((a, b) => latest(b.name) - latest(a.name))
  const loose = mine.filter((s) => !projects.some((p) => p.name === projectOf(s.path)))

  const toggle = (name: string) => {
    const next = closed.includes(name) ? closed.filter((x) => x !== name) : [...closed, name]
    localStorage.setItem(CLOSED_KEY, JSON.stringify(next))
    setClosed(next)
  }

  const row = (s: Session, restore?: boolean) => (
    <li key={s.id} className="flex items-center">
      <button
        type="button"
        onClick={() => onOpenSession(s)}
        aria-current={s.id === focusedId ? 'page' : undefined}
        className={cn('flex min-w-0 flex-1 items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-muted pointer-coarse:py-2.5', s.id === focusedId && 'bg-accent')}
      >
        {(s.state === 'running' || s.unread) && <span aria-hidden className={cn('size-2 shrink-0 rounded-full bg-primary', s.state === 'running' && 'animate-pulse')} />}
        <span className="truncate">{s.title}</span>
      </button>
      {restore ? (
        <Button variant="ghost" size="icon-sm" aria-label={t('sessions.list.restore')} onClick={() => patch.mutate({ id: s.id, archived: false })}>
          <ArchiveRestore />
        </Button>
      ) : (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon-sm" aria-label={t('common.more')}>
              <Ellipsis />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onSelect={() => setRenaming(s)}>
              <Pencil /> {t('sessions.rename')}
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => patch.mutate({ id: s.id, archived: true })}>
              <Archive /> {t('sessions.list.archive')}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </li>
  )

  return (
    <div className={cn('flex min-h-0 flex-col', className)}>
      {head?.(null)}
      <div className="grid gap-1.5 p-2">
        <Button className="justify-start" onClick={() => onNewSession(focus && projects[0] ? topicOf(projects[0]) : '')} data-testid="new-conversation">
          <MessageSquarePlus /> {t('sessions.list.newChat')}
        </Button>
        {!focus && (
          <Button variant="outline" className="justify-start" onClick={() => setCreating(true)} data-testid="new-project">
            <Plus /> {t('sessions.list.newProject')}
          </Button>
        )}
        {query === undefined && projects.length > SHOWN && (
          <Input type="search" value={find} onChange={(e) => setFind(e.target.value)} placeholder={t('common.search')} aria-label={t('common.search')} />
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-4">
        {projects.map((p) => {
          const rows = mine.filter((s) => projectOf(s.path) === p.name)
          if (q && !rows.length && !p.name.toLowerCase().includes(q)) return null
          const open = !!q || rows.length > 0 !== closed.includes(p.name)   // `closed`: the ones toggled by hand
          const here = projectOf(activePath || '') === p.name && !focusedId
          return (
            <section key={p.name} className="mt-1">
              <div className={cn('flex items-center gap-1 rounded-md', here && 'bg-accent')}>
                <Button variant="ghost" size="icon-sm" aria-label={p.name} aria-expanded={open} onClick={() => toggle(p.name)}>
                  {open ? <ChevronDown /> : <ChevronRight />}
                </Button>
                <button type="button" onClick={() => onNewSession(topicOf(p))} className="flex min-w-0 flex-1 items-center gap-2 py-1.5 text-left text-sm font-semibold pointer-coarse:py-2.5">
                  {p.emoji ? <span aria-hidden>{p.emoji}</span> : <Folder className="size-4 shrink-0" />}
                  <span className="truncate">{p.name}</span>
                </button>
                <Button variant="ghost" size="icon-sm" aria-label={t('sessions.list.projectSettings')} onClick={() => setLinking(p)}>
                  <Link2 />
                </Button>
              </div>
              {open && (
                <ul className="ml-4 border-l pl-1">
                  {(all === p.name || q ? rows : rows.slice(0, SHOWN)).map((s) => row(s))}
                  {!q && rows.length > SHOWN && all !== p.name && (
                    <li>
                      <Button variant="ghost" size="sm" onClick={() => setAll(p.name)}>
                        {t('sessions.list.more', { n: rows.length - SHOWN })}
                      </Button>
                    </li>
                  )}
                  <li>
                    <Button variant="ghost" size="sm" className="w-full justify-start text-muted-foreground" onClick={() => onNewSession(topicOf(p))}>
                      <Plus /> {t('sessions.list.newChat')}
                    </Button>
                  </li>
                </ul>
              )}
            </section>
          )
        })}
        {loose.length > 0 && (
          <section className="mt-3">
            <h2 className="px-2 py-1 text-xs font-medium text-muted-foreground">{t('sessions.list.noProject')}</h2>
            <ul>{loose.map((s) => row(s))}</ul>
          </section>
        )}
        <Button variant="ghost" size="sm" className="mt-3 text-muted-foreground" aria-expanded={showArchived} onClick={() => setShowArchived((v) => !v)}>
          <Archive /> {t('sessions.list.archivedList')}
        </Button>
        {showArchived && <ul>{(archived || []).filter((s) => !s.path.startsWith('agents/') && (!focus || projectOf(s.path) === focus)).map((s) => row(s, true))}</ul>}
        {earlier && (
          <Button variant="ghost" size="sm" className="text-muted-foreground" asChild>
            <Link to={`/chat?c=${encodeURIComponent(earlier.id)}`} data-testid="earlier-chats"><MessagesSquare /> {t('kok.talk.earlier')}</Link>
          </Button>
        )}
      </div>
      {creating && <NewProjectDialog onClose={() => setCreating(false)} onCreated={onNewSession} />}
      {linking && <LinkProjectDialog project={linking} onClose={() => setLinking(null)} />}
      {renaming && (
        <Dialog open onOpenChange={(o) => !o && setRenaming(null)}>
          <DialogContent>
            <form
              className="grid gap-4"
              onSubmit={(e) => {
                e.preventDefault()
                const title = String(new FormData(e.currentTarget).get('title') || '').trim()
                if (title) patch.mutate({ id: renaming.id, title })
                setRenaming(null)
              }}
            >
              <DialogHeader>
                <DialogTitle>{t('sessions.rename')}</DialogTitle>
              </DialogHeader>
              <Input name="title" defaultValue={renaming.title} autoFocus maxLength={120} aria-label={t('sessions.rename')} />
              <DialogFooter>
                <Button type="submit">{t('common.save')}</Button>
              </DialogFooter>
            </form>
          </DialogContent>
        </Dialog>
      )}
    </div>
  )
}

/** The harness of the next conversation: kept on this device, "" = the product's own. */
export function useHarness() {
  const { data: st } = useEngines()
  const [picked, setPicked] = React.useState(() => localStorage.getItem(HARNESS_KEY) || '')
  const options = (st?.engines || []).filter((e) => e.id === st?.active || e.ready || (e.installed && e.via?.includes('ollama')))
  const value = options.some((e) => e.id === picked) ? picked : st?.active || ''
  return {
    value,
    set: (id: string) => {
      localStorage.setItem(HARNESS_KEY, id)
      setPicked(id)
    },
    /** What the new session asks for: nothing when it is the product's own engine. */
    pick: value === st?.active ? undefined : value,
  }
}

const STARTS = [
  { id: 'clarify', icon: Sparkles },
  { id: 'idea', icon: Lightbulb },
  { id: 'sources', icon: FileText },
] as const

/** A new conversation: where it is and what to start from (the harness is chosen in the model menu). */
export function NewWelcome({ path }: { path: string }) {
  const t = useT()
  const project = projectOf(path)
  return (
    <div className="grid gap-4">
      <div className="grid gap-1">
        {project && (
          <span className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
            <Folder className="size-3.5" /> {project}
          </span>
        )}
        <h2 className="text-xl font-semibold">{t('sessions.welcome.title')}</h2>
      </div>
      <div className="grid gap-2 sm:grid-cols-3">
        {STARTS.map((s) => (
          <button key={s.id} type="button" onClick={() => appendDraft(`new:${path}`, t(`sessions.welcome.${s.id}Prompt`))} className="grid gap-1 rounded-lg border bg-card p-3 text-left hover:bg-muted">
            <span className="flex items-center gap-2 text-sm font-medium">
              <s.icon className="size-4 shrink-0" /> {t(`sessions.welcome.${s.id}`)}
            </span>
            <span className="text-xs text-muted-foreground">{t(`sessions.welcome.${s.id}Desc`)}</span>
          </button>
        ))}
      </div>
    </div>
  )
}

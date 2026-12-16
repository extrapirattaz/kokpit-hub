// The top of the home page: the people, the machines, the local models and the projects at a glance, each card a link
// to its page. Read from the same queries as the pages (nothing more is asked of the server).
import { Link } from 'react-router'
import { FolderKanban, MessageCircle, Server, UsersRound, type LucideIcon } from 'lucide-react'
import { useT } from '@/i18n'
import { useWorkspace } from '@/lib/queries'
import { Card, StatusDot } from '@/components/ui'
import { useKno, useMachines, usePeople } from './api'

function Tile({ to, icon: Icon, title, value, detail, tone }: { to: string; icon: LucideIcon; title: string; value: string; detail: string; tone?: 'ok' | 'warn' | 'idle' }) {
  return (
    <Link to={to} className="rounded-xl focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">
      <Card className="grid h-full gap-1 p-4 transition-colors hover:bg-muted/50">
        <span className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
          <Icon className="size-4 text-primary" />
          {title}
          {tone && <StatusDot tone={tone} className="ml-auto" />}
        </span>
        <span className="text-2xl font-semibold tabular-nums">{value}</span>
        <span className="truncate text-xs text-muted-foreground">{detail}</span>
      </Card>
    </Link>
  )
}

export function HomeOverview() {
  const t = useT()
  const { data: people } = usePeople()
  const { data: machines } = useMachines()
  const { data: kno } = useKno()
  const { data: ws } = useWorkspace()
  const members = people?.members || []
  const busy = members.filter((m) => m.activity).length
  const online = (machines?.machines || []).filter((m) => m.online).length
  const models = people?.models.length ?? 0
  const projects = ws?.projects.length ?? 0
  return (
    <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <Tile to="/chat" icon={MessageCircle} title={t('nav.chat')} value={String(models)} detail={t('kok.home.models', { n: models })} tone={models ? 'ok' : 'warn'} />
      <Tile
        to="/people"
        icon={UsersRound}
        title={t('nav.people')}
        value={String(members.length)}
        detail={people?.paused_all ? t('kok.home.allPaused') : t('kok.home.busy', { n: busy })}
        tone={people?.paused_all ? 'warn' : busy ? 'ok' : 'idle'}
      />
      <Tile to="/machines" icon={Server} title={t('nav.machines')} value={`${online}/${machines?.machines.length ?? 0}`} detail={t('kok.home.online')} tone={online ? 'ok' : 'idle'} />
      <Tile
        to="/sessions"
        icon={FolderKanban}
        title={t('nav.sessions')}
        value={String(projects)}
        detail={kno?.connected ? t('kok.home.knoOn') : kno?.available ? t('kok.home.knoOff') : t('kok.home.knoNone')}
        tone={kno?.connected ? 'ok' : 'idle'}
      />
    </div>
  )
}

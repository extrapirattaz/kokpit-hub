// The top of the home page: the SSH link, the people, the models and the projects at a glance, the agents, the machines,
// what is being downloaded, then the services and shared folders of the server. Read from the same queries as the pages (nothing more is asked of the server).
import { Link } from 'react-router'
import { Boxes, FolderKanban, Server, UsersRound, type LucideIcon } from 'lucide-react'
import { useT, type TFn } from '@/i18n'
import { useEngines, useWorkspace } from '@/lib/queries'
import { Card, StatusDot } from '@/components/ui'
import { BUILT_IN } from './ProjectList'
import { useKno, useMachines, usePeople, type Machine } from './api'
import { MachineCard } from './MachinesPage'
import { HomeAgents } from './AgentMaker'
import { ConnectionCard } from './ConnectionCard'
import { canLink } from './link'
import { HomeDownloads } from './HomeDownloads'
import { ServerPanel } from './ServerPanel'

function Tile({ to, icon: Icon, title, value, detail, tone }: { to: string; icon: LucideIcon; title: string; value: string; detail: string; tone?: 'ok' | 'warn' | 'idle' }) {
  return (
    <Link to={to} className="rounded-xl focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">
      <Card className="grid h-full content-start gap-1 p-4 max-md:p-3 transition-colors hover:bg-fill-1">
        <span className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
          <Icon className="size-4 text-primary" />
          {title}
          {tone && <StatusDot tone={tone} className="ml-auto" />}
        </span>
        <span className="text-2xl font-semibold tabular-nums">{value}</span>
        <span className="truncate text-xs text-muted-foreground max-md:line-clamp-2 max-md:whitespace-normal">{detail}</span>
      </Card>
    </Link>
  )
}

declare global {
  /** Set by the Windows app (apps/windows): this computer's name, system and the harnesses on its PATH. */
  interface Window { __KOKPIT_DEVICE__?: { name: string; os: string; harnesses: string[]; sync?: boolean; /** The app opens a second window (op "window"). */ windows?: boolean; /** The app keeps the SSH link with the server. */ link?: boolean; /** The Hub may run harnesses on this computer (apps/windows/src/harness.rs). */ harness?: boolean; /** The app runs as administrator. */ admin?: boolean } }
}

/** The computer (or phone, or tablet) this page is open on. */
function thisDevice(t: TFn): Machine & { harnesses: string[] } {
  const app = window.__KOKPIT_DEVICE__
  const ua = navigator.userAgent
  const os = app?.os || (/iPad|iPhone|Macintosh.*Mobile/.test(ua) ? 'iOS' : /Android/.test(ua) ? 'Android' : /Windows/.test(ua) ? 'Windows' : /Mac/.test(ua) ? 'macOS' : /Linux/.test(ua) ? 'Linux' : '')
  const label = app?.name ? `${t('kok.home.thisComputer')} · ${app.name}` : t('kok.home.thisComputer')
  return { key: 'this-device', label, role: /Android|iOS/.test(os) ? 'phone' : 'main', os, online: true, servers: [], harnesses: app?.harnesses || [] }
}

/** Every machine: the AI server with its harnesses, the paired and named ones (NAS, VPS...), and this computer. */
function HomeMachines() {
  const t = useT()
  const { data } = useMachines()
  const { data: engines } = useEngines()
  const here = (engines?.engines || []).filter((e) => e.installed).map((e) => e.label)
  const device = thisDevice(t)
  return (
    <section className="mb-6 grid gap-3" aria-label={t('kok.home.machines')}>
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-sm font-medium text-muted-foreground">{t('kok.home.machines')}</h2>
        {window.__KOKPIT_DEVICE__?.harness && (
          <Link to="/settings/engine" className="text-sm font-medium text-primary hover:underline">
            {t('kok.pc.allow')}
          </Link>
        )}
      </div>
      <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,17rem),1fr))] gap-4">
        {(data?.machines || []).map((m) => (
          <MachineCard key={m.key} m={m} harnesses={m.key === 'here' ? here : undefined} />
        ))}
        <MachineCard m={device} harnesses={device.harnesses} />
      </div>
    </section>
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
  const projects = (ws?.projects || []).filter((p) => !BUILT_IN.includes(p.name)).length
  return (
    <>
      {canLink() && <ConnectionCard className="mb-6" more="/connection" />}
      <div className="mb-6 grid grid-cols-2 gap-4 max-md:gap-2 xl:grid-cols-4">
        <Tile to="/local-models" icon={Boxes} title={t('nav.localModels')} value={String(models)} detail={t('kok.home.models', { n: models })} tone={models ? 'ok' : 'warn'} />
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
          title={t('kok.home.projects')}
          value={String(projects)}
          detail={kno?.connected ? t('kok.home.knoOn') : kno?.available ? t('kok.home.knoOff') : t('kok.home.knoNone')}
          tone={kno?.connected ? 'ok' : 'idle'}
        />
      </div>
      <HomeAgents />
      <HomeMachines />
      <HomeDownloads />
      <ServerPanel />
    </>
  )
}

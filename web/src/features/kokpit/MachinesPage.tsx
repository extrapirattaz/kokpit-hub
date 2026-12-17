// Machines (/machines): this server, the computers paired to it and the model servers added in Local models, with
// their graphics cards and models, and the synchronisations watched (systemd units). Nothing here leaves the network.
import { HardDrive, Monitor, RefreshCw, Server, Smartphone, type LucideIcon } from 'lucide-react'
import { useT, type TKey } from '@/i18n'
import { Badge, Button, Card, EmptyState, Skeleton, StatusDot } from '@/components/ui'
import { Page, Section } from '@/components/shell/Page'
import { useMachines, type Machine } from './api'
import { FolderSync } from './FolderSync'
import { HereAgent } from './HereAgent'

const ICON: Record<string, LucideIcon> = { server: Server, storage: HardDrive, center: Monitor, phone: Smartphone, other: Monitor }

export default function MachinesPage() {
  const t = useT()
  const { data, isLoading, refetch, isFetching } = useMachines()
  return (
    <Page
      title={t('nav.machines')}
      description={t('kok.machines.desc')}
      actions={
        <Button size="sm" variant="outline" onClick={() => refetch()} loading={isFetching}>
          <RefreshCw />
          {t('kok.machines.refresh')}
        </Button>
      }
    >
      {isLoading || !data ? (
        <Skeleton className="h-48" />
      ) : (
        <div className="grid gap-8">
          {!data.local_models && <p className="text-sm text-muted-foreground">{t('kok.machines.localOff')}</p>}
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {data.machines.map((m) => (
              <MachineCard key={m.key} m={m} />
            ))}
          </div>
          <div id="here" className="grid gap-4">
            <HereAgent />
        <FolderSync />
          </div>
          <Section title={t('kok.machines.sync')} description={t('kok.machines.syncDesc')}>
            {data.sync.length === 0 ? (
              <EmptyState compact title={t('kok.machines.noSync')} />
            ) : (
              <Card className="divide-y">
                {data.sync.map((s) => (
                  <div key={s.unit} className="flex items-center justify-between px-4 py-2.5 text-sm">
                    <span className="font-mono text-[13px]">{s.unit}</span>
                    <span className="flex items-center gap-2 text-muted-foreground">
                      <StatusDot tone={s.state === 'active' ? 'ok' : 'warn'} />
                      {s.state === 'active' ? t('kok.machines.running') : s.state}
                    </span>
                  </div>
                ))}
              </Card>
            )}
          </Section>
        </div>
      )}
    </Page>
  )
}

export function MachineCard({ m, harnesses }: { m: Machine; harnesses?: string[] }) {
  const t = useT()
  const Icon = ICON[m.role] || Monitor
  const gb = (mb: number) => (mb / 1024).toFixed(1)
  return (
    <Card className="grid gap-3 p-4">
      <div className="flex items-center justify-between gap-2">
        <span className="flex min-w-0 items-center gap-2">
          <Icon className="size-4 shrink-0 text-primary" />
          <span className="truncate font-semibold">{m.label}</span>
        </span>
        <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <StatusDot tone={m.online ? 'ok' : 'idle'} />
          {t(m.online ? 'kok.machines.online' : 'kok.machines.offline')}
        </span>
      </div>
      <div className="flex flex-wrap gap-1.5">
        <Badge variant="muted">{t(`kok.role.${m.role}` as TKey)}</Badge>
        {m.os && <Badge variant="outline">{m.os}</Badge>}
        {!!m.ram_gb && <Badge variant="outline">{t('kok.machines.ram', { n: m.ram_gb })}</Badge>}
      </div>
      {(m.gpus || []).map((g, i) => (
        <div key={`${g.name}-${i}`} className="grid gap-1 text-xs">
          <div className="flex justify-between text-muted-foreground">
            <span className="truncate">{g.name}</span>
            <span className="tabular-nums">
              {gb(g.used_mb)} / {gb(g.total_mb)} Go · {g.busy} %
            </span>
          </div>
          <div className="h-1.5 overflow-hidden rounded-full bg-muted">
            <div className="h-full rounded-full bg-primary" style={{ width: `${Math.min(100, (g.used_mb / Math.max(g.total_mb, 1)) * 100)}%` }} />
          </div>
        </div>
      ))}
      {!!harnesses?.length && <p className="text-xs text-muted-foreground">{t('kok.machines.harnesses', { list: harnesses.join(', ') })}</p>}
      <ul className="grid gap-1 text-sm">
        {m.servers.length === 0 && <li className="text-muted-foreground">{t('kok.machines.noServer')}</li>}
        {m.servers.map((s) => (
          <li key={s.source} className="flex items-center justify-between">
            <span>{s.source === 'Harness' ? t('kok.machines.voice') : s.source}</span>
            <span className="text-xs text-muted-foreground">{s.ok ? t('kok.machines.models', { n: s.count }) : t('kok.machines.offline')}</span>
          </li>
        ))}
      </ul>
    </Card>
  )
}

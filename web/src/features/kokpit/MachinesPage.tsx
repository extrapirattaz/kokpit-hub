// Machines (/machines): this server, the computers paired to it and the model servers added in Local models, with
// their graphics cards and models, and the synchronisations watched (systemd units). Nothing here leaves the network.
// The owner names each machine and gives it a role (AI server, storage, data center, VPS...), and adds one by its
// address (a NAS, a rented VPS): it is then shown online when it answers on 22, 443 or 80.
import * as React from 'react'
import { useQuery } from '@tanstack/react-query'
import { Building2, Cloud, HardDrive, Monitor, Pencil, Plus, RefreshCw, Server, Smartphone, type LucideIcon } from 'lucide-react'
import { useT, type TKey } from '@/i18n'
import { Badge, Button, Card, EmptyState, FormField, Input, Select, Skeleton, StatusDot } from '@/components/ui'
import { Page, Section } from '@/components/shell/Page'
import { useForgetMachine, useMachines, useNameMachine, type Machine, type MachinesOverview } from './api'
import { call } from './appBridge'
import { HereAgent } from './HereAgent'

const ICON: Record<string, LucideIcon> = { server: Server, storage: HardDrive, center: Monitor, datacenter: Building2, vps: Cloud, phone: Smartphone, other: Monitor }
const ROLES = ['server', 'storage', 'center', 'datacenter', 'vps', 'phone', 'other'] as const     // = kokpit_machines.ROLES
const HOST_RE = /^[a-z0-9][a-z0-9-]*(\.[a-z0-9-]+)+$/                                           // = kokpit_machines.HOST_RE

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
          <MachineGrid data={data} editable />
          <AddMachine />
          <div id="here" className="grid gap-4">
            <HereAgent />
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

export function MachineCard({ m, harnesses, editable }: { m: Machine; harnesses?: string[]; editable?: boolean }) {
  const t = useT()
  const [editing, setEditing] = React.useState(false)
  const Icon = ICON[m.role] || Monitor
  const gb = (mb: number) => (mb / 1024).toFixed(1)
  return (
    <Card className="grid gap-3 p-4">
      <div className="flex items-center justify-between gap-2">
        <span className="flex min-w-0 items-center gap-2">
          <Icon className="size-4 shrink-0 text-primary" />
          <span className="truncate font-semibold">{m.label}</span>
        </span>
        <span className="flex shrink-0 items-center gap-1.5 text-xs text-muted-foreground">
          <StatusDot tone={m.online ? 'ok' : 'idle'} />
          {t(m.online ? 'kok.machines.online' : 'kok.machines.offline')}
          {editable && (
            <Button size="icon" variant="ghost" className="size-7" onClick={() => setEditing((e) => !e)} aria-label={t('kok.machines.edit')} title={t('kok.machines.edit')} data-testid={`kok-machine-edit-${m.key}`}>
              <Pencil />
            </Button>
          )}
        </span>
      </div>
      {editing && <MachineForm m={m} onDone={() => setEditing(false)} />}
      {m.note && !editing && <p className="text-sm text-muted-foreground">{m.note}</p>}
      <div className="flex flex-wrap gap-1.5">
        <Badge variant="muted">{t(`kok.role.${m.role}` as TKey)}</Badge>
        {m.os && <Badge variant="outline">{m.os}</Badge>}
        {!!m.ram_gb && <Badge variant="outline">{t('kok.machines.ram', { n: m.ram_gb })}</Badge>}
        {m.cpu_name && <Badge variant="outline">{m.cpu_name}</Badge>}
        {!!m.stats?.up_s && <Badge variant="outline">{t('kok.machines.up', { n: Math.floor(m.stats.up_s / 86400), h: Math.floor((m.stats.up_s % 86400) / 3600) })}</Badge>}
      </div>
      <Stats m={m} />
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

/** One bar: what is used of a whole. */
function Meter({ label, value, pct }: { label: string; value: string; pct: number }) {
  return (
    <div className="grid gap-1 text-xs">
      <div className="flex justify-between text-muted-foreground">
        <span className="truncate">{label}</span>
        <span className="tabular-nums">{value}</span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-muted">
        <div className={pct >= 90 ? 'h-full rounded-full bg-destructive' : 'h-full rounded-full bg-primary'} style={{ width: `${Math.min(100, Math.max(0, pct))}%` }} />
      </div>
    </div>
  )
}

/** Processor, memory and disks now. */
function Stats({ m }: { m: Machine }) {
  const t = useT()
  const s = m.stats || {}
  const disks = m.disks || (s.disk_total_gb ? [{ name: t('kok.machines.disk'), used_gb: s.disk_used_gb || 0, total_gb: s.disk_total_gb }] : [])
  return (
    <>
      {s.cpu !== undefined && <Meter label={t('kok.machines.cpu')} value={`${s.cpu} %`} pct={s.cpu} />}
      {!!s.ram_total_gb && <Meter label={t('kok.machines.memory')} value={`${s.ram_used_gb} / ${s.ram_total_gb} Go`} pct={((s.ram_used_gb || 0) / s.ram_total_gb) * 100} />}
      {disks.map((d) => (
        <Meter key={d.name} label={d.name} value={`${d.used_gb} / ${d.total_gb} Go`} pct={(d.used_gb / Math.max(d.total_gb, 1)) * 100} />
      ))}
    </>
  )
}

type PcInfo = Omit<Machine, 'key' | 'label' | 'role' | 'online' | 'servers'> & { name: string; admin?: boolean }

/** The machines, with the computer this page runs on first: read by the Windows app (nothing more in a browser). When it
 *  is paired, its card gets these figures; otherwise its name, role and note are kept by the server under its name. */
export function MachineGrid({ data, editable }: { data: MachinesOverview; editable?: boolean }) {
  const t = useT()
  const app = typeof window !== 'undefined' && !!window.ipc
  const { data: pc } = useQuery({ queryKey: ['kokpit', 'pc'], queryFn: () => call<PcInfo>('pcinfo', {}, 30_000), enabled: app, refetchInterval: 15_000, retry: false })
  const key = pc?.name.toLowerCase() || ''
  const same = (m: Machine) => !!pc && (m.key.toLowerCase() === key || String(m.label).toLowerCase() === key)
  const paired = data.machines.find(same)
  const named = data.labels?.[key] || {}
  const mine: Machine | null = !pc ? null
    : paired ? { ...paired, ...pc, key: paired.key, label: paired.label, role: paired.role, note: paired.note, online: true }
    : { ...pc, key, label: named.label || pc.name, role: named.role || 'center', note: named.note, online: true, servers: [] }
  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
      {mine && (
        <div className="grid content-start gap-1.5" data-testid="kok-this-pc">
          <span className="text-xs font-medium text-primary">{t('kok.machines.thisPc')}</span>
          <MachineCard m={mine} editable={editable} />
        </div>
      )}
      {data.machines.filter((m) => !same(m)).map((m) => (
        <MachineCard key={m.key} m={m} editable={editable} />
      ))}
    </div>
  )
}

/** Name, role and purpose of a machine; a machine added by its address can be forgotten. */
function MachineForm({ m, onDone }: { m: Machine; onDone: () => void }) {
  const t = useT()
  const name = useNameMachine()
  const forget = useForgetMachine()
  const [label, setLabel] = React.useState(m.label)
  const [role, setRole] = React.useState(m.role)
  const [note, setNote] = React.useState(m.note || '')
  const save = () => name.mutate({ key: m.key, label: label.trim(), role, note: note.trim() }, { onSuccess: onDone })
  return (
    <form className="grid gap-3 rounded-lg border p-3" onSubmit={(e) => (e.preventDefault(), save())}>
      <FormField label={t('kok.machines.name')}>
        <Input value={label} onChange={(e) => setLabel(e.target.value)} maxLength={40} />
      </FormField>
      <FormField label={t('kok.machines.role')}>
        <Select value={role} onValueChange={setRole} options={ROLES.map((r) => ({ value: r, label: t(`kok.role.${r}` as TKey) }))} aria-label={t('kok.machines.role')} />
      </FormField>
      <FormField label={t('kok.machines.note')}>
        <Input value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} placeholder={t('kok.machines.notePlaceholder')} />
      </FormField>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="sm" loading={name.isPending}>{t('kok.machines.save')}</Button>
        {m.kind === 'declared' && (
          <Button type="button" size="sm" variant="outline" loading={forget.isPending} onClick={() => forget.mutate(m.key, { onSuccess: onDone })}>
            {t('kok.machines.forget')}
          </Button>
        )}
      </div>
    </form>
  )
}

/** Add a machine by its address (an IP or a host name): a NAS, a VPS rented elsewhere, a data center. */
function AddMachine() {
  const t = useT()
  const name = useNameMachine()
  const [host, setHost] = React.useState('')
  const [label, setLabel] = React.useState('')
  const [role, setRole] = React.useState<string>('vps')
  const h = host.trim().toLowerCase()
  const ok = HOST_RE.test(h)
  const add = () => name.mutate({ key: h, label: label.trim() || h, role }, { onSuccess: () => (setHost(''), setLabel('')) })
  return (
    <Section title={t('kok.machines.add')} description={t('kok.machines.addDesc')}>
      <form className="grid items-end gap-3 sm:grid-cols-[1fr_1fr_12rem_auto]" onSubmit={(e) => (e.preventDefault(), ok && add())} data-testid="kok-machine-add">
        <FormField label={t('kok.machines.host')} error={h && !ok ? t('kok.machines.badHost') : undefined}>
          <Input value={host} onChange={(e) => setHost(e.target.value)} placeholder="vps.example.org" maxLength={120} data-testid="kok-machine-host" />
        </FormField>
        <FormField label={t('kok.machines.name')}>
          <Input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Hostinger" maxLength={40} />
        </FormField>
        <FormField label={t('kok.machines.role')}>
          <Select value={role} onValueChange={setRole} options={ROLES.map((r) => ({ value: r, label: t(`kok.role.${r}` as TKey) }))} aria-label={t('kok.machines.role')} />
        </FormField>
        <Button type="submit" disabled={!ok} loading={name.isPending}>
          <Plus /> {t('kok.machines.addGo')}
        </Button>
      </form>
    </Section>
  )
}

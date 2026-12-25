// The steps of the first start (/welcome): what each machine is for, the AI of this machine and the harnesses. Nothing
// here needs an AI: the server looks at the machines, installs an engine and a model, and downloads the harnesses.
import * as React from 'react'
import { useQuery } from '@tanstack/react-query'
import { Check, Download, Plus, Radar } from 'lucide-react'
import { useT, type TKey } from '@/i18n'
import { cn } from '@/lib/utils'
import { useEngines, useInstallEngine, useSaveEngines } from '@/lib/queries'
import type { Engine } from '@/lib/types'
import { Badge, Button, Select, Skeleton, Spinner } from '@/components/ui'
import { ProgressBar } from '@/components/ui/progress'
import { QRCode } from '@/components/ui/qr-code'
import { EngineLogo } from '@/engines/EngineLogo'
import { inferenceLabel } from '@/engines/inference'
import { Callout } from '@/features/common'
import { useFirst, useFirstChoose, useFirstPull, useMachines, useNameMachine, useScan, type FirstJob, type FirstState, type Machine } from '@/features/kokpit/api'
import { call } from '@/features/kokpit/appBridge'
import { ICON, ROLES, type PcInfo } from '@/features/kokpit/MachinesPage'
import { OnPcs, ThisPc } from '@/features/kokpit/PcHarnesses'

type Nav = { header: React.ReactNode; footer: (go: () => void | Promise<unknown>, busy?: boolean, disabled?: boolean) => React.ReactNode }
const RELEASES = 'https://github.com/extrapirattaz/kokpit-hub/releases/latest'
const alone = () => ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname)

/* ---------------------------------------------------------------- machines */
type Row = { key: string; label: string; role: string; why?: string; detail: string; mine?: boolean }

const specs = (t: ReturnType<typeof useT>, m: Partial<Machine>) =>
  [m.os && m.os[0].toUpperCase() + m.os.slice(1), m.cpu_name, m.ram_gb ? t('kok.machines.ram', { n: Math.round(m.ram_gb) }) : '', ...(m.gpus || []).map((g) => `${g.name} ${t('onb.gb', { n: Math.round(g.total_mb / 1024) })}`)].filter(Boolean).join(' · ')

export function MachinesStep({ header, footer }: Nav) {
  const t = useT()
  const { data } = useMachines()
  const app = !!window.ipc
  const { data: pc } = useQuery({ queryKey: ['kokpit', 'pc'], queryFn: () => call<PcInfo>('pcinfo', {}, 30_000), enabled: app, retry: false })
  const save = useNameMachine()
  const scan = useScan()
  const [roles, setRoles] = React.useState<Record<string, string>>({})
  const [added, setAdded] = React.useState<string[]>([])
  const rows: Row[] = (data?.machines || []).map((m) => ({
    key: m.key, label: m.label, detail: specs(t, m), why: m.asked ? m.advice?.why : undefined,
    role: m.asked ? m.advice?.role || m.role : m.role,
  }))
  const pcKey = pc?.name.toLowerCase() || ''
  if (pc && !rows.some((r) => r.key.toLowerCase() === pcKey || r.label.toLowerCase() === pcKey)) {
    const named = data?.labels?.[pcKey]
    rows.splice(1, 0, { key: pcKey, label: named?.label || pc.name, role: named?.role || 'main', why: named?.role ? undefined : 'desktop', detail: specs(t, pc), mine: true })
  }
  const found = (scan.data?.machines || []).filter((m) => !rows.some((r) => r.key === m.host))
  const go = async () => {
    for (const r of rows) await save.mutateAsync({ key: r.key, label: r.label, role: roles[r.key] || r.role })
    for (const m of found) if (added.includes(m.host)) await save.mutateAsync({ key: m.host, label: m.name, role: roles[m.host] || m.role })
  }
  const role = (key: string, now: string) => (
    <Select value={roles[key] || now} onValueChange={(v) => setRoles((x) => ({ ...x, [key]: v }))} options={ROLES.map((r) => ({ value: r, label: t(`kok.role.${r}` as TKey) }))} aria-label={t('kok.machines.role')} className="w-full sm:w-44" />
  )
  return (
    <>
      {header}
      {!data ? (
        <Skeleton className="h-40" />
      ) : (
        <div className="grid gap-8">
          <ul className="divide-y rounded-xl border" data-testid="onb-machines">
            {rows.map((r, i) => (
              <MachineRow key={r.key} icon={roles[r.key] || r.role} name={r.label} tag={i === 0 ? t('onb.machines.here') : r.mine ? t('kok.machines.thisPc') : ''} detail={r.detail}
                why={r.why && (!roles[r.key] || roles[r.key] === r.role) ? t('onb.machines.advised', { why: t(`onb.machines.why.${r.why}` as TKey) }) : ''}>
                {role(r.key, r.role)}
              </MachineRow>
            ))}
            {found.map((m) => (
              <MachineRow key={m.host} icon={roles[m.host] || m.role} name={m.name} detail={m.host}>
                {added.includes(m.host) ? role(m.host, m.role) : (
                  <Button size="sm" variant="outline" onClick={() => setAdded((x) => [...x, m.host])}><Plus /> {t('kok.machines.addGo')}</Button>
                )}
              </MachineRow>
            ))}
          </ul>
          <div className="flex flex-wrap items-center gap-3">
            <Button variant="outline" onClick={() => scan.mutate()} loading={scan.isPending} data-testid="onb-scan">
              <Radar /> {t(scan.isPending ? 'onb.machines.scanning' : 'onb.machines.scan')}
            </Button>
            {scan.data && !found.length && <span className="text-sm text-muted-foreground">{t('onb.machines.none')}</span>}
          </div>
          <div className="grid gap-4 border-t pt-6 sm:grid-cols-[1fr_auto] sm:items-start">
            <div className="grid gap-2 text-sm">
              <h2 className="font-medium">{t('onb.machines.others')}</h2>
              {alone() ? (
                <p className="text-muted-foreground">{t('onb.machines.alone')}</p>
              ) : (
                <>
                  <p className="text-muted-foreground">{t('onb.machines.othersDesc')}</p>
                  <p className="font-mono text-[13px]">{location.origin}</p>
                </>
              )}
              <a className="justify-self-start text-primary underline-offset-4 hover:underline" href={RELEASES} target="_blank" rel="noreferrer">{t('onb.machines.apps')}</a>
            </div>
            {!alone() && <QRCode value={location.origin} className="size-28 p-1" label={location.origin} />}
          </div>
        </div>
      )}
      {footer(go, save.isPending, !data)}
    </>
  )
}

function MachineRow({ icon, name, tag, detail, why, children }: { icon: string; name: string; tag?: string; detail: string; why?: string; children: React.ReactNode }) {
  const Icon = ICON[icon] || ICON.other
  return (
    <li className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center">
      <Icon className="size-5 shrink-0 text-primary max-sm:hidden" />
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-2 text-sm font-medium">{name}{tag && <Badge variant="muted">{tag}</Badge>}</p>
        <p className="text-[13px] break-words text-muted-foreground">{detail}</p>
        {why && <p className="text-[13px] text-muted-foreground">{why}</p>}
      </div>
      {children}
    </li>
  )
}

/* ---------------------------------------------------------------- the AI of this machine */
export function AiStep({ header, footer }: Nav) {
  const t = useT()
  const { data } = useFirst()
  const choose = useFirstChoose()
  const [picked, setPicked] = React.useState('')
  if (!data) return <>{header}<Skeleton className="h-60" />{footer(() => undefined, false, true)}</>
  const running = data.jobs.some((j) => j.state === 'running')
  const current = picked || data.default_model || data.models[0]?.id || ''
  const go = () => (current && current !== data.default_model ? choose.mutateAsync(current) : undefined)
  return (
    <>
      {header}
      <div className="grid gap-8">
        {data.models.length > 0 && (
          <section className="grid gap-3">
            <div>
              <h2 className="text-sm font-medium">{t('onb.ai.found')}</h2>
              <p className="text-[13px] text-muted-foreground">{t('onb.ai.foundDesc', { engines: [...new Set(data.models.map((m) => inferenceLabel(m.engine)))].join(', ') })}</p>
            </div>
            <div role="radiogroup" aria-label={t('onb.ai.found')} className="max-h-80 divide-y overflow-y-auto rounded-xl border" data-testid="onb-models">
              {data.models.map((m) => (
                <button key={m.id} type="button" role="radio" aria-checked={current === m.id} onClick={() => setPicked(m.id)}
                  className={cn('flex w-full items-center gap-3 px-4 py-2.5 text-left text-sm outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset', current === m.id && 'bg-primary/8')}>
                  <span className={cn('flex size-4 shrink-0 items-center justify-center rounded-full border', current === m.id && 'border-primary bg-primary text-primary-foreground')}>{current === m.id && <Check className="size-3" strokeWidth={3} />}</span>
                  <span className="min-w-0 flex-1 truncate font-mono text-[13px]">{m.name}</span>
                  <span className="shrink-0 text-xs text-muted-foreground">{inferenceLabel(m.engine)}{m.gb ? ` · ${t('onb.gb', { n: m.gb })}` : ''}{m.context ? ` · ${t(m.context < 32768 ? 'onb.ai.small' : 'onb.ai.context', { n: Math.round(m.context / 1024) })}` : ''}</span>
                </button>
              ))}
            </div>
          </section>
        )}
        <Downloads data={data} />
        <p className="text-[13px] text-muted-foreground">{t('onb.ai.other')}</p>
      </div>
      {footer(go, choose.isPending || running, running || !data.models.length)}
    </>
  )
}

/** Models that fit, one button each: the engine comes with the first one when none runs. */
function Downloads({ data }: { data: FirstState }) {
  const t = useT()
  const pull = useFirstPull()
  const running = data.jobs.some((j) => j.state === 'running')
  const none = !data.models.length
  const [open, setOpen] = React.useState(false)
  if (data.cannot_install) return <Callout tone="warning" title={t('onb.ai.cannot')}>{t(`onb.ai.cannot.${data.cannot_install}` as TKey)}</Callout>
  if (!none && !open && !data.jobs.length) return <Button variant="outline" className="justify-self-start" onClick={() => setOpen(true)}><Download /> {t('onb.ai.more')}</Button>
  return (
    <section className="grid gap-3">
      <div>
        <h2 className="text-sm font-medium">{t(none ? 'onb.ai.none' : 'onb.ai.more')}</h2>
        <p className="text-[13px] text-muted-foreground">
          {t(data.card ? 'onb.ai.card' : 'onb.ai.noCard', { n: data.memory_gb })} {none && t('onb.ai.engine')}
        </p>
      </div>
      <ul className="divide-y rounded-xl border" data-testid="onb-suggestions">
        {data.suggestions.map((s) => {
          const job = data.jobs.find((j) => j.id === s.name)
          return (
            <li key={s.name} className="grid gap-2 px-4 py-3">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                <span className="min-w-0 flex-1 truncate font-mono text-[13px]">{s.name}</span>
                {s.advised && <Badge variant="success">{t('onb.ai.advised')}</Badge>}
                {!s.fits && <span className="text-xs text-muted-foreground">{t('onb.ai.tooBig')}</span>}
                <span className="text-xs text-muted-foreground tabular-nums">{t('onb.gb', { n: s.gb })}</span>
                {s.installed ? (
                  <Badge variant="muted"><Check className="size-3" /> {t('onb.ai.installed')}</Badge>
                ) : (
                  <Button size="sm" variant={s.advised && none ? 'default' : 'outline'} disabled={running} loading={job?.state === 'running'} onClick={() => pull.mutate(s.name)} data-testid={`onb-pull-${s.name}`}>
                    {t(job?.state === 'failed' ? 'common.retry' : 'onb.ai.install')}
                  </Button>
                )}
              </div>
              {job && job.state !== 'done' && <JobLine job={job} />}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function JobLine({ job }: { job: FirstJob }) {
  const t = useT()
  if (job.state === 'failed') return <p role="alert" className="text-[13px] text-destructive">{job.error}</p>
  const gb = (n: number) => (n / 1e9).toFixed(1)
  return (
    <div className="grid gap-1.5 text-xs text-muted-foreground" aria-live="polite">
      <div className="flex justify-between">
        <span>{t(`onb.ai.step.${job.step || 'start'}` as TKey)}</span>
        {!!job.total && <span className="tabular-nums">{t('onb.gb', { n: `${gb(job.done)} / ${gb(job.total)}` })}</span>}
      </div>
      <ProgressBar value={job.done} max={job.total || 1} grow />
    </div>
  )
}

/* ---------------------------------------------------------------- harnesses */
export function HarnessStep({ header, footer }: Nav) {
  const { data } = useEngines()
  const save = useSaveEngines()
  const list = (data?.engines || []).filter((e) => e.status !== 'planned')
  const ready = list.filter((e) => e.installed)
  const [main, setMain] = React.useState('')
  const current = main || (ready.some((e) => e.id === data?.active) ? data!.active : ready[0]?.id || '')
  const go = () => (current && current !== data?.active ? save.mutateAsync({ engine: current }) : undefined)
  return (
    <>
      {header}
      <ThisPc />
      {!data ? <Skeleton className="h-60" /> : (
        <ul className="divide-y rounded-xl border" data-testid="onb-harnesses">
          {list.map((e) => <HarnessRow key={e.id} e={e} main={current === e.id} onMain={() => setMain(e.id)} several={ready.length > 1} />)}
        </ul>
      )}
      {footer(go, save.isPending, !ready.length)}
    </>
  )
}

function HarnessRow({ e, main, onMain, several }: { e: Engine; main: boolean; onMain: () => void; several: boolean }) {
  const t = useT()
  const install = useInstallEngine()
  const busy = install.isPending || e.installing
  return (
    <li className="flex flex-wrap items-center gap-3 px-4 py-3">
      <EngineLogo id={e.id} label={e.label} className="size-6" />
      <div className="min-w-0 flex-1 basis-56">
        <p className="text-sm font-medium">{e.label}</p>
        <p className="text-[13px] text-muted-foreground">{t(`engines.about.${e.id}` as TKey)}</p>
      </div>
      {e.installed ? (
        main ? <Badge variant="success"><Check className="size-3" /> {t(several ? 'onb.harness.main' : 'onb.ai.installed')}</Badge>
          : <Button size="sm" variant="ghost" onClick={onMain}>{t('onb.harness.setMain')}</Button>
      ) : (
        <Button size="sm" variant="outline" disabled={busy} onClick={() => install.mutate(e.id)} data-testid={`onb-harness-${e.id}`}>
          {busy ? <Spinner /> : <Download />} {t(busy ? 'engines.install.busy' : 'onb.ai.install')}
        </Button>
      )}
      <div className="basis-full pl-9 empty:hidden"><OnPcs e={e} /></div>
    </li>
  )
}

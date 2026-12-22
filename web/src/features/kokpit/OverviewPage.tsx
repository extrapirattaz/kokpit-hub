// Overview (/overview): the SSH link, the load of the machines, the services of the server, the folders both sides share
// and the ways into Ubuntu. The same in Normal and Project mode, on a computer and on a phone.
import * as React from 'react'
import { Link } from 'react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Activity, ExternalLink, Folder, RotateCw, ScrollText, SquareTerminal } from 'lucide-react'
import { useT, type TKey } from '@/i18n'
import { api, errorMessage } from '@/lib/api'
import { Button, Card, confirm, Dialog, DialogContent, DialogTitle, Skeleton, Spinner, StatusDot, toast } from '@/components/ui'
import { Page, Section } from '@/components/shell/Page'
import { useMachines, useShared } from './api'
import { ConnectionCard } from './ConnectionCard'
import { canLink, useLink, useLinkAction } from './link'
import { MachineGrid } from './MachinesPage'

type Service = { key: string; name: string; port: number; up: boolean; state: string; unit: boolean }
type SharedFolder = { key: string; path: string; mounted: boolean | null; readable: boolean }
type Overview = { host: string; services: Service[]; folders: SharedFolder[] }
const KEY = ['kokpit', 'services'] as const
/** The name of a service among the link's addresses (apps/windows/src/ssh.rs FORWARDS). */
const forward = (key: string) => (key === 'router' ? '' : key)

export default function OverviewPage() {
  const t = useT()
  const { data: machines } = useMachines()
  const { data } = useQuery({ queryKey: KEY, queryFn: () => api.get<Overview>('/api/kokpit/services'), refetchInterval: 15_000 })
  const { data: shared } = useShared()
  const { data: link } = useLink()
  const act = useLinkAction(t)
  const folders: SharedFolder[] = [...(shared?.exists ? [{ key: 'shared', path: shared.path, mounted: null, readable: true }] : []), ...(data?.folders || [])]
  return (
    <Page title={t('nav.overview')} description={t('kok.over.desc')} width="wide">
      <div className="grid grid-cols-1 gap-8">
        <ConnectionCard more="/connection" />
        <Section title={t('kok.over.machines')}>{machines ? <MachineGrid data={machines} /> : <Skeleton className="h-48" />}</Section>
        <div className="grid grid-cols-1 items-start gap-8 xl:grid-cols-2 xl:gap-6">
          <Section title={t('kok.over.services', { host: data?.host || 'Ubuntu' })}>
            {!data ? <Skeleton className="h-48" /> : !data.services.length ? <p className="text-sm text-muted-foreground">{t('kok.over.noServices')}</p> : (
              <Card className="divide-y">{data.services.map((s) => <ServiceRow key={s.key} s={s} />)}</Card>
            )}
          </Section>
          <div className="grid grid-cols-1 gap-8">
            <Section title={t('kok.over.folders')} description={t('kok.over.foldersDesc')}>
              <Card className="divide-y">
                {folders.map((f) => {
                  const there = f.mounted !== false && f.readable
                  const row = (
                    <>
                      <Folder className="size-4 shrink-0 text-primary" />
                      <span className="grid min-w-0 flex-1">
                        <span className="truncate font-medium">{t(`kok.over.folder.${f.key}` as TKey)}</span>
                        <span className="truncate font-mono text-xs text-muted-foreground">{f.path}</span>
                      </span>
                      {f.mounted === false && <span className="text-xs text-muted-foreground max-sm:basis-full max-sm:pl-7 sm:shrink-0">{t('kok.over.unmounted')}</span>}
                    </>
                  )
                  const look = 'flex items-center gap-3 max-sm:flex-wrap max-sm:gap-y-1 px-4 py-2.5 text-sm'
                  return there ? <Link key={f.key} to={`/files?path=${encodeURIComponent(f.path)}`} className={`${look} outline-none hover:bg-fill-1 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset`}>{row}</Link>
                    : <div key={f.key} className={look}>{row}</div>
                })}
              </Card>
            </Section>
            <Section title={t('kok.over.admin')}>
              <div className="flex flex-wrap gap-2">
                {canLink() && <Button variant="outline" disabled={!link?.to} onClick={() => act.mutate({ do: 'terminal' })}><SquareTerminal /> {t('kok.link.terminal')}</Button>}
                {canLink() && <Button variant="outline" disabled={!link?.ports.some((p) => p.name === 'cockpit' && p.open)} onClick={() => act.mutate({ do: 'open', name: 'cockpit' })}><ExternalLink /> {t('kok.over.console')}</Button>}
                <Button variant="outline" asChild><Link to="/settings/system"><Activity /> {t('kok.over.system')}</Link></Button>
              </div>
            </Section>
          </div>
        </div>
      </div>
    </Page>
  )
}

function ServiceRow({ s }: { s: Service }) {
  const t = useT()
  const qc = useQueryClient()
  const { data: link } = useLink()
  const act = useLinkAction(t)
  const [busy, setBusy] = React.useState(false)
  const [journal, setJournal] = React.useState(false)
  const name = forward(s.key)
  const open = !!link?.ports.some((p) => p.name === name && p.open)
  const act2 = async (action: 'start' | 'restart') => {
    if (action === 'restart' && !(await confirm({ title: t('kok.over.restartAsk', { name: s.name }), description: t('kok.over.restartDesc'), confirmText: t('kok.over.restart') }))) return
    setBusy(true)
    try {
      await api.post(`/api/kokpit/services/${s.key}/${action}`)
    } catch (e) {
      toast.error(t('kok.over.failed'), errorMessage(e))
    } finally {
      setBusy(false)
      void qc.invalidateQueries({ queryKey: KEY })
    }
  }
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-2.5 text-sm" data-testid={`kok-service-${s.key}`}>
      <StatusDot tone={s.up ? 'ok' : 'warn'} />
      <span className="grid min-w-0 flex-1 basis-32">
        <span className="truncate font-medium">{s.name}</span>
        <span className="text-xs text-muted-foreground">{t(s.up ? 'kok.over.up' : 'kok.over.down')}</span>
      </span>
      <span className="flex flex-wrap gap-1.5">
        {canLink() && name && <Button size="sm" variant="outline" disabled={!open || !s.up} title={open ? undefined : t('kok.over.openHint')} onClick={() => act.mutate({ do: 'open', name })}><ExternalLink /> {t('kok.over.open')}</Button>}
        {s.unit && <Button size="sm" variant="outline" loading={busy} onClick={() => void act2(s.up ? 'restart' : 'start')}><RotateCw /> {t(s.up ? 'kok.over.restart' : 'kok.over.start')}</Button>}
        {s.unit && <Button size="sm" variant="ghost" onClick={() => setJournal(true)}><ScrollText /> {t('kok.over.journal')}</Button>}
      </span>
      {journal && <Journal s={s} onClose={() => setJournal(false)} />}
    </div>
  )
}

function Journal({ s, onClose }: { s: Service; onClose: () => void }) {
  const t = useT()
  const { data, error } = useQuery({ queryKey: [...KEY, 'journal', s.key], queryFn: () => api.get<{ text: string }>(`/api/kokpit/services/${s.key}/journal`), staleTime: 0 })
  const box = React.useRef<HTMLPreElement>(null)
  React.useEffect(() => box.current?.scrollTo({ top: box.current.scrollHeight }), [data])
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-4xl" aria-describedby={undefined}>
        <DialogTitle>{t('kok.over.journalOf', { name: s.name })}</DialogTitle>
        {error ? <p className="text-sm text-destructive">{errorMessage(error)}</p> : !data ? <Spinner /> : (
          <pre ref={box} tabIndex={0} className="max-h-[60dvh] overflow-auto rounded-md bg-muted p-3 font-mono text-xs whitespace-pre-wrap [overflow-wrap:anywhere]">{data.text || t('kok.over.journalEmpty')}</pre>
        )}
      </DialogContent>
    </Dialog>
  )
}

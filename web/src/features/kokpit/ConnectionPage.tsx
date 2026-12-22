// SSH and synchronisation (/connection): the link of this computer with the server and what goes through it, the folders
// kept the same on both, and the models VS Code shows.
import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Code2, FolderOpen, Plus, X } from 'lucide-react'
import { useT, type TKey } from '@/i18n'
import { api, errorMessage } from '@/lib/api'
import { Button, Card, EmptyState, FormField, Input, Select, StatusDot, Switch, toast } from '@/components/ui'
import { Page, Section } from '@/components/shell/Page'
import { usePickFolder } from './appBridge'
import { ConnectionCard } from './ConnectionCard'
import { canSync, FolderSync } from './FolderSync'
import { canLink, makeModel, thousands, useApplied, useLink, useLinkAction, applyVscode, vscodeKey, type LinkState, type ListedModel } from './link'

const PORT_NAMES: Record<string, string> = { ollama: 'Ollama', hermes: 'Hermès', n8n: 'n8n', comfyui: 'ComfyUI', cockpit: 'Cockpit' }
const SIZES = [16, 32, 64, 128, 256, 512]

export default function ConnectionPage() {
  const t = useT()
  const { data: link } = useLink()
  return (
    <Page title={t('nav.connection')}>
      <div className="grid grid-cols-1 gap-8">
        <ConnectionCard />
        {link && <LinkSettings key={link.to} link={link} />}
        {link && <Ports link={link} />}
        {link?.share.possible && <Share link={link} />}
        {canSync() ? <FolderSync /> : !canLink() && (
          <Section title={t('kok.sync.title')}><p className="text-sm text-muted-foreground">{t('kok.link.syncApp')}</p></Section>
        )}
        <VscodeModels />
      </div>
    </Page>
  )
}

function LinkSettings({ link }: { link: LinkState }) {
  const t = useT()
  const act = useLinkAction(t)
  const [to, setTo] = React.useState(link.to || link.suggested)
  return (
    <Section title={t('kok.link.settings')} description={t('kok.link.settingsDesc')}>
      <Card className="grid gap-4 p-4">
        <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => (e.preventDefault(), act.mutate({ do: 'set', to, ...(!link.to && { auto: true }) }))}>
          <div className="min-w-0 flex-1 basis-60">
            <FormField label={t('kok.link.address')}><Input value={to} onChange={(e) => setTo(e.target.value)} maxLength={200} spellCheck={false} autoCapitalize="off" data-testid="kok-link-to" /></FormField>
          </div>
          <Button type="submit" variant="outline" disabled={!to.trim() || to.trim() === link.to} loading={act.isPending}>{t('kok.link.save')}</Button>
        </form>
        <label className="flex items-center justify-between gap-3 text-sm">
          {t('kok.link.auto')}
          <Switch checked={link.auto} disabled={!link.to} onCheckedChange={(auto) => act.mutate({ do: 'set', auto })} />
        </label>
      </Card>
    </Section>
  )
}

function Ports({ link }: { link: LinkState }) {
  const t = useT()
  return (
    <Section title={t('kok.link.ports')} description={t('kok.link.portsDesc')}>
      <Card className="divide-y">
        {link.ports.map((p) => (
          <div key={p.name} className="flex flex-wrap items-center gap-x-3 gap-y-0.5 px-4 py-2.5 text-sm">
            <StatusDot tone={p.open ? 'ok' : 'idle'} />
            <span className="font-medium">{PORT_NAMES[p.name] || t(`kok.link.port.${p.name}` as TKey)}</span>
            <span className="font-mono text-xs text-muted-foreground">127.0.0.1:{p.here}</span>
            <span className="ml-auto text-xs text-muted-foreground">{t(!p.open ? 'kok.link.portClosed' : p.ours ? 'kok.link.portOurs' : 'kok.link.portOther')}</span>
          </div>
        ))}
      </Card>
    </Section>
  )
}

function Share({ link }: { link: LinkState }) {
  const t = useT()
  const act = useLinkAction(t)
  const pick = usePickFolder((share) => act.mutate({ do: 'set', share }))
  const { dir, up, error } = link.share
  return (
    <Section title={t('kok.link.share')} description={t('kok.link.shareDesc')}>
      <Card className="grid gap-3 p-4 text-sm">
        {dir ? (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <StatusDot tone={up ? 'ok' : 'idle'} />
            <span className="min-w-0 truncate font-mono text-xs" title={dir}>{dir}</span>
            <span className="text-muted-foreground">{t(up ? 'kok.link.shareUp' : 'kok.link.shareDown')}</span>
          </div>
        ) : <p className="text-muted-foreground">{t('kok.link.shareNone')}</p>}
        {dir && error && <p className="break-words text-destructive">{error}</p>}
        <div className="flex flex-wrap gap-2">
          {dir && <Button size="sm" variant="outline" onClick={() => act.mutate({ do: 'folder' })}><FolderOpen /> {t('kok.link.shareOpen')}</Button>}
          <Button size="sm" variant="outline" onClick={pick}>{t('kok.here.pick')}</Button>
          {dir && <Button size="sm" variant="ghost" onClick={() => act.mutate({ do: 'set', share: '' })}>{t('kok.link.shareStop')}</Button>}
        </div>
      </Card>
    </Section>
  )
}

type Details = { model: string; context: number; widest: number; contexts: Record<string, number>; tools: boolean }

function VscodeModels() {
  const t = useT()
  const qc = useQueryClient()
  const applied = useApplied()
  const { data } = useQuery({ queryKey: vscodeKey, queryFn: () => api.get<{ models: ListedModel[] }>('/api/kokpit/vscode'), refetchInterval: 30_000 })
  const { data: choices } = useQuery({ queryKey: [...vscodeKey, 'choices'], queryFn: () => api.get<{ models: string[] }>('/api/kokpit/models/choices') })
  const [model, setModel] = React.useState('')
  const [context, setContext] = React.useState('0')
  const [busy, setBusy] = React.useState(false)
  const { data: d, error } = useQuery({ queryKey: [...vscodeKey, 'details', model], queryFn: () => api.get<Details>('/api/kokpit/models/details', { model }), enabled: !!model, retry: false })
  const listed = data?.models || []
  const sizes = !d ? [] : Object.keys(d.contexts).length ? [...new Set(Object.values(d.contexts))].filter((n) => n < d.widest) : SIZES.map((k) => k * 1024).filter((n) => n < d.widest)
  const change = async (what: () => Promise<unknown>) => {
    setBusy(true)
    try {
      await what()
    } catch (e) {
      toast.error(t('kok.make.failed'), errorMessage(e))
    } finally {
      setBusy(false)
      void qc.invalidateQueries({ queryKey: vscodeKey })
    }
  }
  return (
    <Section title={t('kok.vscode.title')} description={t('kok.vscode.desc')}>
      <Card className="grid gap-4 p-4 text-sm">
        {!listed.length ? <EmptyState compact icon={Code2} title={t('kok.vscode.none')} /> : (
          <ul className="grid gap-1">
            {listed.map((m) => (
              <li key={m.id} className="flex items-center gap-3">
                <span className="min-w-0 flex-1 truncate font-mono text-xs" title={m.id}>{m.id}</span>
                <span className="shrink-0 text-xs text-muted-foreground">{t('kok.vscode.size', { n: thousands(m.context) })}</span>
                <Button size="icon-sm" variant="ghost" disabled={busy} aria-label={t('kok.vscode.remove', { model: m.id })} title={t('kok.vscode.remove', { model: m.id })}
                  onClick={() => void change(() => api.del(`/api/kokpit/vscode?model=${encodeURIComponent(m.id)}`).then(applyVscode))}><X /></Button>
              </li>
            ))}
          </ul>
        )}
        {listed.length > 0 && (
          <p className={applied.error ? 'text-destructive' : 'text-muted-foreground'}>
            {!canLink() ? t('kok.vscode.waiting') : applied.error || t(!applied.installed ? 'kok.vscode.missing' : applied.done ? 'kok.vscode.applied' : 'kok.vscode.waiting')}
          </p>
        )}
        <form className="grid items-end gap-3 sm:grid-cols-[1fr_12rem_auto]" onSubmit={(e) => (e.preventDefault(), void change(() => makeModel({ model, context: Number(context), vscode: true })))}>
          <FormField label={t('kok.vscode.model')}>
            <Select value={model} onValueChange={(v) => (setModel(v), setContext('0'))} options={(choices?.models || []).map((m) => ({ value: m, label: m }))} aria-label={t('kok.vscode.model')} />
          </FormField>
          <FormField label={t('kok.vscode.context')}>
            <Select value={context} onValueChange={setContext} disabled={!d} aria-label={t('kok.vscode.context')}
              options={[{ value: '0', label: d ? t('kok.vscode.widest', { n: thousands(d.widest) }) : '…' }, ...sizes.map((n) => ({ value: String(n), label: t('kok.vscode.size', { n: thousands(n) }) }))]} />
          </FormField>
          <Button type="submit" disabled={!d || busy} loading={busy}><Plus /> {t('kok.vscode.add')}</Button>
        </form>
        {error && <p className="text-destructive">{errorMessage(error)}</p>}
        {d && !d.tools && <p className="text-warning">{t('kok.vscode.noTools')}</p>}
      </Card>
    </Section>
  )
}

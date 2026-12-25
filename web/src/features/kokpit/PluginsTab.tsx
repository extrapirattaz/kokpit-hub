// Connectors > Plugins: Claude Code's plugins and their marketplaces. What a plugin adds (commands, skills, agents, the
// commands it runs by itself, MCP servers) is read before it is installed, in the window that installs it - the one an
// adviser opens too (`?tab=plugins&add=<name@marketplace>`) - and under each plugin once it is there.
import * as React from 'react'
import { useSearchParams } from 'react-router'
import { ChevronDown, ExternalLink, Plus, Puzzle, Search, Trash2 } from 'lucide-react'
import { useT, type TKey } from '@/i18n'
import { errorMessage } from '@/lib/api'
import { cn } from '@/lib/utils'
import { Badge, Button, Card, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, EmptyState, Input, Skeleton, Spinner, Switch, toast } from '@/components/ui'
import { Section } from '@/components/shell/Page'
import { Callout } from '@/features/common'
import { ImportEverything } from './ImportEverything'
import { usePluginAction, usePluginContents, usePlugins, useRemoveMarketplace, type InstalledPlugin, type PluginContents } from './connectorsApi'

const SHOWN_MAX = 80
export const match = (q: string, ...texts: (string | undefined)[]) => !q || texts.some((x) => x?.toLowerCase().includes(q.toLowerCase()))

export function PluginsTab({ on }: { on: boolean }) {
  const t = useT()
  const { data, isLoading, error } = usePlugins(on)
  const act = usePluginAction()
  const dropMarket = useRemoveMarketplace()
  const [q, setQ] = React.useState('')
  const [source, setSource] = React.useState('')
  const [params, setParams] = useSearchParams()
  const adding = params.get('add') || ''
  const add = (id: string) => setParams({ tab: 'plugins', ...(id && { add: id }) }, { replace: true })
  if (error) return <Callout tone="error">{errorMessage(error)}</Callout>
  if (isLoading || !data) return <Skeleton className="h-64" />
  const available = data.available.filter((p) => !p.installed && match(q, p.name, p.description, p.marketplaceName))
  return (
    <div className="grid gap-8">
      <Section title={t('kok.conn.plugins.installed', { count: data.installed.length })} description={t('kok.conn.plugins.desc')}>
        <ImportEverything plugins />
        {data.installed.length ? (
          <div className="divide-y rounded-xl border">
            {data.installed.map((p) => <Installed key={p.id} p={p} />)}
          </div>
        ) : (
          <EmptyState compact icon={Puzzle} title={t('kok.conn.plugins.none')} description={t('kok.conn.plugins.noneDesc')} />
        )}
      </Section>
      <Section title={t('kok.conn.plugins.markets')} description={t('kok.conn.plugins.marketsDesc')}>
        <div className="flex flex-wrap gap-2">
          {data.marketplaces.map((m) => (
            <Badge key={m.name} variant="outline" className="gap-1.5 py-1">
              {m.name}
              <button type="button" aria-label={t('kok.conn.remove')} onClick={() => dropMarket.mutate(m.name)} className="opacity-60 hover:opacity-100">×</button>
            </Badge>
          ))}
          {data.suggested?.map((m) => (
            <Button key={m.name} size="sm" variant="outline" className="h-7" title={t('kok.plug.large')} disabled={act.isPending} onClick={() => act.mutate({ path: 'marketplaces', source: m.repo })}><Plus /> {m.name}</Button>
          ))}
        </div>
        <form className="flex max-w-lg gap-2" onSubmit={(e) => { e.preventDefault(); act.mutate({ path: 'marketplaces', source }, { onSuccess: () => setSource('') }) }}>
          <Input value={source} onChange={(e) => setSource(e.target.value)} placeholder="owner/repo · https://github.com/…" aria-label={t('kok.conn.plugins.addMarket')} />
          <Button type="submit" variant="outline" disabled={!source.trim()} loading={act.isPending}><Plus /> {t('kok.conn.plugins.addMarket')}</Button>
        </form>
      </Section>
      <Section title={t('kok.conn.plugins.catalog', { count: data.available.length })}>
        {data.loading && <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground"><Spinner className="size-4" /> {t('kok.plug.loading')}</p>}
        <div className="relative max-w-md">
          <Search className="absolute top-2.5 left-2.5 size-4 text-muted-foreground" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('kok.conn.plugins.search')} aria-label={t('kok.conn.plugins.search')} className="pl-8" />
        </div>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {available.slice(0, SHOWN_MAX).map((p) => (
            <Card key={p.pluginId} className="grid content-between gap-2 p-4" data-testid={`plugin-${p.pluginId}`}>
              <div className="grid gap-1">
                <span className="flex items-center gap-2 text-sm font-semibold">{p.name} <Badge variant="muted">{p.marketplaceName}</Badge></span>
                <p className="line-clamp-3 text-xs text-muted-foreground">{p.description}</p>
              </div>
              <Button size="sm" className="w-fit" onClick={() => add(p.pluginId)}><Plus /> {t('kok.conn.plugins.install')}</Button>
            </Card>
          ))}
        </div>
        {available.length > SHOWN_MAX && <p className="text-xs text-muted-foreground">{t('kok.conn.plugins.more', { count: available.length - SHOWN_MAX })}</p>}
      </Section>
      {adding && <InstallDialog id={adding} here={data.installed.some((p) => p.id === adding)} onClose={() => add('')} />}
    </div>
  )
}

function Installed({ p }: { p: InstalledPlugin }) {
  const t = useT()
  const act = usePluginAction()
  const [open, setOpen] = React.useState(false)
  const panel = React.useId()
  return (
    <div className="px-4 py-2.5" data-testid={`installed-${p.id}`}>
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" className="flex min-w-0 flex-1 items-center gap-2 rounded text-left outline-none focus-visible:ring-2 focus-visible:ring-ring" aria-expanded={open} aria-controls={panel} onClick={() => setOpen(!open)}>
          <ChevronDown className={cn('size-4 shrink-0 text-muted-foreground transition-transform', !open && '-rotate-90')} />
          <span className="grid min-w-0">
            <span className="font-mono text-[13px]">{p.id} {p.version && <span className="text-muted-foreground">{p.version}</span>}</span>
            <span className="truncate text-xs text-muted-foreground">{p.summary || t('kok.plug.see')}</span>
          </span>
        </button>
        <Switch checked={p.enabled} onCheckedChange={(v) => act.mutate({ path: 'enable', id: p.id, on: v })} aria-label={t('kok.conn.plugins.enabled')} />
        <Button size="sm" variant="ghost" onClick={() => act.mutate({ path: 'uninstall', id: p.id })}><Trash2 /> {t('kok.conn.remove')}</Button>
      </div>
      {open && <div id={panel} className="mx-unfold py-3 pl-6"><Adds id={p.id} /></div>}
    </div>
  )
}

/** The one way in: what it adds and what it will run, then the button. */
function InstallDialog({ id, here, onClose }: { id: string; here: boolean; onClose: () => void }) {
  const t = useT()
  const act = usePluginAction()
  const { data } = usePluginContents(id)
  const install = () =>
    act.mutate({ path: 'install', id }, {
      onSuccess: () => {
        toast.success(t('kok.conn.added', { name: id.split('@')[0] }), t('kok.plug.ready'))
        onClose()
      },
    })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[85dvh] max-w-xl overflow-y-auto" data-testid="plugin-dialog">
        <DialogHeader>
          <DialogTitle>{id.split('@')[0]}</DialogTitle>
          <DialogDescription>{data?.description || t('kok.plug.from', { market: id.split('@')[1] || '' })}</DialogDescription>
        </DialogHeader>
        <Adds id={id} />
        <Callout tone="warning">{t('kok.plug.trust')}</Callout>
        <DialogFooter>
          {data?.homepage && <Button variant="ghost" asChild><a href={data.homepage} target="_blank" rel="noreferrer"><ExternalLink /> {t('kok.plug.page')}</a></Button>}
          <Button variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
          <Button onClick={install} loading={act.isPending} disabled={here} data-testid="plugin-install"><Plus /> {t(here ? 'kok.conn.on' : 'kok.conn.plugins.install')}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

const KINDS = ['commands', 'skills', 'agents', 'mcp'] as const

/** What a plugin adds, part by part. */
function Adds({ id }: { id: string }) {
  const t = useT()
  const { data, error } = usePluginContents(id)
  if (error) return <Callout tone="error">{errorMessage(error)}</Callout>
  if (!data) return <Skeleton className="h-24" />
  if (!data.known) return <p className="text-sm text-muted-foreground" data-testid="plugin-unknown">{t('kok.plug.later')}</p>
  const empty = !data.hooks.length && !data.draws && KINDS.every((k) => !data[k].length)
  return (
    <div className="grid gap-4 text-sm" data-testid="plugin-adds">
      {KINDS.map((k) => !!data[k].length && <Part key={k} kind={k} rows={data[k]} />)}
      {data.hooks.length > 0 && (
        <div className="grid gap-1">
          <h4 className="font-semibold">{t('kok.plug.hooks', { count: data.hooks.length })}</h4>
          <p className="text-xs text-muted-foreground">{t('kok.plug.hooksDesc')}</p>
          <ul className="grid gap-1">
            {data.hooks.map((h, i) => (
              <li key={i} className="grid gap-0.5 rounded-md bg-muted px-2.5 py-1.5">
                <span className="text-xs">{WHEN.has(h.event) ? t(`kok.plug.on.${h.event}` as TKey) : h.event}{h.message && <span className="text-muted-foreground"> · {h.message}</span>}</span>
                <code tabIndex={0} className="block max-h-32 overflow-y-auto font-mono text-[11px] break-all whitespace-pre-wrap text-muted-foreground">{h.command}</code>
              </li>
            ))}
          </ul>
        </div>
      )}
      {data.draws && <p className="text-xs text-muted-foreground">{t('kok.plug.draws')}</p>}
      {empty && <p className="text-muted-foreground">{t('kok.plug.empty')}</p>}
    </div>
  )
}
const WHEN = new Set(['SessionStart', 'SessionEnd', 'UserPromptSubmit', 'PreToolUse', 'PostToolUse', 'Stop', 'SubagentStart', 'SubagentStop', 'PreCompact', 'Notification'])
const FEW = 8

function Part({ kind, rows }: { kind: (typeof KINDS)[number]; rows: PluginContents[(typeof KINDS)[number]] }) {
  const t = useT()
  const [all, setAll] = React.useState(false)
  return (
    <div className="grid gap-1">
      <h4 className="font-semibold">{t(`kok.plug.${kind}`, { count: rows.length })}</h4>
      <ul className="grid gap-1">
        {(all ? rows : rows.slice(0, FEW)).map((r) => (
          <li key={r.name} className="grid gap-x-2 sm:grid-cols-[minmax(8rem,auto)_minmax(0,1fr)]">
            <code className="font-mono text-[13px]">{kind === 'commands' || kind === 'skills' ? '/' : ''}{r.name}</code>
            {r.target ? <code tabIndex={0} className="block max-h-32 overflow-y-auto font-mono text-[11px] break-all whitespace-pre-wrap text-muted-foreground">{r.target}</code> : <span className="line-clamp-2 text-xs text-muted-foreground sm:pt-0.5">{r.description}</span>}
          </li>
        ))}
      </ul>
      {!all && rows.length > FEW && <Button size="sm" variant="ghost" className="w-fit" onClick={() => setAll(true)}>{t('kok.plug.more', { count: rows.length - FEW })}</Button>}
    </div>
  )
}

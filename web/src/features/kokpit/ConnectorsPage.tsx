// Connectors (/connectors): MCP connectors added in one click (the Google account once for Gmail, Drive, Calendar...),
// Claude Code's plugins and their marketplaces, the skills, and the import of what Claude Code has on a computer.
// Every harness of Work and Agents uses them. Server: api/kokpit_connectors.py.
import * as React from 'react'
import { useSearchParams } from 'react-router'
import { Download, ExternalLink, LogIn, Plug, Plus, Puzzle, Search, Sparkles, Trash2 } from 'lucide-react'
import { useLang, useT } from '@/i18n'
import { errorMessage } from '@/lib/api'
import { useEngines } from '@/lib/queries/engines'
import type { McpServer } from '@/lib/types'
import { Badge, Button, Card, EmptyState, FormField, Input, Skeleton, Switch, Tabs, TabsContent, TabsList, TabsTrigger, Textarea, toast } from '@/components/ui'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui'
import { Page, Section } from '@/components/shell/Page'
import { Callout } from '@/features/common'
import { ConnectDialog } from '@/features/mcp/ConnectDialog'
import { ImportDialog } from './ConnectorsImport'
import {
  googleFinish, googleStart, inApp, signInHere, useConnectors, useGoogleClient, useGoogleForget, useInstallConnector, usePluginAction,
  usePlugins, useRemoveConnector, useRemoveMarketplace, useSkillList, type Connector,
} from './connectorsApi'

const TABS = ['mcp', 'plugins', 'skills'] as const
type Tab = (typeof TABS)[number]
const SHOWN_MAX = 80
const match = (q: string, ...texts: (string | undefined)[]) => !q || texts.some((x) => x?.toLowerCase().includes(q.toLowerCase()))

export default function ConnectorsPage() {
  const t = useT()
  const [params, setParams] = useSearchParams()
  const tab: Tab = TABS.includes(params.get('tab') as Tab) ? (params.get('tab') as Tab) : 'mcp'
  const [importing, setImporting] = React.useState(false)
  return (
    <Page
      title={t('nav.connectors')}
      description={t('kok.conn.desc')}
      width="wide"
      actions={
        <Button size="sm" onClick={() => setImporting(true)} data-testid="conn-import">
          <Download /> {t('kok.conn.import')}
        </Button>
      }
    >
      <Tabs value={tab} onValueChange={(v) => setParams({ tab: v })} className="grid gap-5">
        <TabsList className="w-fit">
          <TabsTrigger value="mcp"><Plug className="size-4" /> {t('kok.conn.tab.mcp')}</TabsTrigger>
          <TabsTrigger value="plugins"><Puzzle className="size-4" /> {t('kok.conn.tab.plugins')}</TabsTrigger>
          <TabsTrigger value="skills"><Sparkles className="size-4" /> {t('kok.conn.tab.skills')}</TabsTrigger>
        </TabsList>
        <TabsContent value="mcp"><McpTab /></TabsContent>
        <TabsContent value="plugins"><PluginsTab on={tab === 'plugins'} /></TabsContent>
        <TabsContent value="skills"><SkillsTab on={tab === 'skills'} /></TabsContent>
      </Tabs>
      <ImportDialog open={importing} onOpenChange={setImporting} />
    </Page>
  )
}

function McpTab() {
  const t = useT()
  const lang = useLang()
  const { data, isLoading } = useConnectors()
  const [q, setQ] = React.useState('')
  const [adding, setAdding] = React.useState<Connector | null>(null)
  const [connecting, setConnecting] = React.useState<McpServer | null>(null)
  if (isLoading || !data) return <Skeleton className="h-64" />
  const list = data.connectors.filter((c) => match(q, c.name, c.en, c.fr, c.cat))
  const google = list.filter((c) => c.kind === 'google')
  const others = list.filter((c) => c.kind !== 'google')
  const cats = [...new Set(others.map((c) => c.cat))]
  const added = data.connectors.filter((c) => c.installed && c.kind !== 'google')
  const onAdded = (c: Connector, r: { id?: string; auth?: string }) => {
    toast.success(t('kok.conn.added', { name: c.name }))
    if (r.auth === 'oauth' && r.id) setConnecting({ id: r.id, name: c.name } as McpServer)
  }
  return (
    <div className="grid gap-8">
      <Reach need="mcp" />
      <div className="relative max-w-md">
        <Search className="absolute top-2.5 left-2.5 size-4 text-muted-foreground" />
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('kok.conn.search')} className="pl-8" aria-label={t('kok.conn.search')} />
      </div>
      {added.length > 0 && !q && (
        <Section title={t('kok.conn.yours', { count: added.length })}>
          <Grid>{added.map((c) => <ConnectorCard key={c.id} c={c} lang={lang} onAdd={setAdding} onAdded={onAdded} onConnect={setConnecting} />)}</Grid>
        </Section>
      )}
      {google.length > 0 && <GoogleCard services={google} lang={lang} google={data.google} />}
      {cats.map((cat) => (
        <Section key={cat} title={t(`kok.conn.cat.${cat}` as 'kok.conn.cat.dev')}>
          <Grid>{others.filter((c) => c.cat === cat).map((c) => <ConnectorCard key={c.id} c={c} lang={lang} onAdd={setAdding} onAdded={onAdded} onConnect={setConnecting} />)}</Grid>
        </Section>
      ))}
      <AddDialog c={adding} lang={lang} onClose={() => setAdding(null)} onAdded={onAdded} />
      <ConnectDialog server={connecting} onClose={() => setConnecting(null)} />
    </div>
  )
}

/** Which harnesses of this server receive what is installed here, and which cannot. */
function Reach({ need }: { need: 'skills' | 'mcp' }) {
  const t = useT()
  const { data } = useEngines()
  const here = (data?.engines || []).filter((e) => e.installed)
  const names = (ok: boolean) => here.filter((e) => !!e[need] === ok).map((e) => e.label).join(', ')
  if (!here.length) return null
  return (
    <div className="grid gap-2" data-testid={`conn-reach-${need}`}>
      {names(true) && <p className="text-xs text-muted-foreground">{t('kok.conn.reach', { list: names(true) })}</p>}
      {names(false) && <Callout tone="error">{t(need === 'skills' ? 'kok.conn.noSkill' : 'kok.conn.noMcp', { list: names(false) })}</Callout>}
    </div>
  )
}

const Grid = ({ children }: { children: React.ReactNode }) => <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{children}</div>

function ConnectorCard({ c, lang, onAdd, onAdded, onConnect }: { c: Connector; lang: string; onAdd: (c: Connector) => void; onAdded: (c: Connector, r: { id?: string; auth?: string }) => void; onConnect: (s: McpServer) => void }) {
  const t = useT()
  const install = useInstallConnector()
  const remove = useRemoveConnector()
  const needsInput = !!c.fields?.length || !!c.token
  const add = () => (needsInput ? onAdd(c) : install.mutate({ id: c.id, values: {} }, { onSuccess: (r) => onAdded(c, r) }))
  return (
    <Card className="grid content-between gap-3 p-4" data-testid={`conn-${c.id}`}>
      <div className="grid gap-1">
        <div className="flex items-center gap-2">
          <span className="flex-1 text-[15px] font-semibold">{c.name}</span>
          {c.installed && <Badge variant={c.state === 'needs_auth' ? 'warning' : c.state === 'failed' ? 'destructive' : 'success'}>{t(c.state === 'needs_auth' ? 'kok.conn.toConnect' : c.state === 'failed' ? 'kok.conn.failed' : 'kok.conn.on')}</Badge>}
          {!c.installed && c.kind === 'local' && <Badge variant="muted">{t('kok.conn.local')}</Badge>}
        </div>
        <p className="text-[13px] text-muted-foreground">{lang === 'fr' ? c.fr : c.en}</p>
      </div>
      <div className="flex flex-wrap gap-2">
        {!c.installed ? (
          <Button size="sm" onClick={add} loading={install.isPending}><Plus /> {t('kok.conn.add')}</Button>
        ) : (
          <>
            {c.auth === 'oauth' && c.server_id && (
              <Button size="sm" variant={c.state === 'needs_auth' ? 'default' : 'outline'} onClick={() => onConnect({ id: c.server_id!, name: c.name } as McpServer)}>
                <LogIn /> {t(c.state === 'needs_auth' ? 'kok.conn.connect' : 'kok.conn.reconnect')}
              </Button>
            )}
            <Button size="sm" variant="ghost" onClick={() => remove.mutate(c.id)} loading={remove.isPending} aria-label={t('kok.conn.remove')}><Trash2 /> {t('kok.conn.remove')}</Button>
          </>
        )}
        {c.help && (
          <Button size="sm" variant="ghost" asChild>
            <a href={c.help} target="_blank" rel="noreferrer"><ExternalLink /> {t('kok.conn.help')}</a>
          </Button>
        )}
      </div>
    </Card>
  )
}

function AddDialog({ c, lang, onClose, onAdded }: { c: Connector | null; lang: string; onClose: () => void; onAdded: (c: Connector, r: { id?: string; auth?: string }) => void }) {
  const t = useT()
  const install = useInstallConnector()
  const [values, setValues] = React.useState<Record<string, string>>({})
  React.useEffect(() => setValues({}), [c])
  if (!c) return null
  const fields = [...(c.fields || []), ...(c.token ? [{ name: c.token, en: 'Access token', fr: 'Jeton d’accès', secret: true }] : [])]
  const go = (e: React.FormEvent) => {
    e.preventDefault()
    install.mutate({ id: c.id, values }, { onSuccess: (r) => { onAdded(c, r); onClose() } })
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t('kok.conn.addTitle', { name: c.name })}</DialogTitle>
          <DialogDescription>{lang === 'fr' ? c.fr : c.en}</DialogDescription>
        </DialogHeader>
        <form onSubmit={go} className="grid gap-4">
          {fields.map((f) => (
            <FormField key={f.name} label={lang === 'fr' ? f.fr : f.en} hint={f.secret ? t('kok.conn.secretHint') : undefined}>
              <Input type={f.secret ? 'password' : 'text'} value={values[f.name] || ''} autoComplete="off" spellCheck={false}
                onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))} />
            </FormField>
          ))}
          <DialogFooter>
            <Button variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
            <Button type="submit" loading={install.isPending}>{t('kok.conn.add')}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** The Google account: its OAuth client once, one sign-in, then each Google service is a switch. */
function GoogleCard({ services, lang, google }: { services: Connector[]; lang: string; google: { client: boolean; account: string | null } }) {
  const t = useT()
  const saveClient = useGoogleClient()
  const forget = useGoogleForget()
  const install = useInstallConnector()
  const remove = useRemoveConnector()
  const [client, setClient] = React.useState('')
  const [login, setLogin] = React.useState<{ key: string; url: string } | null>(null)
  const [back, setBack] = React.useState('')
  const [busy, setBusy] = React.useState(false)
  const done = () => {
    setLogin(null)
    setBack('')
    toast.success(t('kok.conn.google.done'))
  }
  const signIn = async () => {
    setBusy(true)
    try {
      const s = await googleStart()
      if (inApp()) {
        await googleFinish(s.key, await signInHere(s.url, s.redirect))
        done()
      } else {
        setLogin({ key: s.key, url: s.url })
        window.open(s.url, '_blank', 'noopener')
      }
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const finish = async () => {
    setBusy(true)
    try {
      await googleFinish(login!.key, back.trim())
      done()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Section title="Google" description={t('kok.conn.google.desc')}>
      <Card className="grid gap-4 p-4" data-testid="conn-google">
        {!google.client ? (
          <div className="grid gap-3">
            <p className="text-[13px] text-muted-foreground">{t('kok.conn.google.client')}</p>
            <ol className="ml-4 grid list-decimal gap-1 text-[13px] text-muted-foreground">
              <li>{t('kok.conn.google.step1')} <a className="text-primary underline" href="https://console.cloud.google.com/apis/credentials" target="_blank" rel="noreferrer">console.cloud.google.com</a></li>
              <li>{t('kok.conn.google.step2')}</li>
              <li>{t('kok.conn.google.step3')}</li>
            </ol>
            <Textarea value={client} onChange={(e) => setClient(e.target.value)} placeholder='{"installed": {"client_id": "…", "client_secret": "…"}}' rows={3} className="font-mono text-xs" />
            <Button className="w-fit" size="sm" disabled={!client.trim()} loading={saveClient.isPending} onClick={() => saveClient.mutate(client, { onSuccess: () => setClient('') })}>
              {t('kok.conn.google.save')}
            </Button>
          </div>
        ) : !google.account ? (
          <div className="grid gap-3">
            <Button className="w-fit" onClick={signIn} loading={busy && !login} data-testid="conn-google-signin"><LogIn /> {t('kok.conn.google.signin')}</Button>
            {login && (
              <div className="grid gap-2 text-[13px] text-muted-foreground">
                <span>{t('kok.conn.google.paste')}</span>
                <div className="flex gap-1.5">
                  <Input value={back} onChange={(e) => setBack(e.target.value)} placeholder="http://127.0.0.1:47219/google?state=…&code=…" className="font-mono text-xs" />
                  <Button onClick={finish} loading={busy} disabled={!/[?&]code=/.test(back)}>{t('kok.conn.google.finish')}</Button>
                </div>
              </div>
            )}
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <Badge variant="success">{t('kok.conn.on')}</Badge>
            <span className="flex-1 font-medium">{google.account}</span>
            <Button size="sm" variant="ghost" onClick={() => forget.mutate()} loading={forget.isPending}>{t('kok.conn.google.forget')}</Button>
          </div>
        )}
        <div className="grid gap-x-6 sm:grid-cols-2">
          {services.map((c) => (
            <label key={c.id} className="flex items-center gap-3 py-2" data-testid={`conn-${c.id}`}>
              <span className="grid flex-1">
                <span className="text-sm font-medium">{c.name}</span>
                <span className="text-xs text-muted-foreground">{lang === 'fr' ? c.fr : c.en}</span>
              </span>
              <Switch checked={c.installed} disabled={!google.account || install.isPending || remove.isPending}
                onCheckedChange={(on) => (on ? install.mutate({ id: c.id, values: {} }) : remove.mutate(c.id))} />
            </label>
          ))}
        </div>
      </Card>
    </Section>
  )
}

function PluginsTab({ on }: { on: boolean }) {
  const t = useT()
  const { data, isLoading, error } = usePlugins(on)
  const act = usePluginAction()
  const dropMarket = useRemoveMarketplace()
  const [q, setQ] = React.useState('')
  const [source, setSource] = React.useState('')
  if (error) return <Callout tone="error">{errorMessage(error)}</Callout>
  if (isLoading || !data) return <Skeleton className="h-64" />
  const available = data.available.filter((p) => !p.installed && match(q, p.name, p.description, p.marketplaceName))
  return (
    <div className="grid gap-8">
      <Section title={t('kok.conn.plugins.installed', { count: data.installed.length })} description={t('kok.conn.plugins.desc')}>
        {data.installed.length ? (
          <div className="divide-y rounded-xl border">
            {data.installed.map((p) => (
              <div key={p.id} className="flex flex-wrap items-center gap-3 px-4 py-2.5">
                <span className="grid min-w-0 flex-1">
                  <span className="font-mono text-[13px]">{p.id}</span>
                  {p.summary && <span className="truncate text-xs text-muted-foreground">{p.summary}</span>}
                </span>
                <Switch checked={p.enabled} onCheckedChange={(v) => act.mutate({ path: 'enable', id: p.id, on: v })} aria-label={t('kok.conn.plugins.enabled')} />
                <Button size="sm" variant="ghost" onClick={() => act.mutate({ path: 'uninstall', id: p.id })}><Trash2 /> {t('kok.conn.remove')}</Button>
              </div>
            ))}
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
        </div>
        <form className="flex max-w-lg gap-2" onSubmit={(e) => { e.preventDefault(); act.mutate({ path: 'marketplaces', source }, { onSuccess: () => setSource('') }) }}>
          <Input value={source} onChange={(e) => setSource(e.target.value)} placeholder="owner/repo · https://github.com/…" aria-label={t('kok.conn.plugins.addMarket')} />
          <Button type="submit" variant="outline" disabled={!source.trim()} loading={act.isPending}><Plus /> {t('kok.conn.plugins.addMarket')}</Button>
        </form>
      </Section>
      <Section title={t('kok.conn.plugins.catalog', { count: data.available.length })}>
        <div className="relative max-w-md">
          <Search className="absolute top-2.5 left-2.5 size-4 text-muted-foreground" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('kok.conn.plugins.search')} className="pl-8" />
        </div>
        <Grid>
          {available.slice(0, SHOWN_MAX).map((p) => (
            <Card key={p.pluginId} className="grid content-between gap-2 p-4">
              <div className="grid gap-1">
                <span className="flex items-center gap-2 text-sm font-semibold">{p.name} <Badge variant="muted">{p.marketplaceName}</Badge></span>
                <p className="line-clamp-3 text-xs text-muted-foreground">{p.description}</p>
              </div>
              <Button size="sm" className="w-fit" onClick={() => act.mutate({ path: 'install', id: p.pluginId }, { onSuccess: () => toast.success(t('kok.conn.added', { name: p.name })) })}>
                <Plus /> {t('kok.conn.plugins.install')}
              </Button>
            </Card>
          ))}
        </Grid>
        {available.length > SHOWN_MAX && <p className="text-xs text-muted-foreground">{t('kok.conn.plugins.more', { count: available.length - SHOWN_MAX })}</p>}
      </Section>
    </div>
  )
}

function SkillsTab({ on }: { on: boolean }) {
  const t = useT()
  const { data, isLoading } = useSkillList(on)
  const [q, setQ] = React.useState('')
  if (isLoading || !data) return <Skeleton className="h-64" />
  const list = data.skills.filter((s) => match(q, s.name, s.description))
  return (
    <Section title={t('kok.conn.skills.title', { count: data.skills.length })} description={t('kok.conn.skills.desc')}>
      <Reach need="skills" />
      <div className="relative max-w-md">
        <Search className="absolute top-2.5 left-2.5 size-4 text-muted-foreground" />
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('kok.conn.skills.search')} className="pl-8" />
      </div>
      <div className="divide-y rounded-xl border">
        {list.map((s) => (
          <div key={s.path} className="grid gap-0.5 px-4 py-2.5">
            <span className="flex items-center gap-2 font-mono text-[13px]">{s.name} <Badge variant="muted">{s.origin}</Badge></span>
            {s.description && <span className="line-clamp-2 text-xs text-muted-foreground">{s.description}</span>}
            {s.hidden && <span className="text-xs text-destructive">{t('kok.conn.skills.claudeOnly')}</span>}
          </div>
        ))}
      </div>
    </Section>
  )
}

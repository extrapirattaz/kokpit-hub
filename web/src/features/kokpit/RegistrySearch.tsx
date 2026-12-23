// Connectors > MCP: the servers of the official MCP registry, beside the catalogue. The window that adds one shows the
// command or the address it really uses; an adviser opens it too (`?tab=mcp&server=<registry name>`). Keys go to the vault.
import * as React from 'react'
import { ExternalLink, Plus } from 'lucide-react'
import { useT } from '@/i18n'
import { errorMessage } from '@/lib/api'
import type { McpServer } from '@/lib/types'
import { Badge, Button, Card, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, FormField, Input, SecretInput, Skeleton, toast } from '@/components/ui'
import { Section } from '@/components/shell/Page'
import { Callout } from '@/features/common'
import { useRegistry, useRegistryInstall, useRegistryServer, type RegistryServer } from './connectorsApi'

export function RegistrySearch({ q, asked, onAsked, onAdded }: { q: string; /** the server an adviser asked to show */ asked: string; onAsked: (id: string) => void; onAdded: (s: McpServer) => void }) {
  const t = useT()
  const [words, setWords] = React.useState(asked.split('/')[1] || '')
  React.useEffect(() => {
    if (asked) return setWords(asked.split('/')[1] || '')
    const id = window.setTimeout(() => setWords(q.trim()), 400)
    return () => window.clearTimeout(id)
  }, [q, asked])
  const { data, error, isFetching } = useRegistry(words)
  const { data: one, error: unknown } = useRegistryServer(asked)
  if (words.length < 2) return null
  const shown = asked ? one?.servers[0] : undefined
  return (
    <Section title={t('kok.reg.title')} description={t('kok.reg.desc')}>
      {asked && unknown && <Callout tone="error">{errorMessage(unknown)}</Callout>}
      {error ? <Callout tone="error">{errorMessage(error)}</Callout> : !data ? <Skeleton className="h-24" /> : (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" aria-busy={isFetching} data-testid="registry">
          {data.servers.map((s) => (
            <Card key={s.id} className="grid content-between gap-3 p-4">
              <div className="grid min-w-0 gap-1">
                <span className="flex min-w-0 items-center gap-2 text-sm font-semibold"><span className="truncate">{s.name}</span>{s.installed ? <Badge variant="success">{t('kok.conn.on')}</Badge> : s.local && <Badge variant="muted">{t('kok.conn.local')}</Badge>}</span>
                <code className="truncate font-mono text-[11px] text-muted-foreground">{s.id}</code>
                <p className="line-clamp-3 text-xs text-muted-foreground">{s.description}</p>
              </div>
              {!s.installed && <Button size="sm" className="w-fit" onClick={() => onAsked(s.id)}><Plus /> {t('kok.conn.add')}</Button>}
            </Card>
          ))}
          {!data.servers.length && <p className="text-sm text-muted-foreground">{t('kok.reg.none')}</p>}
        </div>
      )}
      {shown && !shown.installed && <AddServer key={shown.id} s={shown} onClose={() => onAsked('')} onAdded={onAdded} />}
    </Section>
  )
}

function AddServer({ s, onClose, onAdded }: { s: RegistryServer; onClose: () => void; onAdded: (s: McpServer) => void }) {
  const t = useT()
  const install = useRegistryInstall()
  const [values, setValues] = React.useState<Record<string, string>>(() => Object.fromEntries(s.fields.map((f) => [f.name, f.secret ? '' : f.default])))
  const missing = s.fields.some((f) => f.required && !values[f.name]?.trim())
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[85dvh] overflow-y-auto" data-testid="registry-dialog">
        <DialogHeader>
          <DialogTitle>{s.name}</DialogTitle>
          <DialogDescription>{s.description}</DialogDescription>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            install.mutate({ id: s.id, values, runs: s.runs }, {
              onSuccess: (r) => {
                toast.success(t('kok.conn.added', { name: s.name }))
                onClose()
                if (!s.local && !s.fields.length && r.id) onAdded({ id: r.id, name: s.name } as McpServer)
              },
            })
          }}
        >
          <div className="grid gap-1 text-sm">
            <span className="text-muted-foreground">{t(s.local ? 'kok.reg.runs' : 'kok.reg.calls')}</span>
            <code className="rounded bg-muted px-2 py-1.5 font-mono text-xs break-all whitespace-pre-wrap" data-testid="registry-runs">{s.runs}</code>
          </div>
          {s.fields.map((f) => {
            const Field = f.secret ? SecretInput : Input
            return (
              <FormField key={f.name} label={f.required ? f.name : `${f.name} ${t('sessions.new.optional')}`} hint={f.about || undefined}>
                <Field value={values[f.name] || ''} onChange={(e: React.ChangeEvent<HTMLInputElement>) => setValues({ ...values, [f.name]: e.target.value })} autoComplete="off" />
              </FormField>
            )
          })}
          <Callout tone="warning">{t(s.local ? 'kok.reg.trustLocal' : 'kok.reg.trustRemote')}</Callout>
          <DialogFooter>
            {s.home && <Button type="button" variant="ghost" asChild><a href={s.home} target="_blank" rel="noreferrer"><ExternalLink /> {t('kok.plug.page')}</a></Button>}
            <Button type="button" variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
            <Button type="submit" disabled={missing} loading={install.isPending} data-testid="registry-add"><Plus /> {t('kok.conn.add')}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

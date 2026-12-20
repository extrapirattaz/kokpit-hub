// "Import from Claude Code" (Connectors page): what Claude Code (CLI or desktop) has on this server (Ubuntu) or, in the
// Windows app, on this PC - its MCP servers, skills, plugin marketplaces and plugins - and the person ticks what comes.
import * as React from 'react'
import { Laptop, Server } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'
import { useT, type TKey } from '@/i18n'
import { errorMessage } from '@/lib/api'
import { Badge, Button, Checkbox, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, Spinner } from '@/components/ui'
import { Callout } from '@/features/common'
import { importApply, importPreview, inApp, readPcClaude, type Bundle, type ImportItem, type ImportPreview } from './connectorsApi'

const GROUPS = ['mcp', 'skills', 'marketplaces', 'plugins'] as const
type Group = (typeof GROUPS)[number]
const keyOf = (g: Group, i: ImportItem) => (g === 'plugins' ? i.id : i.name) || ''
/** Ticked at first: what is not here yet and can work here. */
const fresh = (i: ImportItem) => !i.exists && i.works_here !== false

export function ImportDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const t = useT()
  const qc = useQueryClient()
  const [bundle, setBundle] = React.useState<Bundle | null>(null)
  const [preview, setPreview] = React.useState<ImportPreview | null>(null)
  const [pick, setPick] = React.useState<Record<Group, string[]>>({ mcp: [], skills: [], marketplaces: [], plugins: [] })
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState('')
  const [result, setResult] = React.useState<Record<string, string[]> | null>(null)
  React.useEffect(() => {
    if (!open) return
    setBundle(null)
    setPreview(null)
    setResult(null)
    setError('')
  }, [open])

  const load = async (fromPc: boolean) => {
    setBusy(true)
    setError('')
    try {
      const b = fromPc ? await readPcClaude() : null
      const p = await importPreview(b)
      setBundle(b)
      setPreview(p)
      setPick(Object.fromEntries(GROUPS.map((g) => [g, p[g].filter(fresh).map((i) => keyOf(g, i))])) as Record<Group, string[]>)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const apply = async () => {
    setBusy(true)
    setError('')
    try {
      setResult(await importApply(bundle, pick))
      void qc.invalidateQueries({ queryKey: ['kokpit'] })
      void qc.invalidateQueries({ queryKey: ['mcp'] })
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const toggle = (g: Group, k: string, on: boolean) => setPick((p) => ({ ...p, [g]: on ? [...p[g], k] : p[g].filter((x) => x !== k) }))
  const count = GROUPS.reduce((n, g) => n + pick[g].length, 0)

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{t('kok.conn.import')}</DialogTitle>
          <DialogDescription>{t('kok.conn.imp.desc')}</DialogDescription>
        </DialogHeader>
        {!preview && !result && (
          <div className="grid gap-3 sm:grid-cols-2">
            <SourceButton icon={Server} title={t('kok.conn.imp.server')} desc={t('kok.conn.imp.serverDesc')} onClick={() => load(false)} disabled={busy} />
            <SourceButton icon={Laptop} title={t('kok.conn.imp.pc')} desc={t(inApp() ? 'kok.conn.imp.pcDesc' : 'kok.conn.imp.pcOnlyApp')} onClick={() => load(true)} disabled={busy || !inApp()} />
          </div>
        )}
        {busy && !preview && <span className="flex items-center gap-2 text-sm text-muted-foreground"><Spinner /> {t('kok.conn.imp.reading')}</span>}
        {preview && !result && (
          <div className="grid gap-5">
            {GROUPS.map((g) => (
              <section key={g} className="grid gap-2">
                <div className="flex items-center gap-2">
                  <h3 className="flex-1 text-sm font-semibold">{t(`kok.conn.imp.${g}` as TKey)} · {preview[g].length}</h3>
                  {preview[g].length > 0 && (
                    <Button size="sm" variant="ghost" onClick={() => setPick((p) => ({ ...p, [g]: p[g].length ? [] : preview[g].filter((i) => i.works_here !== false).map((i) => keyOf(g, i)) }))}>
                      {t(pick[g].length ? 'kok.conn.imp.none' : 'kok.conn.imp.all')}
                    </Button>
                  )}
                </div>
                {preview[g].length === 0 && <p className="text-xs text-muted-foreground">{t('kok.conn.imp.empty')}</p>}
                <div className="grid gap-1">
                  {preview[g].map((i) => {
                    const k = keyOf(g, i)
                    return (
                      <label key={k} className="flex items-start gap-2.5 rounded-md px-1 py-1 hover:bg-accent">
                        <Checkbox checked={pick[g].includes(k)} onCheckedChange={(v) => toggle(g, k, !!v)} className="mt-0.5" />
                        <span className="grid min-w-0 flex-1">
                          <span className="flex flex-wrap items-center gap-1.5 font-mono text-[13px]">
                            {k}
                            {i.exists && <Badge variant="muted">{t('kok.conn.imp.exists')}</Badge>}
                            {i.works_here === false && <Badge variant="warning">{t('kok.conn.imp.notHere')}</Badge>}
                          </span>
                          {(i.description || i.target || i.source) && <span className="truncate text-xs text-muted-foreground">{i.description || i.target || i.source}</span>}
                        </span>
                      </label>
                    )
                  })}
                </div>
              </section>
            ))}
          </div>
        )}
        {result && (
          <div className="grid gap-2 text-sm">
            {GROUPS.map((g) => (result[g] || []).length > 0 && <p key={g}><b>{t(`kok.conn.imp.${g}` as TKey)}</b> : {result[g].join(', ')}</p>)}
            {(result.errors || []).length > 0 && <Callout tone="warning">{result.errors.join(' · ')}</Callout>}
          </div>
        )}
        {error && <Callout tone="error">{error}</Callout>}
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>{t(result ? 'common.close' : 'common.cancel')}</Button>
          {preview && !result && <Button onClick={apply} loading={busy} disabled={!count}>{t('kok.conn.imp.go', { count })}</Button>}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function SourceButton({ icon: Icon, title, desc, onClick, disabled }: { icon: typeof Server; title: string; desc: string; onClick: () => void; disabled?: boolean }) {
  return (
    <button type="button" onClick={onClick} disabled={disabled} className="grid gap-1.5 rounded-xl border p-4 text-left transition-colors hover:bg-accent disabled:opacity-50">
      <span className="flex items-center gap-2 text-sm font-semibold"><Icon className="size-4 text-primary" /> {title}</span>
      <span className="text-xs text-muted-foreground">{desc}</span>
    </button>
  )
}

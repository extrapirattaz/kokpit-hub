// Settings -> Import, "Claude Code and Codex": one button brings the skills, MCP servers, marketplaces and plugins both
// keep, terminal and desktop, on this PC (in the Windows app) and on the server. The Claude desktop app's own plugins come
// with their files, like the skills. One thing at a time, so that a large
// skill passes and a failure stops nothing; pressed again, it changes nothing (server: kokpit_plugins.add_one).
import * as React from 'react'
import { Download } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'
import { useT, type TKey } from '@/i18n'
import { errorMessage } from '@/lib/api'
import { useEngines } from '@/lib/queries/engines'
import { Button, ProgressBar } from '@/components/ui'
import { Callout } from '@/features/common'
import { importOne, importPreview, inApp, readPc, readPcOne, type ImportKind } from './connectorsApi'

/** What became of a thing; `pc`: it only works on the computer it was read from. */
const STATES = ['added', 'updated', 'same', 'kept', 'pc', 'reserved', 'failed'] as const
type State = (typeof STATES)[number]
type Thing = { kind: ImportKind; name: string; error?: string }
type Result = Partial<Record<State, Thing[]>>
const LABEL: Record<ImportKind, TKey> = { mcp: 'kok.imp.mcp', skills: 'kok.conn.tab.skills', marketplaces: 'kok.imp.marketplaces', plugins: 'kok.conn.tab.plugins', desktop: 'kok.imp.desktop' }

/** Reads one side (`pc`, or the server) and brings everything it has. */
async function bring(pc: boolean, only: ImportKind[], given: Set<string>, oldApp: string, put: (s: State, x: Thing) => void, step: (done: number, total: number, name: string) => void) {
  const here = pc ? await readPc() : null
  if (here && !here.skills) throw new Error(oldApp)
  const found = await importPreview(here && { files: here.files })
  const todo: Thing[] = []
  for (const kind of (['mcp', 'marketplaces', 'plugins'] as const).filter((k) => only.includes(k)))
    for (const i of found[kind]) {
      const x = { kind, name: i.id || i.name || '' }
      if (i.exists) put('same', x)
      else if (i.works_here === false) put('pc', x)
      else if (kind !== 'mcp' && found.no_plugins) put('failed', { ...x, error: found.no_plugins })
      else todo.push(x)
    }
  for (const kind of (['desktop', 'skills'] as const).filter((k) => only.includes(k))) {
    const names = here ? here[kind] : (found[kind] || []).map((x) => x.name || '')
    if (!names) put('failed', { kind, name: '', error: oldApp })
    else if (kind === 'desktop' && found.no_plugins) names.forEach((name) => put('failed', { kind, name, error: found.no_plugins }))
    // what this computer already gave is not replaced by the server's own of the same name
    else todo.push(...names.filter((name) => here || !given.has(`${kind} ${name}`)).map((name) => ({ kind, name })))
    if (here) names?.forEach((name) => given.add(`${kind} ${name}`))
  }
  for (const [n, x] of todo.entries()) {
    step(n, todo.length, x.name)
    try {
      const bundle = here && (x.kind === 'skills' ? await readPcOne({ skill: x.name }) : x.kind === 'desktop' ? await readPcOne({ plugin: x.name }) : { files: here.files })
      put((await importOne(bundle, x.kind, x.name)).state, x)
    } catch (e) {
      put('failed', { ...x, error: errorMessage(e) })
    }
  }
}

const ALL = ['mcp', 'marketplaces', 'plugins', 'desktop', 'skills'] as ImportKind[]

/** `plugins`: only them and their marketplaces (Connectors -> Plugins). */
export function ImportEverything({ plugins = false }: { plugins?: boolean }) {
  const t = useT()
  const qc = useQueryClient()
  const { data } = useEngines()
  const [busy, setBusy] = React.useState<{ done: number; total: number; name: string } | null>(null)
  const [result, setResult] = React.useState<Result | null>(null)
  const [error, setError] = React.useState('')

  const run = async () => {
    const got: Result = {}
    setResult(null)
    setError('')
    setBusy({ done: 0, total: 0, name: '' })
    try {
      const given = new Set<string>()
      for (const pc of inApp() ? [true, false] : [false])
        await bring(pc, plugins ? ['marketplaces', 'plugins', 'desktop'] : ALL, given, t('kok.imp.oldApp'), (s, x) => (got[s] ||= []).push(x), (done, total, name) => setBusy({ done, total, name }))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setResult(got)
      setBusy(null)
      for (const queryKey of [['kokpit'], ['mcp'], ['skills']]) void qc.invalidateQueries({ queryKey })
    }
  }
  const usable = (data?.engines || []).filter((e) => e.status !== 'planned')
  const names = (mcp: boolean) => usable.filter((e) => !!e.mcp === mcp).map((e) => e.label).join(', ')

  return (
    <div className="grid gap-4" data-testid="import-everything">
      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={run} loading={!!busy}><Download /> {t(result ? 'kok.imp.again' : plugins ? 'kok.imp.goPlugins' : 'kok.imp.go')}</Button>
        <p className="min-w-0 flex-1 text-[13px] text-muted-foreground">{t(inApp() ? 'kok.imp.fromPc' : 'kok.imp.fromServer')}</p>
      </div>
      {busy && (
        <div className="grid gap-1.5 text-xs text-muted-foreground" aria-live="polite">
          <span className="truncate">{busy.total ? t('kok.imp.step', { done: busy.done + 1, total: busy.total, name: busy.name }) : t('kok.imp.reading')}</span>
          <ProgressBar value={busy.done} max={busy.total || 1} grow />
        </div>
      )}
      {error && <Callout tone="error">{error}</Callout>}
      {result && !error && !STATES.some((s) => result[s]) && <p className="text-sm text-muted-foreground">{t('kok.imp.nothing')}</p>}
      {result && (
        <div className="divide-y rounded-xl border empty:hidden">
          {STATES.map((s) => result[s] && (
            <details key={s} className="px-3.5 py-2.5 text-sm" open={s === 'failed'}>
              <summary className="cursor-pointer font-medium">{t(`kok.imp.${s}` as TKey)} · {result[s].length}</summary>
              <div className="grid gap-1 pt-2 text-[13px] text-muted-foreground">
                {(Object.keys(LABEL) as ImportKind[]).map((k) => {
                  const list = result[s]!.filter((x) => x.kind === k)
                  return list.length > 0 && (
                    <p key={k} className="[overflow-wrap:anywhere]"><b className="font-medium text-foreground">{t(LABEL[k])}</b> : {list.map((x) => (x.error ? `${x.name} (${x.error})`.trim() : x.name)).join(', ')}</p>
                  )
                })}
              </div>
            </details>
          ))}
        </div>
      )}
      {!plugins && <p className="text-xs text-muted-foreground">
        {t('kok.imp.harnesses', { yes: names(true) })} {names(false) && t('kok.imp.noMcp', { no: names(false) })} {t('kok.imp.account')}
      </p>}
    </div>
  )
}

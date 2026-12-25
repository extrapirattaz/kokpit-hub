// Under the chat, beside the harness's own interface: a plain terminal, on the server or on a Windows computer, whichever
// the harness runs on. It opens as a tab of the terminal drawer.
import * as React from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Monitor, Server, Terminal } from 'lucide-react'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Sensitive, Tooltip, toast } from '@/components/ui'
import { errorMessage, isApiError } from '@/lib/api'
import { useSettings } from '@/lib/queries'
import { useT } from '@/i18n'
import { inApp, useLinkHere } from '@/features/kokpit/pc'
import { termApi, termKey } from './api'
import { useTermUI } from './store'
import { EnableTerminal } from './TerminalSetting'

/** `label` '' = the session's topic folder. `pc`: the computer it is on (none: this server), `path` '' = its person's folder. */
export type TermPlace = { path: string; label: string; pc?: string }
type Pc = { id: string; name: string; online: boolean; dir: string }

/** `there`: the harness of the conversation runs on the computer, offered first. */
export function TerminalButton({ sid, cwd, os, pcs, there, on }: { sid: string; cwd: string; os: string; pcs: Pc[]; there: boolean; on: boolean }) {
  const t = useT()
  const qc = useQueryClient()
  const linkHere = useLinkHere()
  const [asking, setAsking] = React.useState<(() => void) | null>(null)
  const [busy, setBusy] = React.useState(false)
  const { data: s } = useSettings()
  if ((!on && !!s?.managed && 'code_mode' in s.managed.locked) || !cwd) return null   // its organization keeps the terminal off
  const open = async (path: string, pc?: () => Promise<string>) => {
    setBusy(true)
    try {
      const r = await termApi.open(path, 100, 24, undefined, pc && (await pc()))
      // the drawer keeps only the terminals of the list: the new one is in it before the drawer shows
      await qc.fetchQuery({ queryKey: termKey, queryFn: termApi.state, staleTime: 0 })
      useTermUI.getState().add(sid, r.id)
    } catch (e) {
      toast.error(t('term.openFailed'), isApiError(e, 'too_many') ? t('term.tooMany') : errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const start = (go: () => void) => (on ? go() : setAsking(() => go))
  const windows = pcs.map((p) => (
    <Row key={p.id} icon={<Monitor />} title="Windows" hint={p.online ? `${p.name} · ${p.dir || t('term.home')}` : t('kok.pc.offline', { name: p.name })} off={!p.online} id={p.id}
      onSelect={() => start(() => void open(p.dir, async () => p.id))} />
  ))
  // the app on a computer the Hub does not know yet: its person allows it in the app's own window
  if (!pcs.length && inApp()) windows.push(<Row key="here" icon={<Monitor />} title="Windows" hint={t('term.thisPc')} id="here" onSelect={() => start(() => void open('', () => linkHere.mutateAsync()))} />)
  const server = <Row key="server" icon={<Server />} title={os} hint={cwd} id="server" onSelect={() => start(() => void open(cwd))} />
  return (
    <>
      <DropdownMenu>
        <Tooltip content={t('term.shellTip')}>
          <DropdownMenuTrigger
            disabled={busy}
            data-testid="open-terminal"
            aria-label={t('term.shellTip')}
            className="inline-flex h-7 shrink-0 items-center gap-1.5 rounded-md px-1.5 text-xs font-medium whitespace-nowrap text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60 pointer-coarse:h-10"
          >
            <Terminal className="size-3.5" />
            <span className="max-md:sr-only">{t('term.shell')}</span>
          </DropdownMenuTrigger>
        </Tooltip>
        <DropdownMenuContent align="start" className="w-72 max-w-[calc(100vw-1rem)]">
          <DropdownMenuLabel>{t('term.where')}</DropdownMenuLabel>
          {there ? [...windows, server] : [server, ...windows]}
        </DropdownMenuContent>
      </DropdownMenu>
      {asking && <EnableTerminal onClose={() => setAsking(null)} onDone={asking} />}
    </>
  )
}

function Row({ icon, title, hint, off, id, onSelect }: { icon: React.ReactNode; title: string; hint: string; off?: boolean; id: string; onSelect: () => void }) {
  return (
    <DropdownMenuItem disabled={off} onSelect={onSelect} data-testid={`terminal-${id}`}>
      {icon}
      <span className="min-w-0">
        <span className="block">{title}</span>
        <span className="block truncate text-xs text-muted-foreground"><Sensitive>{hint}</Sensitive></span>
      </span>
    </DropdownMenuItem>
  )
}

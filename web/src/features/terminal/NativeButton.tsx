// Under the chat: opens the tool's own interface (Claude Code, Codex…) in the terminal drawer, on the conversation's
// model and context, in its folder, on the computer its harness runs on. The conversation here goes on as before.
import * as React from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { SquareTerminal } from 'lucide-react'
import { Tooltip, toast } from '@/components/ui'
import { errorMessage, isApiError } from '@/lib/api'
import { useSettings } from '@/lib/queries'
import { useT } from '@/i18n'
import { NATIVE, termApi, termKey } from './api'
import { useTermUI } from './store'
import { EnableTerminal } from './TerminalSetting'

export function NativeButton({ sid, tool, model, cwd, on }: { sid: string; tool: string; model: string; cwd: string; on: boolean }) {
  const t = useT()
  const qc = useQueryClient()
  const [asking, setAsking] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const { data: s } = useSettings()
  const locked = !on && !!s?.managed && 'code_mode' in s.managed.locked   // its organization keeps the terminal off
  const name = NATIVE[tool]
  if (locked || !name || !cwd || !/^(ollama|delta)\//.test(model)) return null
  const open = async () => {
    setBusy(true)
    try {
      const r = await termApi.open(cwd, 100, 24, { harness: tool, model, session: sid })
      // the drawer keeps only the terminals of the list: the new one is in it before the drawer shows
      await qc.fetchQuery({ queryKey: termKey, queryFn: termApi.state, staleTime: 0 })
      useTermUI.getState().add(sid, r.id)
      toast.info(t('term.apart'))
    } catch (e) {
      toast.error(t('term.openFailed'), isApiError(e, 'too_many') ? t('term.tooMany') : errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <Tooltip content={t('term.nativeTip', { tool: name })}>
        <button
          type="button"
          disabled={busy}
          onClick={() => (on ? void open() : setAsking(true))}
          data-testid="open-native"
          aria-label={t('term.nativeTip', { tool: name })}
          className="inline-flex h-7 shrink-0 items-center gap-1.5 rounded-md px-1.5 text-xs font-medium whitespace-nowrap text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60 pointer-coarse:h-10"
        >
          <SquareTerminal className="size-3.5" />
          <span className="max-md:sr-only">{name}</span>
        </button>
      </Tooltip>
      {asking && <EnableTerminal onClose={() => setAsking(false)} onDone={() => void open()} />}
    </>
  )
}

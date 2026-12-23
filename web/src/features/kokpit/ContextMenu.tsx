// How far a conversation goes with this model before it is summarized: chosen model by model, kept by the server
// (kokpit_window.py) and followed by every harness. The gauge of a conversation opens it; Chat has it beside the model.
import * as React from 'react'
import { useQuery } from '@tanstack/react-query'
import { Gauge } from 'lucide-react'
import { useT } from '@/i18n'
import { api } from '@/lib/api'
import { fmtTokens } from '@/pages/sessions/util'
import { useMut } from '@/lib/queries/util'
import { Button, DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuSeparator, DropdownMenuTrigger, Input } from '@/components/ui'

type Choice = number | 'max' | null
export type ModelContext = { model: string; window: number | null; choice: Choice; at: number | null; auto: number | null; least: number }

const URL = '/api/kokpit/context'
const STEPS = [32_000, 64_000, 100_000, 128_000, 200_000, 300_000, 500_000]
const K = 1000

export const useModelContext = (model: string | null | undefined) =>
  useQuery({ queryKey: ['kokpit', 'context', model], queryFn: () => api.get<ModelContext>(URL, { model: model! }), enabled: !!model, staleTime: 60_000 })

/** `children`: the button; without it, a small one that says the limit. `chat`: the page Chat, which without a choice
 *  sends all that fits, whatever Settings -> Engine says. */
export function ContextMenu({ model, chat, children }: { model: string | null | undefined; chat?: boolean; children?: React.ReactElement }) {
  const t = useT()
  const { data } = useModelContext(model)
  const save = useMut((at: Choice) => api.put<ModelContext>(URL, { model, at }), { invalidate: [['kokpit', 'context']] })
  const [own, setOwn] = React.useState('')
  const [open, setOpen] = React.useState(false)
  const [typing, setTyping] = React.useState(false)
  if (!model) return children ?? null
  const steps = STEPS.filter((n) => !data?.window || n < data.window * 0.75)
  const custom = typeof data?.choice === 'number' && !steps.includes(data.choice) ? data.choice : null
  const typed = Math.round(Number(own.replace(',', '.')) * K)
  const fits = typed >= (data?.least ?? 0) && (!data?.window || typed <= data.window)
  const pick = (at: Choice) => save.mutate(at)
  return (
    <DropdownMenu open={open} onOpenChange={(v) => { setOpen(v); setTyping(false); setOwn('') }}>
      <DropdownMenuTrigger asChild>
        {children ?? (
          <Button size="sm" variant="ghost" className="h-8 gap-1.5 px-2 text-xs text-muted-foreground tabular-nums" aria-label={t('kok.ctx.title')} data-testid="context-menu">
            <Gauge className="size-3.5" /> {data?.at && (data.choice || !chat) ? fmtTokens(data.at) : <span className="max-md:sr-only">{t('kok.ctx.short')}</span>}
          </Button>
        )}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-72 max-w-[calc(100vw-1rem)]" data-testid="context-choices">
        <DropdownMenuLabel className="grid gap-0.5">
          <span>{t('kok.ctx.title')}</span>
          <span className="truncate text-xs font-normal text-muted-foreground">{model}{data?.window ? ` · ${fmtTokens(data.window)}` : ''}</span>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuRadioGroup value={String(data?.choice ?? 'auto')} onValueChange={(v) => pick(v === 'auto' ? null : v === 'max' ? 'max' : Number(v))}>
          <DropdownMenuRadioItem value="auto">{t('kok.ctx.auto')}<Side n={chat ? null : data?.auto} /></DropdownMenuRadioItem>
          <DropdownMenuRadioItem value="max">{t('kok.ctx.max')}<Side n={data?.window && data.window - Math.min(16_384, Math.floor(data.window / 4))} /></DropdownMenuRadioItem>
          {[...steps, ...(custom ? [custom] : [])].sort((a, b) => a - b).map((n) => (
            <DropdownMenuRadioItem key={n} value={String(n)}>{t('kok.ctx.at', { n: fmtTokens(n) })}</DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
        {/* an item first: the arrows of a menu only reach its items */}
        {!typing && <DropdownMenuItem className="pl-8" onSelect={(e) => { e.preventDefault(); setTyping(true) }}>{t('kok.ctx.other')}</DropdownMenuItem>}
        {typing && <form
          className="flex items-center gap-2 px-2 py-1.5"
          onKeyDown={(e) => e.key !== 'Escape' && e.stopPropagation()}   // the menu reads the keys to find an item: not those typed here
          onSubmit={(e) => {
            e.preventDefault()
            if (!fits) return
            pick(typed)
            setOpen(false)
          }}
        >
          <Input value={own} onChange={(e) => setOwn(e.target.value)} autoFocus inputMode="decimal" placeholder={t('kok.ctx.own')} aria-label={t('kok.ctx.own')} className="h-8 min-w-0 flex-1" />
          <Button type="submit" size="sm" variant="outline" disabled={!fits} loading={save.isPending}>{t('kok.ctx.set')}</Button>
        </form>}
        <DropdownMenuSeparator />
        <p className="px-2 pb-1.5 text-xs text-muted-foreground">{t('kok.ctx.hint')}</p>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

const Side = ({ n }: { n: number | null | undefined }) => (n ? <span className="ml-auto pl-3 text-xs text-muted-foreground tabular-nums">{fmtTokens(n)}</span> : null)

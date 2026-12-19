// The two switches of a Work conversation, at the bottom of its chat: "Allow everything" (root commands too, no wall
// around the topic, until turned off) and "Temporary environment" (a folder of its own with every right inside,
// removed with the conversation; chosen before the first message).
import { Box, ShieldOff } from 'lucide-react'
import { useT } from '@/i18n'
import { cn } from '@/lib/utils'
import { CodeBlock, Tooltip, confirm } from '@/components/ui'
import { api } from '@/lib/api'
import type { FullAccess } from './api'

const chip =
  'inline-flex h-6 shrink-0 items-center gap-1 rounded-md px-2 text-xs font-medium whitespace-nowrap transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring pointer-coarse:h-10'

/** On: everything is allowed. Turning it on asks once, and says how to give root to the server's user when it lacks it
 *  (`server` false: a run on this computer, whose rights come from the Windows app instead). */
export function FullAccessToggle({ on, onChange, server = true }: { on: boolean; onChange: (on: boolean) => void; server?: boolean }) {
  const t = useT()
  async function toggle() {
    if (on) return onChange(false)
    const fa = server ? await api.get<FullAccess>('/api/kokpit/full-access').catch(() => null) : null
    const ok = await confirm({
      title: t('work.full.confirm'),
      description: (
        <div className="grid gap-2 text-sm">
          <p>{t('work.full.desc')}</p>
          {fa && !fa.root_ready && !fa.is_root && (
            <>
              <p>{t('work.full.rootHow', { user: fa.user })}</p>
              <CodeBlock code={fa.setup} inline />
              <p className="text-muted-foreground">{t('work.full.rootUndo')}</p>
              <CodeBlock code={fa.undo} inline />
            </>
          )}
        </div>
      ),
      confirmText: t('work.full.on'),
      destructive: true,
    })
    if (ok) onChange(true)
  }
  return (
    <Tooltip content={t(on ? 'work.full.onTip' : 'work.full.offTip')}>
      <button
        type="button"
        aria-pressed={on}
        onClick={toggle}
        data-testid="full-access"
        className={cn(chip, on ? 'bg-destructive/15 text-destructive hover:bg-destructive/25' : 'text-muted-foreground hover:bg-accent hover:text-foreground')}
      >
        <ShieldOff className="size-3.5" /> <span className="@max-sm:hidden">{t('work.full.label')}</span>
      </button>
    </Tooltip>
  )
}

/** Before the first message: a switch. Afterwards (`folder` set): a badge saying where the conversation works. */
export function TempBoxToggle({ on, onChange, folder }: { on: boolean; onChange?: (on: boolean) => void; folder?: string | null }) {
  const t = useT()
  if (folder)
    return (
      <Tooltip content={t('work.box.inTip', { path: folder })}>
        <span className={cn(chip, 'bg-primary/12 text-primary')} data-testid="temp-box">
          <Box className="size-3.5" /> <span className="@max-sm:hidden">{t('work.box.label')}</span>
        </span>
      </Tooltip>
    )
  return (
    <Tooltip content={t('work.box.tip')}>
      <button
        type="button"
        aria-pressed={on}
        onClick={() => onChange?.(!on)}
        data-testid="temp-box"
        className={cn(chip, on ? 'bg-primary/12 text-primary hover:bg-primary/20' : 'text-muted-foreground hover:bg-accent hover:text-foreground')}
      >
        <Box className="size-3.5" /> <span className="@max-sm:hidden">{t('work.box.label')}</span>
      </button>
    </Tooltip>
  )
}

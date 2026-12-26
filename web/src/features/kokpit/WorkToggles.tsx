// "Allow everything" (root commands too, no wall around the topic, until turned off: the last choice of a Work
// conversation's PermissionPicker, a switch for an agent) and where a conversation works: "On the computer" or
// "Sandbox" (a folder of its own with every right inside, nothing written outside, removed with the conversation; chosen
// before the first message).
import { Box, Monitor } from 'lucide-react'
import { useT, type TFn } from '@/i18n'
import { cn } from '@/lib/utils'
import { CodeBlock, Switch, Tooltip, confirm } from '@/components/ui'
import { api } from '@/lib/api'
import type { FullAccess } from './api'

export const chip =
  'inline-flex h-6 shrink-0 items-center gap-1 rounded-md px-2 text-xs font-medium whitespace-nowrap transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring pointer-coarse:h-10'

/** Asks once before everything is allowed, and says how to give root to the server's user when it lacks it. */
export async function confirmFullAccess(t: TFn, { agent = false } = {}): Promise<boolean> {
  const fa = await api.get<FullAccess>('/api/kokpit/full-access').catch(() => null)
  return confirm({
    title: t(agent ? 'work.full.confirmAgent' : 'work.full.confirm'),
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
}

/** On: everything is allowed (confirmFullAccess). */
export function FullAccessToggle({ on, onChange }: { on: boolean; onChange: (on: boolean) => void }) {
  const t = useT()
  async function toggle() {
    if (on || (await confirmFullAccess(t, { agent: true }))) onChange(!on)
  }
  return (
    <Tooltip content={t(on ? 'work.full.onTip' : 'work.full.offTip')}>
      <label className={cn('inline-flex shrink-0 cursor-pointer items-center gap-2 px-1 text-xs font-medium whitespace-nowrap', on ? 'text-destructive' : 'text-muted-foreground')}>
        <Switch checked={on} onCheckedChange={() => void toggle()} data-testid="full-access" aria-label={t('work.full.label')} />
        {t('work.full.label')}
      </label>
    </Tooltip>
  )
}

/** Before the first message: a switch. Afterwards (`folder` set): a badge saying where the conversation works. */
export function TempBoxToggle({ on, onChange, folder, disabled }: { on: boolean; onChange?: (on: boolean) => void; folder?: string | null; /** this server cannot run a sandbox */ disabled?: boolean }) {
  const t = useT()
  if (folder)
    return (
      <Tooltip content={t('work.box.inTip', { path: folder })}>
        <span className={cn(chip, 'bg-primary/12 text-primary')} data-testid="temp-box">
          <Box className="size-3.5" /> {t('work.box.label')}
        </span>
      </Tooltip>
    )
  return (
    <Tooltip content={t(disabled ? 'kok.talk.toolsOff' : on ? 'work.box.tip' : 'work.box.offTip')}>
      <button
        type="button"
        aria-pressed={on}
        aria-disabled={disabled}
        onClick={() => !disabled && onChange?.(!on)}
        data-testid="temp-box"
        className={cn(chip, 'border', on ? 'border-primary/40 bg-primary/12 text-primary hover:bg-primary/20' : 'text-foreground hover:bg-accent')}
      >
        {on ? <Box className="size-3.5" /> : <Monitor className="size-3.5" />} {t(on ? 'work.box.label' : 'work.box.offLabel')}
      </button>
    </Tooltip>
  )
}

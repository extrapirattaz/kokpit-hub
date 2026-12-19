// The two switches of a Work conversation, at the bottom of its chat: "Allow everything" (root commands too, no wall
// around the topic, until turned off) and where it works: "On the computer" or "Sandbox" (a folder of its own with
// every right inside, nothing written outside, removed with the conversation; chosen before the first message).
// An agent has the first one as an on/off switch (`asSwitch`).
import { Box, Monitor, ShieldOff } from 'lucide-react'
import { useT } from '@/i18n'
import { cn } from '@/lib/utils'
import { CodeBlock, Switch, Tooltip, confirm } from '@/components/ui'
import { api } from '@/lib/api'
import type { FullAccess } from './api'

const chip =
  'inline-flex h-6 shrink-0 items-center gap-1 rounded-md px-2 text-xs font-medium whitespace-nowrap transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring pointer-coarse:h-10'

/** On: everything is allowed. Turning it on asks once, and says how to give root to the server's user when it lacks it
 *  (`server` false: a run on this computer, whose rights come from the Windows app instead). */
export function FullAccessToggle({ on, onChange, server = true, asSwitch = false }: { on: boolean; onChange: (on: boolean) => void; server?: boolean; asSwitch?: boolean }) {
  const t = useT()
  async function toggle() {
    if (on) return onChange(false)
    const fa = server ? await api.get<FullAccess>('/api/kokpit/full-access').catch(() => null) : null
    const ok = await confirm({
      title: t(asSwitch ? 'work.full.confirmAgent' : 'work.full.confirm'),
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
  if (asSwitch)
    return (
      <Tooltip content={t(on ? 'work.full.onTip' : 'work.full.offTip')}>
        <label className={cn('inline-flex shrink-0 cursor-pointer items-center gap-2 px-1 text-xs font-medium whitespace-nowrap', on ? 'text-destructive' : 'text-muted-foreground')}>
          <Switch checked={on} onCheckedChange={() => void toggle()} data-testid="full-access" aria-label={t('work.full.label')} />
          {t('work.full.label')}
        </label>
      </Tooltip>
    )
  return (
    <Tooltip content={t(on ? 'work.full.onTip' : 'work.full.offTip')}>
      <button
        type="button"
        aria-pressed={on}
        onClick={toggle}
        data-testid="full-access"
        className={cn(chip, on ? 'bg-destructive/15 text-destructive hover:bg-destructive/25' : 'text-muted-foreground hover:bg-accent hover:text-foreground')}
      >
        <ShieldOff className="size-3.5" /> {t('work.full.label')}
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
          <Box className="size-3.5" /> {t('work.box.label')}
        </span>
      </Tooltip>
    )
  return (
    <Tooltip content={t(on ? 'work.box.tip' : 'work.box.offTip')}>
      <button
        type="button"
        aria-pressed={on}
        onClick={() => onChange?.(!on)}
        data-testid="temp-box"
        className={cn(chip, 'border', on ? 'border-primary/40 bg-primary/12 text-primary hover:bg-primary/20' : 'text-foreground hover:bg-accent')}
      >
        {on ? <Box className="size-3.5" /> : <Monitor className="size-3.5" />} {t(on ? 'work.box.label' : 'work.box.offLabel')}
      </button>
    </Tooltip>
  )
}

// The permissions of a Work conversation, at the bottom of its chat: the modes of its harness itself, by their official
// names, then "everything" (root commands too: FullAccessToggle's confirmation). A harness with a plan mode has it here too.
import { ChevronDown, ShieldCheck, ShieldOff } from 'lucide-react'
import { DropdownMenu, DropdownMenuContent, DropdownMenuLabel, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Tooltip } from '@/components/ui'
import { useT } from '@/i18n'
import { useClaudeStatus, useWorkspace } from '@/lib/queries'
import { cn } from '@/lib/utils'
import type { Engine } from '@/lib/types'
import { chip, confirmFullAccess } from './WorkToggles'

export type PermissionPatch = { permission?: string; full_access?: boolean; plan_mode?: boolean }
const PLAN = ':plan'
const ROOT = ':root'
const SET = ':set' // what the topic or Settings -> Security says, when it is not the harness's automatic mode

export function PermissionPicker({ engine, path, value, full, plan, onChange }: { engine: Engine | null; path: string; value?: string; full: boolean; plan: boolean; onChange: (p: PermissionPatch) => void }) {
  const t = useT()
  const { data: ws } = useWorkspace()
  const { data: server } = useClaudeStatus()
  const own = ws?.projects.flatMap((p) => p.topics).find((x) => x.path === path)?.permission_mode || server?.permission_mode || 'auto'
  const set = own === 'auto' || own === 'sandbox' ? '' : t(`claude.mode.${own}`)
  const modes = engine?.permissions ?? []
  const auto = modes.find((m) => m.default)
  const mode = modes.find((m) => m.id === value) ?? auto
  if (!engine || !mode) return null
  const planned = plan && engine.plan_mode
  const inherited = !!set && !value
  const current = full ? ROOT : planned ? PLAN : inherited ? SET : mode.id
  const name = full ? t('work.full.label') : planned ? t('plan.chip') : inherited ? set : mode.name
  const pick = async (id: string) => {
    const patch = { permission: (id === auto?.id && !set) || id.startsWith(':') ? '' : id, full_access: id === ROOT, plan_mode: id === PLAN }
    if (id !== current && (id !== ROOT || (await confirmFullAccess(t)))) onChange(patch)
  }
  const row = (id: string, title: string, hint: string) => (
    <DropdownMenuRadioItem key={id} value={id} data-testid={`permission-${id}`}>
      <span className="min-w-0">
        <span className="block">{title}</span>
        <span className="block text-xs text-muted-foreground">{hint}</span>
      </span>
    </DropdownMenuRadioItem>
  )
  return (
    <DropdownMenu>
      <Tooltip content={t('work.perm.tip', { tool: engine.label, mode: name })}>
        <DropdownMenuTrigger
          data-testid="permissions"
          aria-label={t('work.perm.tip', { tool: engine.label, mode: name })}
          className={cn(chip, full ? 'bg-destructive/15 text-destructive hover:bg-destructive/25' : 'text-muted-foreground hover:bg-accent hover:text-foreground')}
        >
          {full ? <ShieldOff className="size-3.5" /> : <ShieldCheck className="size-3.5" />}
          <span className="@max-sm:sr-only">{name}</span>
          <ChevronDown className="size-3 opacity-60" />
        </DropdownMenuTrigger>
      </Tooltip>
      <DropdownMenuContent align="start" className="w-80 max-w-[calc(100vw-1rem)]">
        <DropdownMenuLabel>{engine.label}</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={current} onValueChange={(id) => void pick(id)}>
          {set && row(SET, set, t('work.perm.inherit'))}
          {modes.map((m) => row(m.id, m.default ? `${m.name} · ${t('work.perm.default')}` : m.name, t(`work.perm.${m.kind}`)))}
          {engine.plan_mode && row(PLAN, t('plan.chip'), t('work.perm.read'))}
          <DropdownMenuSeparator />
          {row(ROOT, t('work.full.label'), t('work.perm.root'))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

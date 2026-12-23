// The sub-folders of a project's agents (agent.json `folder`, a name): agents of one theme together, in the list, the
// Office and the forms. A folder exists as long as an agent is in it.
import * as React from 'react'
import { ChevronRight, Folder } from 'lucide-react'
import { useT } from '@/i18n'
import { useAgents } from '@/lib/queries'
import type { Agent } from '@/lib/types'
import { cn } from '@/lib/utils'
import { CountBadge, FormField, Input } from '@/components/ui'

/** The agents without a folder first, then each folder by name; the agents keep their order. */
export function byFolder<T extends Pick<Agent, 'folder'>>(agents: T[]): { folder: string; agents: T[] }[] {
  const names = [...new Set(agents.map((a) => a.folder || ''))].sort((a, b) => (a && b ? a.localeCompare(b) : a ? 1 : -1))
  return names.map((folder) => ({ folder, agents: agents.filter((a) => (a.folder || '') === folder) }))
}

const HEAD = 'flex h-8 w-full items-center gap-1.5 rounded-md px-1.5 text-left text-[13px] font-medium text-muted-foreground'

/** `onToggle`: it folds (the list); without it, a plain title (the Office). */
export function FolderHead({ name, count, open, unread = 0, onToggle }: { name: string; count: number; open?: boolean; unread?: number; onToggle?: () => void }) {
  const inside = (
    <>
      {onToggle && <ChevronRight className={cn('size-3.5 shrink-0 transition-transform duration-150', open && 'rotate-90')} />}
      <Folder className="size-3.5 shrink-0" />
      <span className="truncate">{name}</span>
      <span className="text-xs font-normal tabular-nums opacity-70">{count}</span>
      <CountBadge count={unread} className="ml-auto" />
    </>
  )
  return onToggle ? (
    <button type="button" onClick={onToggle} aria-expanded={open} data-testid="agents-folder" className={cn(HEAD, 'pl-3 outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring max-md:h-11')}>{inside}</button>
  ) : (
    <h3 className={HEAD}>{inside}</h3>
  )
}

/** Picks a folder of this project, or names a new one. */
export function FolderInputField({ project, value, onChange, autoFocus }: { project: string; value: string; onChange: (v: string) => void; autoFocus?: boolean }) {
  const t = useT()
  const id = React.useId()
  const { data } = useAgents()
  const names = byFolder((data?.agents || []).filter((a) => a.project === project)).map((x) => x.folder).filter(Boolean)
  return (
    <>
      <FormField label={t('agents.folder.label')} hint={t('agents.folder.hint')}>
        <Input value={value} onChange={(e) => onChange(e.target.value)} maxLength={40} list={id} autoFocus={autoFocus} placeholder={t('agents.folder.placeholder')} data-testid="agent-folder" />
      </FormField>
      <datalist id={id}>{names.map((n) => <option key={n} value={n} />)}</datalist>
    </>
  )
}

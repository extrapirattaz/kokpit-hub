// Where the harness of a Work conversation works, at the bottom of its chat: on this server or on the Windows computer
// that has the project's folder, with the same models of the server. "Sync" keeps both folders the same.
import * as React from 'react'
import { ChevronDown, FolderSync, Monitor, Server } from 'lucide-react'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { toast, Tooltip } from '@/components/ui'
import { useT } from '@/i18n'
import { errorMessage } from '@/lib/api'
import { cn } from '@/lib/utils'
import { useProjectLink } from './api'
import { pickFolder } from './appBridge'
import { inApp, linkHere, usePlace } from './pc'
import { SyncDialog } from './SyncDialog'
import { chip } from './WorkToggles'

export type Place = '' | 'pc'
const HERE = 'here'
const PC = 'pc'

/** Chooses the project's folder on this computer, in the app's own dialog: false when it was closed. */
export function usePickPcFolder() {
  const link = useProjectLink()
  return async (project: string) => {
    const device = await linkHere()
    const dir = await pickFolder()
    if (dir) await link.mutateAsync({ name: project, pc: { device, dir } })
    return !!dir
  }
}

export function PlacePicker({ path, on, onChange }: { path: string; on: Place; onChange: (on: Place, engines: string[]) => void }) {
  const t = useT()
  const { project, pc, os, engines, offered } = usePlace(path)
  const pick = usePickPcFolder()
  const [syncing, setSyncing] = React.useState(false)
  if (!project || (!offered && !on)) return null
  const name = on ? 'Windows' : os
  const Icon = on ? Monitor : Server
  const choose = async (id: string) => {
    if (id === HERE) return onChange('', [])
    try {
      if (pc || (await pick(project.name))) onChange(PC, engines)
    } catch (e) {
      toast.error(errorMessage(e))
    }
  }
  const there = !pc ? t(inApp() ? 'kok.pc.pick' : 'kok.pc.needApp') : !pc.online ? t('kok.pc.offline', { name: pc.name }) : `${pc.name} · ${project.pc?.dir}`
  return (
    <>
      <DropdownMenu>
        <Tooltip content={t('kok.pc.tip', { os: name })}>
          <DropdownMenuTrigger data-testid="place" aria-label={t('kok.pc.tip', { os: name })} className={cn(chip, 'text-muted-foreground hover:bg-accent hover:text-foreground')}>
            <Icon className="size-3.5" />
            <span className="@max-sm:sr-only">{name}</span>
            <ChevronDown className="size-3 opacity-60" />
          </DropdownMenuTrigger>
        </Tooltip>
        <DropdownMenuContent align="start" className="w-80 max-w-[calc(100vw-1rem)]">
          <DropdownMenuLabel>{t('kok.pc.where')}</DropdownMenuLabel>
          <DropdownMenuRadioGroup value={on || HERE} onValueChange={(id) => void choose(id)}>
            <Row id={HERE} title={t('kok.pc.harness', { os })} hint={project.folder || t('kok.pc.ownFolder')} />
            <Row id={PC} title={t('kok.pc.harness', { os: 'Windows' })} hint={there} off={!pc && !inApp()} />
          </DropdownMenuRadioGroup>
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => setSyncing(true)} data-testid="place-sync">
            <FolderSync /> {t('kok.pc.syncOpen')}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {syncing && <SyncDialog project={project.name} onClose={() => setSyncing(false)} />}
    </>
  )
}

function Row({ id, title, hint, off }: { id: string; title: string; hint: string; off?: boolean }) {
  return (
    <DropdownMenuRadioItem value={id} disabled={off} data-testid={`place-${id}`}>
      <span className="min-w-0">
        <span className="block">{title}</span>
        <span className="block break-words text-xs text-muted-foreground">{hint}</span>
      </span>
    </DropdownMenuRadioItem>
  )
}

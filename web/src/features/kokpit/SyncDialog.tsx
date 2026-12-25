// "Sync" of one project: its folder on the server and its folder on this computer, both chosen here, then kept the same
// by the Windows app while it is open (FolderSync.tsx).
import * as React from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Folder, FolderOpen } from 'lucide-react'
import { useLang, useT } from '@/i18n'
import { errorMessage } from '@/lib/api'
import { fmtRelative } from '@/lib/format'
import { Button, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, FormField, Input, Skeleton } from '@/components/ui'
import { useProjectLink, useProjectPage, type ProjectOverview } from './api'
import { pickFolder } from './appBridge'
import { FolderBrowser } from './FolderBrowser'
import { canSync, keepFolder, stopSync, thisDevice, useSyncStatus } from './FolderSync'
import { useHere } from './pc'

export function SyncDialog({ project, onClose }: { project: string; onClose: () => void }) {
  const t = useT()
  const { data: page } = useProjectPage(project)
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="md:max-w-xl">
        <DialogHeader>
          <DialogTitle>{t('kok.pc.sync', { name: project })}</DialogTitle>
          <DialogDescription>{t('kok.project.folderDesc')}</DialogDescription>
        </DialogHeader>
        {!page ? <Skeleton className="h-32" /> : (
          <>
            {page.computers.length > 0 && <Synced page={page} onClose={onClose} />}
            {!canSync() ? !page.computers.length && <p className="text-sm text-muted-foreground">{t('kok.project.joinHint')}</p>
              : !page.computers.some((c) => c.device === thisDevice()) && <Choose page={page} onClose={onClose} />}
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}

/** Each computer that keeps it, when it last did, and the button that stops it. */
export function Synced({ page, onClose }: { page: ProjectOverview; onClose?: () => void }) {
  const t = useT()
  const lang = useLang()
  const qc = useQueryClient()
  const status = useSyncStatus()
  const [fail, setFail] = React.useState('')
  const stop = (id: string) => stopSync(id).then(() => (void qc.invalidateQueries({ queryKey: ['kokpit', 'project'] }), onClose?.()), (e) => setFail(errorMessage(e)))
  return (
    <div className="grid gap-3 text-sm">
      {page.computers.map((c) => {
        const s = status[c.id]
        return (
          <div key={c.id} className="grid gap-1">
            <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
              <span className="shrink-0 font-medium">{c.device}</span>
              <span className="min-w-0 flex-1 basis-40 truncate font-mono text-xs text-muted-foreground" title={c.dir}>{c.dir}</span>
              <span className="text-xs text-muted-foreground">{s?.busy ? t('kok.sync.busy') : c.at ? t('kok.project.syncedAt', { when: fmtRelative(c.at, lang) }) : t('kok.sync.waiting')}</span>
              <Button size="sm" variant="outline" onClick={() => void stop(c.id)} data-testid="sync-stop">{t('kok.pc.syncStop')}</Button>
            </div>
            {!!s?.big && <p className="text-warning">{t('kok.sync.big', { n: s.big })}</p>}
            {s?.errors.map((e) => <p key={e} className="text-destructive">{e}</p>)}
          </div>
        )
      })}
      {fail && <p className="text-destructive">{fail}</p>}
    </div>
  )
}

function Choose({ page, onClose }: { page: ProjectOverview; onClose: () => void }) {
  const t = useT()
  const qc = useQueryClient()
  const link = useProjectLink()
  const { data: here } = useHere()
  const [folder, setFolder] = React.useState(page.folder)
  const [picked, setPicked] = React.useState('')
  const dir = picked || (page.pc && page.pc.device === here ? page.pc.dir.replaceAll('/', '\\') : '') // its Windows harness's folder
  const fixed = page.computers.length > 0 // another computer keeps this folder already
  const [browse, setBrowse] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const [err, setErr] = React.useState('')
  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      if (folder !== page.folder) await link.mutateAsync({ name: page.name, folder })
      await keepFolder(dir, page.name)
      if (here) await link.mutateAsync({ name: page.name, pc: { device: here, dir } }) // a Windows harness works there too
      await qc.invalidateQueries({ queryKey: ['kokpit', 'project'] })
      onClose()
    } catch (x) {
      setErr(errorMessage(x))
      setBusy(false)
    }
  }
  return (
    <form onSubmit={submit} className="grid gap-4" noValidate>
      <FormField label={t('kok.pc.serverFolder')}>
        <div className="flex gap-2">
          <Input value={folder} onChange={(e) => setFolder(e.target.value)} disabled={fixed} className="font-mono text-[13px]" autoComplete="off" />
          <Button type="button" variant="outline" disabled={fixed} onClick={() => setBrowse((b) => !b)} aria-expanded={browse} data-testid="sync-browse"><Folder /> {t('kok.proj.browse')}</Button>
        </div>
      </FormField>
      {browse && <FolderBrowser start={folder} onPick={setFolder} />}
      <FormField label={`${t('kok.proj.here')} (${thisDevice()})`} error={err || undefined}>
        <div className="flex items-center gap-2">
          <Button type="button" variant="outline" onClick={() => void pickFolder().then((d) => d && setPicked(d))} data-testid="sync-pick"><FolderOpen /> {t('kok.proj.herePick')}</Button>
          <span className="min-w-0 truncate font-mono text-[13px]" title={dir}>{dir}</span>
        </div>
      </FormField>
      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onClose}>{t('common.cancel')}</Button>
        <Button type="submit" loading={busy} disabled={!dir || !folder.trim()} data-testid="sync-go">{t('kok.pc.syncGo')}</Button>
      </DialogFooter>
    </form>
  )
}

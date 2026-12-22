// New project: a name, a folder of the server (picked in a folder browser) and, if wanted, a project of the KNO vault.
// A KNO project brings its own folder. "Connect KNO" registers the vault for every conversation, in one click.
import * as React from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowUp, Folder, FolderOpen, Link2 } from 'lucide-react'
import { useT } from '@/i18n'
import { api, errorMessage } from '@/lib/api'
import { qk } from '@/lib/queries/keys'
import { useWorkspace } from '@/lib/queries'
import { Button, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, FormField, Input, Select } from '@/components/ui'
import type { Project } from '@/lib/types'
import { usePickFolder } from './appBridge'
import { canSync, keepFolder } from './FolderSync'
import { useFolders, useKno, useKnoConnect, useProjectLink } from './api'

export function NewProjectDialog({ onClose, onCreated, name: startName = '', folder: startFolder = '' }: { onClose: () => void; onCreated: (topicPath: string) => void; name?: string; folder?: string }) {
  const t = useT()
  const qc = useQueryClient()
  const { data: kno } = useKno()
  const connect = useKnoConnect()
  const [name, setName] = React.useState(startName)
  const [knoId, setKnoId] = React.useState('auto') // 'auto': the server finds or makes it ("" would show the placeholder)
  const [folder, setFolder] = React.useState(startFolder)
  const [browse, setBrowse] = React.useState(false)
  const { data: ws } = useWorkspace()
  // a folder of this computer: kept the same as the server's once the project is made (nothing before)
  const [dir, setDir] = React.useState('')
  const pick = usePickFolder((d) => {
    setDir(d)
    setErr('')
    if (!name.trim()) setName(d.split(/[\\/]/).filter(Boolean).pop() || '')
  })
  const [busy, setBusy] = React.useState(false)
  const [err, setErr] = React.useState('')
  const linked = kno?.projects.find((p) => p.id === knoId)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!name.trim()) return setErr(t('kok.proj.nameNeeded'))
    setBusy(true)
    try {
      const at = dir ? (await keepFolder(dir)).folder : folder
      const already = at && ws?.projects.find((p) => p.folder === at)
      if (already) {
        onClose()
        return onCreated(already.topics[0]?.path ?? `projects/${already.name}/topics/main`)
      }
      const made = await api.post<{ name: string }>('/api/kokpit/projects', { name: name.trim(), folder: at, kno: knoId === 'auto' ? '' : knoId })
      await qc.invalidateQueries({ queryKey: qk.workspace })
      onClose()
      onCreated(`projects/${made.name}/topics/main`)
    } catch (x) {
      setErr(errorMessage(x))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="md:max-w-xl">
        <form onSubmit={submit} className="grid gap-4" noValidate>
          <DialogHeader>
            <DialogTitle>{t('sessions.tree.newProject')}</DialogTitle>
            <DialogDescription>{t('kok.proj.desc')}</DialogDescription>
          </DialogHeader>
          <FormField label={t('kok.proj.name')} error={err || undefined}>
            <Input autoFocus value={name} onChange={(e) => (setName(e.target.value), setErr(''))} maxLength={200} autoComplete="off" />
          </FormField>
          <FormField label={t('kok.proj.kno')} hint={kno?.available ? (kno.connected ? t('kok.proj.knoOn') : t('kok.proj.knoOff')) : t('kok.proj.knoNone')}>
            <div className="flex flex-wrap items-center gap-2">
              <Select
                value={knoId}
                onValueChange={(v) => {
                  setKnoId(v)
                  const p = kno?.projects.find((x) => x.id === v)
                  if (p) {
                    setFolder(p.folder)
                    if (!name.trim()) setName(p.name)
                  }
                }}
                placeholder={t('kok.proj.knoPick')}
                aria-label={t('kok.proj.kno')}
                disabled={!kno?.available}
                className="w-64"
                options={[{ value: 'auto', label: t('kok.proj.knoAuto') }, { value: 'none', label: t('kok.proj.knoNoLink') }, ...(kno?.projects || []).map((p) => ({ value: p.id, label: `${p.name} · ${p.status}` }))]}
              />
              {kno?.available && !kno.connected && (
                <Button type="button" variant="outline" size="sm" loading={connect.isPending} onClick={() => connect.mutate()}>
                  <Link2 />
                  {t('kok.proj.connect')}
                </Button>
              )}
            </div>
          </FormField>
          {canSync() && (
            <FormField label={t('kok.proj.here')} hint={t('kok.proj.hereHint')}>
              <div className="flex items-center gap-2">
                <Button type="button" variant="outline" onClick={pick} data-testid="project-pick-here">
                  <FolderOpen /> {t('kok.proj.herePick')}
                </Button>
                <span className="min-w-0 truncate font-mono text-[13px]" title={dir}>{dir}</span>
              </div>
            </FormField>
          )}
          {!dir && <FormField label={t('kok.proj.folder')} hint={linked ? t('kok.proj.folderKno') : t('kok.proj.folderHint')}>
            <div className="flex gap-2">
              <Input value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="/home/…" className="font-mono text-[13px]" autoComplete="off" />
              <Button type="button" variant="outline" onClick={() => setBrowse((b) => !b)} aria-expanded={browse}>
                <Folder />
                {t('kok.proj.browse')}
              </Button>
            </div>
          </FormField>}
          {!dir && browse && <FolderBrowser start={folder} onPick={(p) => setFolder(p)} />}
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onClose}>
              {t('common.cancel')}
            </Button>
            <Button type="submit" loading={busy}>
              {t('workspace.create')}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** The sub-folders of a server folder: click to go in, ↑ to go up; the folder shown is the one picked. */
function FolderBrowser({ start, onPick }: { start: string; onPick: (path: string) => void }) {
  const t = useT()
  const [at, setAt] = React.useState(start)
  const { data, error } = useFolders(at)
  React.useEffect(() => {
    if (data?.path) onPick(data.path)
  }, [data?.path]) // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <p className="rounded-md border p-2 text-sm text-destructive">{errorMessage(error)}</p>
  return (
    <div className="grid max-h-64 gap-0.5 overflow-y-auto rounded-md border p-1.5 text-sm">
      {data?.parent && (
        <button type="button" onClick={() => setAt(data.parent)} className="flex items-center gap-2 rounded px-2 py-1 text-left text-muted-foreground hover:bg-muted">
          <ArrowUp className="size-3.5" /> {t('kok.proj.up')}
        </button>
      )}
      {(data?.folders || []).map((f) => (
        <button key={f} type="button" onClick={() => setAt(`${data!.path.replace(/\/$/, '')}/${f}`)} className="flex items-center gap-2 rounded px-2 py-1 text-left hover:bg-muted">
          <Folder className="size-3.5 text-primary" /> {f}
        </button>
      ))}
      {data && data.folders.length === 0 && <p className="px-2 py-1 text-muted-foreground">{t('kok.proj.noSub')}</p>}
    </div>
  )
}

/** A project already there: its folder and its KNO project, changed or removed. */
export function LinkProjectDialog({ project, onClose }: { project: Project; onClose: () => void }) {
  const t = useT()
  const { data: kno } = useKno()
  const connect = useKnoConnect()
  const link = useProjectLink()
  const [knoId, setKnoId] = React.useState(project.kno?.id || '')
  const [folder, setFolder] = React.useState(project.folder || '')
  const [browse, setBrowse] = React.useState(false)
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="md:max-w-xl">
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            link.mutate({ name: project.name, folder, kno: knoId }, { onSuccess: onClose })
          }}
        >
          <DialogHeader>
            <DialogTitle>{t('kok.proj.link')}</DialogTitle>
            <DialogDescription>{project.name}</DialogDescription>
          </DialogHeader>
          <FormField label={t('kok.proj.kno')} hint={kno?.available ? (kno.connected ? t('kok.proj.knoOn') : t('kok.proj.knoOff')) : t('kok.proj.knoNone')}>
            <div className="flex flex-wrap items-center gap-2">
              <Select
                value={knoId}
                onValueChange={(v) => {
                  setKnoId(v)
                  const p = kno?.projects.find((x) => x.id === v)
                  if (p && !folder) setFolder(p.folder)
                }}
                aria-label={t('kok.proj.kno')}
                disabled={!kno?.available}
                className="w-64"
                options={[{ value: '', label: t('kok.proj.knoNoLink') }, ...(kno?.projects || []).map((p) => ({ value: p.id, label: `${p.name} · ${p.status}` }))]}
              />
              {kno?.available && !kno.connected && (
                <Button type="button" variant="outline" size="sm" loading={connect.isPending} onClick={() => connect.mutate()}>
                  <Link2 />
                  {t('kok.proj.connect')}
                </Button>
              )}
            </div>
          </FormField>
          <FormField label={t('kok.proj.folder')} hint={t('kok.proj.folderHint')}>
            <div className="flex gap-2">
              <Input value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="/home/…" className="font-mono text-[13px]" autoComplete="off" />
              <Button type="button" variant="outline" onClick={() => setBrowse((b) => !b)} aria-expanded={browse}>
                <Folder />
                {t('kok.proj.browse')}
              </Button>
            </div>
          </FormField>
          {browse && <FolderBrowser start={folder} onPick={setFolder} />}
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onClose}>
              {t('common.cancel')}
            </Button>
            <Button type="submit" loading={link.isPending}>
              {t('common.save')}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

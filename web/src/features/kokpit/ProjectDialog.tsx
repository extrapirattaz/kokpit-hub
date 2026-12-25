// New project: a name, a folder of the server (picked in a folder browser), in the Windows app one of this computer (its
// harnesses work there; both can be kept the same) and, if wanted, a project of the KNO vault.
// A KNO project brings its own folder. "Connect KNO" registers the vault for every conversation, in one click.
import * as React from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Folder, FolderOpen, Link2 } from 'lucide-react'
import { useT } from '@/i18n'
import { api, errorMessage } from '@/lib/api'
import { qk } from '@/lib/queries/keys'
import { Button, Checkbox, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, FormField, Input, Select } from '@/components/ui'
import type { Project } from '@/lib/types'
import { pickFolder } from './appBridge'
import { FolderBrowser } from './FolderBrowser'
import { canSync, keepFolder } from './FolderSync'
import { inApp, linkHere } from './pc'
import { useKno, useKnoConnect, useProjectLink } from './api'

export function NewProjectDialog({ onClose, onCreated, name: startName = '', folder: startFolder = '' }: { onClose: () => void; onCreated: (topicPath: string) => void; name?: string; folder?: string }) {
  const t = useT()
  const qc = useQueryClient()
  const { data: kno } = useKno()
  const connect = useKnoConnect()
  const [name, setName] = React.useState(startName)
  const [knoId, setKnoId] = React.useState('auto') // 'auto': the server finds or makes it ("" would show the placeholder)
  const [folder, setFolder] = React.useState(startFolder)
  const [browse, setBrowse] = React.useState(false)
  const link = useProjectLink()
  const [dir, setDir] = React.useState('') // of this computer
  const [same, setSame] = React.useState(true)
  const pick = async () => {
    const d = await pickFolder()
    if (!d) return
    setDir(d)
    setErr('')
    if (!name.trim()) setName(d.split(/[\\/]/).filter(Boolean).pop() || '')
  }
  const [busy, setBusy] = React.useState(false)
  const [err, setErr] = React.useState('')
  const made = React.useRef('') // the project created, when what follows failed: the next try goes on from it
  const linked = kno?.projects.find((p) => p.id === knoId)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!name.trim()) return setErr(t('kok.proj.nameNeeded'))
    setBusy(true)
    try {
      const device = dir && inApp() ? await linkHere() : '' // asked first: a "no" makes no project
      made.current ||= (await api.post<{ name: string }>('/api/kokpit/projects', { name: name.trim(), folder, kno: knoId === 'auto' ? '' : knoId })).name
      if (device) await link.mutateAsync({ name: made.current, pc: { device, dir } })
      if (dir && same) await keepFolder(dir, made.current)
      await qc.invalidateQueries({ queryKey: qk.workspace })
      onClose()
      onCreated(`projects/${made.current}/topics/main`)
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
          <FormField label={canSync() ? t('kok.pc.serverFolder') : t('kok.proj.folder')} hint={linked ? t('kok.proj.folderKno') : t('kok.proj.folderHint')}>
            <div className="flex gap-2">
              <Input value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="/home/…" className="font-mono text-[13px]" autoComplete="off" />
              <Button type="button" variant="outline" onClick={() => setBrowse((b) => !b)} aria-expanded={browse}>
                <Folder />
                {t('kok.proj.browse')}
              </Button>
            </div>
          </FormField>
          {browse && <FolderBrowser start={folder} onPick={(p) => setFolder(p)} />}
          {canSync() && (
            <FormField label={t('kok.proj.here')} hint={t('kok.proj.hereHint')}>
              <div>
                <div className="flex items-center gap-2">
                  <Button type="button" variant="outline" onClick={() => void pick()} data-testid="project-pick-here">
                    <FolderOpen /> {t('kok.proj.herePick')}
                  </Button>
                  <span className="min-w-0 truncate font-mono text-[13px]" title={dir}>{dir}</span>
                </div>
                {dir && (
                  <label className="mt-2 flex items-center gap-2 text-sm">
                    <Checkbox checked={same} onCheckedChange={(v) => setSame(v === true)} /> {t('kok.pc.same')}
                  </label>
                )}
              </div>
            </FormField>
          )}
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

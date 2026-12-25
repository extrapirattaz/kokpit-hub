import * as React from 'react'
import { ArrowUp, Folder, FolderPlus } from 'lucide-react'
import { useT } from '@/i18n'
import { api, errorMessage } from '@/lib/api'
import { Button, Input } from '@/components/ui'
import { useFolders } from './api'

/** The sub-folders of a server folder: click to go in, ↑ to go up; the folder shown is the one picked. */
export function FolderBrowser({ start, onPick }: { start: string; onPick: (path: string) => void }) {
  const t = useT()
  const [at, setAt] = React.useState(start)
  const [name, setName] = React.useState('')
  const [fail, setFail] = React.useState('')
  const { data, error } = useFolders(at)
  React.useEffect(() => {
    if (data?.path) onPick(data.path)
  }, [data?.path]) // eslint-disable-line react-hooks/exhaustive-deps
  if (error)
    return (
      <div className="flex items-center justify-between gap-2 rounded-md border p-2 text-sm">
        <p className="text-destructive">{errorMessage(error)}</p>
        {at && <Button type="button" variant="outline" size="sm" onClick={() => setAt('')}><ArrowUp /> {t('kok.proj.up')}</Button>}
      </div>
    )
  const make = async () => {
    try {
      setAt((await api.post<{ path: string }>('/api/kokpit/folders', { parent: data!.path, name })).path)
      setName('')
      setFail('')
    } catch (e) {
      setFail(errorMessage(e))
    }
  }
  return (
    <div className="grid gap-1.5 rounded-md border p-1.5 text-sm">
      <div className="grid max-h-56 gap-0.5 overflow-y-auto">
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
      <div className="flex items-center gap-2">
        <Input
          value={name}
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => {
            if (e.key !== 'Enter') return
            e.preventDefault() // the dialog around is a form
            if (name.trim() && data) void make()
          }}
          placeholder={t('kok.proj.newFolder')}
          aria-label={t('kok.proj.newFolder')}
          maxLength={120}
          autoComplete="off"
        />
        <Button type="button" variant="outline" size="sm" disabled={!name.trim() || !data} onClick={() => void make()}>
          <FolderPlus /> {t('workspace.create')}
        </Button>
      </div>
      {fail && <p className="px-2 text-destructive">{fail}</p>}
    </div>
  )
}

// The sandbox of a conversation (Chat, on by default), above its message box: the files it made, to download before they
// go, when they go, and the way out ("Work on the computer": the conversation goes on in its project's folder).
import * as React from 'react'
import { useQuery } from '@tanstack/react-query'
import { Download, Monitor } from 'lucide-react'
import { useLang, useT } from '@/i18n'
import { api, errorMessage, seg } from '@/lib/api'
import { fmtBytes } from '@/lib/format'
import { qk } from '@/lib/queries/keys'
import type { Session } from '@/lib/types'
import { Button, Dialog, DialogContent, DialogDescription, DialogFooter, DialogTitle, toast } from '@/components/ui'
import { useMut } from '@/lib/queries/util'
import type { BoxFile } from './api'

const SHOWN = 4

export function BoxBar({ session }: { session: Session }) {
  const t = useT()
  const lang = useLang()
  const [all, setAll] = React.useState(false)
  const [leaving, setLeaving] = React.useState(false)
  const running = session.state === 'running' || !!session.queue
  const url = `/api/kokpit/box/${seg(session.id)}`
  const { data } = useQuery({ queryKey: ['kokpit', 'box', session.id, session.updated, running], queryFn: () => api.get<{ files: BoxFile[]; expires: number | null }>(url), placeholderData: (old) => old, retry: false })
  const leave = useMut((copy: boolean) => api.post<{ folder: string }>(`${url}/leave`, { copy }), { invalidate: [qk.sessions.all] })
  const files = data?.files || []
  const go = (copy: boolean) =>
    leave.mutate(copy, {
      onSuccess: (r) => (setLeaving(false), toast.success(t('work.box.left'), r.folder || undefined)),
      onError: (e) => toast.error(errorMessage(e)),
    })
  return (
    <div className="mx-3 mb-1.5 flex flex-wrap items-center gap-x-2 gap-y-1.5 rounded-lg border bg-card px-3 py-2 text-xs text-muted-foreground" data-testid="box-bar">
      {(all ? files : files.slice(0, SHOWN)).map((f) => (
        <Button key={f.path} size="sm" variant="outline" asChild>
          <a href={`${url}/files/${f.path.split('/').map(encodeURIComponent).join('/')}`} download title={f.path}>
            <Download /> <span className="max-w-40 truncate">{f.path}</span> <span className="text-muted-foreground">{fmtBytes(f.size)}</span>
          </a>
        </Button>
      ))}
      {files.length > SHOWN && !all && <Button size="sm" variant="ghost" onClick={() => setAll(true)}>+{files.length - SHOWN}</Button>}
      <span className="min-w-0 flex-1 basis-40">
        {files.length && data?.expires ? t('work.box.expires', { date: new Date(data.expires * 1000).toLocaleDateString(lang, { day: 'numeric', month: 'long' }) }) : t('work.box.note')}
      </span>
      <Button size="sm" variant="ghost" disabled={running} onClick={() => setLeaving(true)} data-testid="box-leave">
        <Monitor /> {t('work.box.leave')}
      </Button>
      <Dialog open={leaving} onOpenChange={setLeaving}>
        <DialogContent>
          <DialogTitle>{t('work.box.leave')}</DialogTitle>
          <DialogDescription>{t(files.length ? 'work.box.leaveFiles' : 'work.box.leaveDesc')}</DialogDescription>
          <DialogFooter>
            {files.length > 0 && <Button variant="outline" disabled={leave.isPending} onClick={() => go(false)}>{t('work.box.leaveWithout')}</Button>}
            <Button loading={leave.isPending} onClick={() => go(true)} data-testid="box-leave-go">{t(files.length ? 'work.box.leaveWith' : 'work.box.leave')}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}

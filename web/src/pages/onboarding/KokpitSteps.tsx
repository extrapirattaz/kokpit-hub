// The two first-run steps of Kokpit: the folder every computer keeps the same (kokpit_sync.shared_root), and KNO, the
// memory the models write to (signed with the model, the conversation, its mode and its goal).
import * as React from 'react'
import { Check, FolderOpen } from 'lucide-react'
import { useT } from '@/i18n'
import { errorMessage } from '@/lib/api'
import { Button, Input, Label, Skeleton } from '@/components/ui'
import { useKno, useKnoConnect, useSetShared, useShared } from '@/features/kokpit/api'
import { ask, newId, useAppFolders } from '@/features/kokpit/appBridge'
import { canSync, shareFolder } from '@/features/kokpit/FolderSync'

type Nav = { header: React.ReactNode; footer: (go: () => void | Promise<void>, busy: boolean, disabled?: boolean) => React.ReactNode }

export function ShareStep({ header, footer }: Nav) {
  const t = useT()
  const { data } = useShared()
  const save = useSetShared()
  const [path, setPath] = React.useState<string | null>(null)
  const [fail, setFail] = React.useState('')
  const [shared, setShared] = React.useState('')
  const { picked } = useAppFolders()
  const asked = React.useRef(false)
  React.useEffect(() => {
    if (data && path === null) setPath(data.path)
  }, [data, path])
  // the folder picked in the app's dialog becomes this computer's side of the shared folder
  React.useEffect(() => {
    if (!picked || !asked.current) return
    asked.current = false
    setFail('')
    shareFolder(picked).then(() => setShared(picked), (e) => setFail(errorMessage(e)))
  }, [picked])
  const go = async () => {
    setFail('')
    if (path && path.trim() !== data?.path) await save.mutateAsync(path.trim())
  }
  return (
    <>
      {header}
      {path === null ? (
        <Skeleton className="h-28 max-w-lg" />
      ) : (
        <div className="grid max-w-lg gap-5">
          <div className="grid gap-1.5">
            <Label htmlFor="onb-shared">{t('onb.share.server')}</Label>
            <Input id="onb-shared" value={path} onChange={(e) => setPath(e.target.value)} className="font-mono text-[13px]" autoComplete="off" />
            <p className="text-[13px] text-muted-foreground">{t('onb.share.serverHint')}</p>
          </div>
          {canSync() && (
            <div className="grid gap-2">
              <Label>{t('onb.share.pc')}</Label>
              {shared ? (
                <p className="flex items-center gap-2 text-sm text-success"><Check className="size-4" /> <span className="font-mono text-[13px]">{shared}</span></p>
              ) : (
                <Button variant="outline" className="justify-self-start" onClick={() => ((asked.current = true), ask({ op: 'pick', id: newId() }))}>
                  <FolderOpen /> {t('onb.share.pick')}
                </Button>
              )}
              <p className="text-[13px] text-muted-foreground">{t('onb.share.pcHint')}</p>
            </div>
          )}
          {(fail || save.error) && <p className="text-sm text-destructive">{fail || errorMessage(save.error)}</p>}
        </div>
      )}
      {footer(go, save.isPending, path === null || !path.trim())}
    </>
  )
}

export function KnoStep({ header, footer }: Nav) {
  const t = useT()
  const { data: kno, isLoading } = useKno()
  const connect = useKnoConnect()
  return (
    <>
      {header}
      {isLoading || !kno ? (
        <Skeleton className="h-28 max-w-lg" />
      ) : (
        <div className="grid max-w-lg gap-4 text-sm">
          <p className="text-muted-foreground">{t('onb.kno.what')}</p>
          {kno.connected ? (
            <p className="flex items-center gap-2 text-success"><Check className="size-4" /> {t('onb.kno.on', { vault: kno.vault })}</p>
          ) : kno.available ? (
            <Button className="justify-self-start" loading={connect.isPending} onClick={() => connect.mutate()} data-testid="onb-kno-connect">
              {t('onb.kno.connect')}
            </Button>
          ) : (
            <p className="text-muted-foreground">{t('onb.kno.none')}</p>
          )}
          {connect.error && <p className="text-destructive">{errorMessage(connect.error)}</p>}
        </div>
      )}
      {footer(() => undefined, false)}
    </>
  )
}

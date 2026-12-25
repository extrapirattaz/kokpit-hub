// Settings -> KNO: the shared memory of every AI and every harness. One button connects the vault of this server (made
// when there is none); without the program, the button opens its latest release instead.
import { Check, ExternalLink } from 'lucide-react'
import { useT } from '@/i18n'
import { errorMessage } from '@/lib/api'
import { useEngines } from '@/lib/queries/engines'
import { Button, Skeleton } from '@/components/ui'
import { useKno, useKnoConnect, useKnoDisconnect } from '@/features/kokpit/api'
import { SettingsCard, SectionStack } from './ui'

const RELEASE = 'https://github.com/extrapirattaz/kno/releases/latest'

export function KnoSection() {
  const t = useT()
  const { data: kno } = useKno()
  const { data } = useEngines()
  const connect = useKnoConnect()
  const disconnect = useKnoDisconnect()
  const usable = (data?.engines || []).filter((e) => e.status !== 'planned')
  const names = (mcp: boolean) => usable.filter((e) => !!e.mcp === mcp).map((e) => e.label).join(', ')
  const error = connect.error || disconnect.error
  if (!kno) return <Skeleton className="h-40" />
  return (
    <SectionStack>
      <SettingsCard title="KNO" description={t('kok.kno.what')}>
        <div className="grid gap-4 text-sm" data-testid="kno">
          {kno.connected ? (
            <>
              <p className="flex items-center gap-2 text-success"><Check className="size-4 shrink-0" /> <span className="min-w-0 break-words">{t('kok.kno.on', { vault: kno.vault })}</span></p>
              <p className="text-muted-foreground">{t('kok.kno.who', { mcp: names(true), cli: names(false) })}</p>
              <div className="grid justify-items-start gap-2">
                <Button variant="outline" loading={disconnect.isPending} onClick={() => disconnect.mutate()} data-testid="kno-off">{t('kok.kno.off')}</Button>
                <p className="text-xs text-muted-foreground">{t('kok.kno.offHint')}</p>
              </div>
            </>
          ) : kno.installed ? (
            <>
              <p className="text-muted-foreground">{kno.vault ? t('kok.proj.knoOff') : t('kok.kno.new')}</p>
              <Button className="justify-self-start" loading={connect.isPending} onClick={() => connect.mutate()} data-testid="kno-connect">{t('kok.kno.connect')}</Button>
            </>
          ) : (
            <>
              <p className="text-muted-foreground">{t('kok.kno.none')}</p>
              <Button className="justify-self-start" asChild>
                <a href={RELEASE} target="_blank" rel="noreferrer" data-testid="kno-get">{t('kok.kno.get')} <ExternalLink /></a>
              </Button>
            </>
          )}
          {error && <p className="text-destructive">{errorMessage(error)}</p>}
        </div>
      </SettingsCard>
    </SectionStack>
  )
}

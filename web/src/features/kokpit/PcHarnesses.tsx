// The harnesses of the owner's Windows computers, in Settings -> Engine and at the first start: this computer allowed in
// one click (the app asks in its own window), then each harness installed there.
import { Download, ShieldCheck } from 'lucide-react'
import { Badge, Button, Spinner } from '@/components/ui'
import { SettingRow } from '@/features/common'
import { useT } from '@/i18n'
import type { Device, Engine } from '@/lib/types'
import { ask, newId } from './appBridge'
import { inApp, useHere, useInstallOnPc, useLinkHere, usePcHarnesses, usePcs, useUnlinkHere } from './pc'

/** This computer: allowed or not, and with which rights the app runs. Nothing outside the Windows app. */
export function ThisPc() {
  const t = useT()
  const { data: here, isPending } = useHere()
  const link = useLinkHere()
  const unlink = useUnlinkHere()
  if (!inApp() || isPending) return null
  const admin = !!window.__KOKPIT_DEVICE__?.admin
  return (
    <div className="divide-y rounded-xl border px-4" data-testid="this-pc">
      <SettingRow label={t('kok.pc.allow')} description={t(here ? 'kok.pc.allowed' : 'kok.pc.allowDesc')}>
        {here ? (
          <Button size="sm" variant="outline" loading={unlink.isPending} onClick={() => unlink.mutate(here)}>{t('kok.pc.off')}</Button>
        ) : (
          <Button size="sm" loading={link.isPending} onClick={() => link.mutate()} data-testid="pc-allow">{t('kok.pc.on')}</Button>
        )}
      </SettingRow>
      {here && (
        <SettingRow label={t('kok.pc.rights')} description={t(admin ? 'kok.here.admin' : 'kok.here.notAdmin')}>
          <Button size="sm" variant="outline" onClick={() => ask({ op: admin ? 'normal' : 'elevate', id: newId() })}><ShieldCheck /> {t(admin ? 'kok.here.toNormal' : 'kok.here.toAdmin')}</Button>
        </SettingRow>
      )}
    </div>
  )
}

/** One harness on each computer allowed: its version there, or the button that installs it. Vibe has no Windows package
 * Kokpit can install (server/maxxing/devices/runs.py). */
export function OnPcs({ e }: { e: Engine }) {
  return usePcs().filter(() => e.id !== 'vibe').map((pc) => <OnPc key={pc.id} pc={pc} e={e} />)
}

function OnPc({ pc, e }: { pc: Device; e: Engine }) {
  const t = useT()
  const { data: found } = usePcHarnesses(pc.id)
  const install = useInstallOnPc(pc.id)
  const there = found?.[e.id]
  const old = !!there && !!e.pinned && there.version !== e.pinned      // (Claude Code there updates itself: no pin)
  return (
    <SettingRow label={t('kok.pc.row', { name: pc.name })} description={there ? t('kok.pc.version', { v: there.version }) : !pc.online ? t('kok.pc.offline', { name: pc.name }) : t('kok.pc.missing')}>
      {there && !old ? <Badge variant="success">{t('onb.ai.installed')}</Badge> : (
        <Button size="sm" variant="outline" disabled={!pc.online || !found || install.isPending} onClick={() => install.mutate(e.id)} data-testid={`pc-install-${e.id}`}>
          {install.isPending ? <Spinner /> : <Download />} {install.isPending ? t('engines.install.busy') : old ? t('engines.update.to', { v: String(e.pinned) }) : t('onb.ai.install')}
        </Button>
      )}
    </SettingRow>
  )
}

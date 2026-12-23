// Settings -> Voice -> Voice mode: the voice that talks with the user during a call, on this server (Kokpit Hub is 100 %
// local: the cloud voices of the server stay shut, providers.CLOUD_ACCOUNTS). The session always does the work.
import { Download } from 'lucide-react'
import { useLang, useT } from '@/i18n'
import { Button, Segmented, Select, Spinner } from '@/components/ui'
import { Callout, SettingRow } from '@/features/common'
import { useCallSettings, useCallStatus, useInstallLocalVoice, type CallStatus } from './call/api'
import { WakeSettings } from './WakeSettings'

const SPEEDS = [1, 1.15, 1.3, 1.45]
const SILENCES = [1200, 1800, 2500, 3500]

export function VoiceCallSettings() {
  const { data: st } = useCallStatus()
  if (!st) return <Spinner className="size-4" />
  return (
    <div className="grid gap-4">
      <LocalSettings st={st} />
      <WakeSettings st={st} />
    </div>
  )
}

function LocalSettings({ st }: { st: CallStatus }) {
  const t = useT()
  const save = useCallSettings()
  const install = useInstallLocalVoice()
  const lang = useLang()
  const s = st.settings
  const tts = st.local.tts
  const running = tts.install.state === 'running'
  return (
    <div className="grid gap-3">
      {st.local.reason === 'stt' && <Callout tone="warning" title={t('vmode.set.needStt')} />}
      {!tts.ready && (
        <Callout
          tone={tts.install.state === 'failed' ? 'error' : 'info'}
          title={t('vmode.set.needTts')}
          action={
            <Button size="sm" onClick={() => install.mutate(undefined)} loading={running || install.isPending}>
              <Download /> {t('vmode.set.install')}
            </Button>
          }
        >
          {tts.install.state === 'failed' ? tts.install.error : t('vmode.set.needTtsDesc')}
        </Callout>
      )}
      <div className="divide-y">
        <SettingRow label={t('vmode.set.talker')} description={t('vmode.set.talkerDesc')} htmlFor="vmode-talker">
          <Select
            id="vmode-talker"
            className="w-44"
            value={s.talker_model}
            onValueChange={(v) => save.mutate({ talker_model: v as 'haiku' | 'sonnet' })}
            options={[
              { value: 'haiku', label: t('vmode.set.haiku') },
              { value: 'sonnet', label: t('vmode.set.sonnet') },
            ]}
          />
        </SettingRow>
        <SettingRow label={t('vmode.set.silence')} description={t('vmode.set.silenceDesc')}>
          <Segmented
            size="sm"
            aria-label={t('vmode.set.silence')}
            value={String(SILENCES.reduce((a, b) => (Math.abs(b - s.silence_ms) < Math.abs(a - s.silence_ms) ? b : a)))}
            onChange={(v) => save.mutate({ silence_ms: Number(v) })}
            options={SILENCES.map((v) => ({ value: String(v), label: `${(v / 1000).toLocaleString(undefined, { maximumFractionDigits: 1 })} s` }))}
          />
        </SettingRow>
        <SettingRow label={t('vmode.set.voice')} description={t('vmode.set.localVoiceDesc')} htmlFor="vmode-lvoice">
          <Select
            id="vmode-lvoice"
            className="w-56"
            value={s.local_voice}
            onValueChange={(v) => {
              save.mutate({ local_voice: v })
              if (v !== 'auto' && !tts.voices.includes(v)) install.mutate([v])
            }}
            options={[
              { value: 'auto', label: t('vmode.set.auto') },
              // a voice to download waits for the installation under way to end (the server runs one at a time)
              ...tts.catalogue.map((v) => ({ value: v.id, label: `${v.name} (${v.lang.toUpperCase()})${tts.voices.includes(v.id) ? '' : ' ↓'}`, disabled: running && !tts.voices.includes(v.id) })),
            ]}
          />
          {running && <Spinner className="size-4" />}
        </SettingRow>
        {tts.no_voice.length > 0 && (
          <p className="py-3 text-sm text-muted-foreground" data-testid="vmode-no-voice">
            {t('vmode.set.noVoice', { langs: tts.no_voice.map((l) => new Intl.DisplayNames([lang], { type: 'language' }).of(l) || l).join(', ') })}
          </p>
        )}
        <SettingRow label={t('vmode.set.speed')} description={t('vmode.set.speedDesc')}>
          <Segmented
            size="sm"
            aria-label={t('vmode.set.speed')}
            value={String(SPEEDS.reduce((a, b) => (Math.abs(b - s.local_speed) < Math.abs(a - s.local_speed) ? b : a)))}
            onChange={(v) => save.mutate({ local_speed: Number(v) })}
            options={SPEEDS.map((v) => ({ value: String(v), label: t(`vmode.set.speed${String(v).replace('.', '')}` as 'vmode.set.speed1') }))}
          />
        </SettingRow>
      </div>
    </div>
  )
}

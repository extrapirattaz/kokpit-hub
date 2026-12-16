// The dictation language and local Whisper model, next to every mic button: the same server settings as Settings ->
// Voice, one tap away. Choosing a model the server does not have yet downloads it.
import { useT } from '@/i18n'
import { Popover, PopoverContent, PopoverTrigger, Select, Spinner } from '@/components/ui'
import { VOICE_LANGUAGES, useVoiceInstall, useVoiceSettings, type VoiceModel, type VoiceStatus } from './api'

export function VoiceOptions({ voice }: { voice: VoiceStatus }) {
  const t = useT()
  const save = useVoiceSettings()
  const install = useVoiceInstall()
  const { language, model, engine } = voice.settings
  const job = voice.install

  const pickModel = (v: string) => {
    const id = v as VoiceModel
    save.mutate({ model: id })
    if (!voice.local.models.find((m) => m.id === id)?.present) install.mutate(id)
  }

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          data-testid="voice-options"
          aria-label={t('voice.dictation')}
          className="h-8 shrink-0 rounded-md px-1.5 text-[11px] font-medium text-muted-foreground uppercase hover:bg-muted pointer-coarse:h-10 pointer-coarse:min-w-10"
        >
          {language}
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="grid w-64 gap-3 p-3">
        <div className="grid gap-1">
          <span className="text-xs text-muted-foreground">{t('voice.language')}</span>
          <Select
            value={language}
            onValueChange={(v) => save.mutate({ language: v })}
            aria-label={t('voice.language')}
            options={[...VOICE_LANGUAGES.map((l) => ({ value: l.id, label: l.label })), { value: 'auto', label: t('voice.languageAuto') }]}
          />
        </div>
        {engine === 'local' && (
          <div className="grid gap-1">
            <span className="text-xs text-muted-foreground">{t('voice.model')}</span>
            <Select
              value={model}
              onValueChange={pickModel}
              aria-label={t('voice.model')}
              options={voice.local.models.map((m) => ({ value: m.id, label: `${t(`voice.model.${m.id}` as 'voice.model.small')}${m.present ? '' : ` · ${m.size_mb} MB ↓`}` }))}
            />
            {job.state === 'running' && (
              <p className="flex items-center gap-2 text-xs text-muted-foreground">
                <Spinner className="size-3" /> {t('voice.downloading', { model: job.model || model })}
              </p>
            )}
            {job.state === 'error' && <p className="text-xs text-destructive">{job.error}</p>}
          </div>
        )}
      </PopoverContent>
    </Popover>
  )
}

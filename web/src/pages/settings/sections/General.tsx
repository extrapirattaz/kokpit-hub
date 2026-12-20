// Settings -> General: language and time zone, the app on this computer / phone, the guided tour and the tutorial.
// (Appearance has its own section since 2.0.0a132; the server address moved to System, the presentation mode to Security.)
import { useSaveSettings, useSettings } from '@/lib/queries'
import { useUI } from '@/stores/ui'
import { useT } from '@/i18n'
import type { Language } from '@/lib/types'
import { Skeleton, Switch, toast } from '@/components/ui'
import { RegionFields } from '@/features/general/RegionFields'
import { SettingRow } from '@/features/common'
import { SettingsCard, SectionStack } from './ui'

/** The automatic agent: the AI may write to you later by itself (a new version out, an error it found), through a
 *  reminder it schedules (`kokpit cron add`). Off: it only answers. */
function AutoAgentCard() {
  const t = useT()
  const { data: s } = useSettings()
  const save = useSaveSettings()
  return (
    <SettingsCard title={t('auto.title')} description={t('auto.desc')}>
      <SettingRow label={t('auto.label')} description={t('auto.hint')} htmlFor="auto-agent">
        <Switch id="auto-agent" checked={!!s?.auto_agent} disabled={!s} onCheckedChange={(v) => save.mutate({ auto_agent: v })} />
      </SettingRow>
    </SettingsCard>
  )
}

export function GeneralSection() {
  const t = useT()
  const { data: s } = useSettings()
  const save = useSaveSettings()
  const setLanguage = useUI((x) => x.setLanguage)
  return (
    <SectionStack>
      <SettingsCard title={t('settings.region')} description={t('settings.regionDesc')}>
        {!s ? (
          <Skeleton className="h-36" />
        ) : (
          <div className="max-w-lg">
            <RegionFields
              language={s.language}
              timezone={s.timezone}
              onLanguage={(l: Language) => {
                setLanguage(l)
                save.mutate({ language: l })
              }}
              onTimezone={(tz) => save.mutate({ timezone: tz }, { onSuccess: () => toast.success(t('common.saved')) })}
            />
          </div>
        )}
      </SettingsCard>
      <AutoAgentCard />
    </SectionStack>
  )
}

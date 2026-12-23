import { useT } from '@/i18n'
import { ClaudeDefaults } from '@/features/claude/ClaudeDefaults'
import { SettingsCard } from '@/pages/settings/sections/ui'

export function ClaudeSettings() {
  const t = useT()
  return (
    <SettingsCard title={t('engines.claude.settings')} description={t('engines.claude.settingsDesc')}>
      <ClaudeDefaults part="claude" />
    </SettingsCard>
  )
}

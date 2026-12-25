// Settings -> About: the version, the documentation, the repository and its licence.
import { Link } from 'react-router'
import { BookOpen, ExternalLink, GitBranch } from 'lucide-react'
import { useVersion } from '@/lib/queries'
import { useT } from '@/i18n'
import { Button, Skeleton } from '@/components/ui'
import { SettingsCard, SectionStack } from './ui'

const REPO_URL = 'https://github.com/extrapirattaz/kokpit-hub'
export const COMMUNITY_URL = REPO_URL

export function AboutSection() {
  const t = useT()
  const { data: v } = useVersion()
  return (
    <SectionStack>
      <SettingsCard title="Kokpit Hub" description={t('about.desc')}>
        <div className="grid gap-4">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            {v ? <span className="text-sm font-medium tabular-nums">{t('about.version', { version: v.version })}</span> : <Skeleton className="h-5 w-32" />}
            <Link to="/settings/updates" className="text-sm text-primary hover:underline pointer-coarse:inline-flex pointer-coarse:min-h-10 pointer-coarse:items-center">{t('about.checkUpdates')}</Link>
          </div>
          {/* the attribution the licence asks to keep (NOTICE.md, 1 and 2) */}
          <p className="text-sm text-muted-foreground" data-testid="about-origin">
            {t('about.origin', { v: v?.base_version || '' })}{' '}
            <a href="https://github.com/makushingu/harness-maxxing" target="_blank" rel="noreferrer" className="text-primary hover:underline">github.com/makushingu/harness-maxxing</a>
            {' · © 2026 Harness Maxxing - FEU and RomainPlus'}
          </p>
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" size="sm" asChild>
              <Link to="/docs"><BookOpen /> {t('nav.docs')}</Link>
            </Button>
            <Button variant="outline" size="sm" asChild>
              <a href={REPO_URL} target="_blank" rel="noreferrer"><GitBranch /> GitHub <ExternalLink /></a>
            </Button>
            <Button variant="outline" size="sm" asChild>
              <a href={`${REPO_URL}/blob/kokpit/LICENSE`} target="_blank" rel="noreferrer">{t('license.read')} <ExternalLink /></a>
            </Button>
          </div>
        </div>
      </SettingsCard>
    </SectionStack>
  )
}

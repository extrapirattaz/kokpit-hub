// What is being downloaded on the server (an engine, a model) and the app for the other computers and phones.
import { Link } from 'react-router'
import { MonitorDown } from 'lucide-react'
import { useT } from '@/i18n'
import { Button, Card } from '@/components/ui'
import { Section } from '@/components/shell/Page'
import { useFirst } from './api'

export function HomeDownloads() {
  const t = useT()
  const { data } = useFirst()
  const jobs = (data?.jobs || []).filter((j) => j.state !== 'done')
  return (
    <Section className="mb-6" title={t('kok.home.downloads')} description={t('kok.home.downloadsDesc')}
      actions={<Button size="sm" variant="outline" asChild><Link to="/settings/devices"><MonitorDown /> {t('kok.home.getApp')}</Link></Button>}>
      {jobs.length ? (
        <Card className="divide-y" data-testid="kok-downloads">
          {jobs.map((j) => {
            const pct = j.total ? Math.min(100, Math.round((j.done / j.total) * 100)) : 0
            return (
              <div key={j.id} className="grid gap-1.5 px-4 py-2.5 text-sm">
                <div className="flex justify-between gap-3">
                  <span className="truncate font-medium">{j.id}</span>
                  <span className={j.error ? 'text-destructive' : 'text-muted-foreground tabular-nums'}>{j.error || (j.total ? `${pct} %` : '…')}</span>
                </div>
                {!j.error && <div role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label={j.id} className="h-1.5 overflow-hidden rounded-full bg-muted"><div className="h-full rounded-full bg-primary" style={{ width: `${pct}%` }} /></div>}
              </div>
            )
          })}
        </Card>
      ) : <p className="text-sm text-muted-foreground">{t('kok.home.noDownloads')}</p>}
    </Section>
  )
}

// The SSH link at a glance, with its Connect / Disconnect button: on the home page, the overview and the SSH page.
import { Link } from 'react-router'
import { Plug, SquareTerminal, Unplug } from 'lucide-react'
import { useLang, useT } from '@/i18n'
import { Button, Card, StatusDot } from '@/components/ui'
import { cn } from '@/lib/utils'
import { canLink, useLink, useLinkAction } from './link'

export function ConnectionCard({ className, more }: { className?: string; /** The page with more about it. */ more?: string }) {
  const t = useT()
  const lang = useLang()
  const { data: link } = useLink()
  const act = useLinkAction(t)
  if (!canLink()) return <Card className={cn('p-4 text-sm text-muted-foreground', className)}>{t('kok.link.appOnly')}</Card>
  if (!link) return null
  const host = link.to || link.suggested
  const state = link.since
    ? t('kok.link.up', { time: new Date(link.since * 1000).toLocaleTimeString(lang, { hour: '2-digit', minute: '2-digit' }) })
    : !link.to ? t('kok.link.unset')
    : !link.wanted ? t('kok.link.off')
    : t(link.error ? 'kok.link.retry' : 'kok.link.trying')
  return (
    <Card className={cn('grid gap-3 p-4', className)} data-testid="kok-link">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <div className="grid min-w-0 flex-1 basis-56 gap-0.5">
          <span className="flex items-center gap-2 font-semibold">
            <StatusDot tone={link.since ? 'ok' : link.wanted ? 'warn' : 'idle'} />
            <span className="truncate">{t('kok.link.title', { host })}</span>
          </span>
          <span className="text-sm text-muted-foreground" role="status">{state}</span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {link.to && (link.wanted ? (
            <Button variant="outline" onClick={() => act.mutate({ do: 'disconnect' })} data-testid="kok-link-off"><Unplug /> {t('kok.link.disconnect')}</Button>
          ) : (
            <Button onClick={() => act.mutate({ do: 'connect' })} data-testid="kok-link-on"><Plug /> {t('kok.link.connect')}</Button>
          ))}
          {link.to && <Button variant="outline" onClick={() => act.mutate({ do: 'terminal' })}><SquareTerminal /> {t('kok.link.terminal')}</Button>}
          {more && <Button variant="ghost" asChild><Link to={link.to ? more : '/connection'}>{t(more === '/overview' && link.to ? 'kok.link.more' : 'kok.link.details')}</Link></Button>}
        </div>
      </div>
      {!link.since && link.error && <p className="text-sm break-words text-destructive">{link.error}</p>}
    </Card>
  )
}

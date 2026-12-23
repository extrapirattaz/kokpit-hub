// Connectors > Messaging: Telegram, Discord and WhatsApp, each connected with one key. The person pastes the key here, in
// this page: it goes to the server's vault and never through a model (an adviser only opens the right card, `?app=`).
// The setup itself is features/telegram and features/messaging; server: api/telegram.py, api/messaging.py.
import * as React from 'react'
import { useSearchParams } from 'react-router'
import { ChevronDown, MessageSquareLock } from 'lucide-react'
import { useT } from '@/i18n'
import { useMessaging, useTelegram } from '@/lib/queries'
import { cn } from '@/lib/utils'
import { Badge, Skeleton } from '@/components/ui'
import { Callout } from '@/features/common'
import { AppSetup, AppStatusBadge } from '@/features/messaging/AppSetup'
import { telegramStage, tokenRejected } from '@/features/telegram/TelegramSetup'
import { TelegramSection } from '@/pages/settings/sections/Telegram'

/** The apps offered, simplest first; the server knows others (Slack, Signal...), not shown. */
const APPS = ['telegram', 'discord', 'whatsapp'] as const

export function MessagingTab() {
  const t = useT()
  const { data, error } = useMessaging()
  const { data: tg } = useTelegram()
  const [params, setParams] = useSearchParams()
  const open = params.get('app') || ''
  const toggle = (app: string) => setParams({ tab: 'messaging', ...(app !== open && { app }) }, { replace: true })
  if (error && !data) return <Callout tone="error">{error.message}</Callout>
  if (!data || !tg) return <Skeleton className="h-64" />
  const tgState = tokenRejected(tg) || tg.poll_error ? 'error' : telegramStage(tg) === 'done' ? 'linked' : tg.configured ? 'setup' : 'off'
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-3">
      <p className="flex items-start gap-2 text-sm text-muted-foreground">
        <MessageSquareLock className="mt-0.5 size-4 shrink-0" /> {t('kok.msg.intro')}
      </p>
      {APPS.map((id) => {
        const app = data.apps.find((a) => a.id === id)
        if (id !== 'telegram' && !app) return null
        const badge = app ? <AppStatusBadge app={app} /> : <Badge variant={({ error: 'destructive', linked: 'success', setup: 'secondary', off: 'muted' } as const)[tgState]}>{t(`msg.status.${tgState}`)}</Badge>
        return (
          <Fold key={id} id={id} name={app?.name || 'Telegram'} about={t(`kok.msg.${id}`)} badge={badge} open={open === id} onToggle={() => toggle(id)}>
            {app ? <AppSetup app={app} full /> : <TelegramSection />}
          </Fold>
        )
      })}
    </div>
  )
}

function Fold({ id, name, about, badge, open, onToggle, children }: { id: string; name: string; about: string; badge: React.ReactNode; open: boolean; onToggle: () => void; children: React.ReactNode }) {
  const panel = `msg-app-${id}`
  return (
    <div className="rounded-xl border bg-card" data-testid={`messaging-${id}`}>
      <button type="button" className="flex w-full items-center gap-3 rounded-xl px-[var(--pad-card)] py-3.5 text-left hover:bg-accent pointer-coarse:min-h-12" aria-expanded={open} aria-controls={panel} onClick={onToggle}>
        <span className="min-w-0 flex-1">
          <span className="block text-[15px] font-semibold tracking-tight">{name}</span>
          <span className="block text-[13px] text-muted-foreground">{about}</span>
        </span>
        {badge}
        <ChevronDown className={cn('size-4 shrink-0 text-muted-foreground transition-transform', open && 'rotate-180')} />
      </button>
      {open && <div id={panel} className="mx-unfold border-t p-[var(--pad-card)]">{children}</div>}
    </div>
  )
}

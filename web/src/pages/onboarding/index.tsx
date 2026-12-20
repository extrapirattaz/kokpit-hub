// /welcome — first-run wizard. Resumable: the current step lives in ?step= and localStorage.
// Every step reuses the components of Settings (src/features/*).
import * as React from 'react'
import { store as lsStore } from '@/lib/utils'
import { useNavigate, useSearchParams } from 'react-router'
import { ArrowLeft, ArrowRight, Check } from 'lucide-react'
import { useCompleteOnboarding, useOnboarding, useProfile, useSaveProfile, useSaveSettings, useSettings } from '@/lib/queries'
import { browserTimezone } from '@/lib/timezones'
import { useUI } from '@/stores/ui'
import { cn } from '@/lib/utils'
import { useT, type TKey } from '@/i18n'
import type { Language, OnboardingState } from '@/lib/types'
import { Badge, Button, Input, Label, Skeleton, Switch, toast } from '@/components/ui'
import { useBootReady } from '@/lib/bootLoader'
import { LogoMark } from '@/components/shell/Logo'
import { useDocumentTitle } from '@/components/shell/Page'
import { RegionFields } from '@/features/general/RegionFields'
import { Callout, SettingRow } from '@/features/common'
import { usePermission } from '@/pages/settings/sections/Notifications'
import { useAbout, useSaveAbout, type About } from '@/features/kokpit/api'
import { KnoStep, ShareStep } from './KokpitSteps'

// Kokpit: the language, who you are (kept on this server), the folder shared by every computer, KNO, and done.
type StepId = 'language' | 'profile' | 'share' | 'kno' | 'done'
const STEPS: { id: StepId; label: TKey; optional?: boolean }[] = [
  { id: 'language', label: 'onb.step.language' },
  { id: 'profile', label: 'onb.step.profile', optional: true },
  { id: 'share', label: 'onb.step.share', optional: true },
  { id: 'kno', label: 'onb.step.kno', optional: true },
  { id: 'done', label: 'onb.step.done' },
]
const LS_KEY = 'mx-onboarding-step'
/** Set once the language step saved a time zone: a UTC chosen there is a choice, not the default to guess over. */
const LS_TZ = 'mx-onboarding-tz'

function stepDone(id: StepId, o: OnboardingState | undefined): boolean {
  if (!o) return false
  if (id === 'language') return true
  if (id === 'done') return o.completed
  return !!o.steps[id as keyof OnboardingState['steps']]
}

export default function OnboardingPage() {
  const t = useT()
  useBootReady()
  useDocumentTitle(t('onb.title'))
  const [params, setParams] = useSearchParams()
  const { data: onboarding } = useOnboarding()
  const fromUrl = params.get('step') as StepId | null
  const stored = lsStore.get(LS_KEY) as StepId | null
  const current: StepId = STEPS.some((s) => s.id === fromUrl) ? fromUrl! : STEPS.some((s) => s.id === stored) ? stored! : 'language'
  const idx = STEPS.findIndex((s) => s.id === current)
  const top = React.useRef<HTMLDivElement>(null)
  // The page scrolls inside this box, not the document: on a touch screen html and body never scroll (globals.css)
  const scroller = React.useRef<HTMLDivElement>(null)

  const go = React.useCallback(
    (id: StepId) => {
      lsStore.set(LS_KEY, id)
      setParams({ step: id })
      top.current?.focus({ preventScroll: true })
      scroller.current?.scrollTo({ top: 0 })
    },
    [setParams],
  )
  const next = () => go(STEPS[Math.min(idx + 1, STEPS.length - 1)].id)
  const back = () => go(STEPS[Math.max(idx - 1, 0)].id)

  return (
    <div ref={scroller} className="h-dvh overflow-y-auto overscroll-contain bg-background pt-[var(--safe-top)] pb-[var(--safe-bottom)]">
      <div aria-hidden className="pointer-events-none fixed inset-x-0 top-0 h-80 bg-[radial-gradient(50rem_20rem_at_30%_-20%,color-mix(in_oklch,var(--primary)_12%,transparent),transparent_70%)]" />
      <div className="relative mx-auto grid max-w-5xl gap-8 px-4 py-6 md:grid-cols-[220px_1fr] md:gap-12 md:px-8 md:py-12">
        {/* Stepper */}
        <aside className="md:sticky md:top-12 md:self-start">
          <div className="mb-6 flex items-center gap-2.5 md:mb-10">
            <LogoMark boot />
            <span className="text-[15px] font-semibold tracking-tight">Kokpit Hub</span>
          </div>
          {/* Mobile: compact progress */}
          <div className="md:hidden">
            <div className="mb-2 flex items-center justify-between text-[13px]">
              <span className="font-medium">{t(STEPS[idx].label)}</span>
              <span className="text-muted-foreground tabular-nums">{t('onb.stepOf', { n: idx + 1, total: STEPS.length })}</span>
            </div>
            <div className="grid gap-1" style={{ gridTemplateColumns: `repeat(${STEPS.length}, minmax(0, 1fr))` }}>
              {STEPS.map((s, i) => (
                <span key={s.id} className={cn('h-1 rounded-full', i <= idx ? 'bg-primary' : 'bg-muted')} />
              ))}
            </div>
          </div>
          {/* Desktop: vertical stepper */}
          <nav aria-label={t('onb.progress')} className="max-md:hidden">
            <ol className="grid gap-1">
              {STEPS.map((s, i) => {
                const done = s.id !== 'done' && (idx > i || stepDone(s.id, onboarding))   // passed, or saved on the server
                const active = i === idx
                return (
                  <li key={s.id}>
                    <button
                      type="button"
                      onClick={() => go(s.id)}
                      aria-current={active ? 'step' : undefined}
                      className={cn(
                        'group flex w-full items-center gap-3 rounded-md px-2 py-2 text-left text-sm outline-none transition-colors hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring',
                        active ? 'font-medium text-foreground' : 'text-muted-foreground',
                      )}
                    >
                      <span
                        className={cn(
                          'flex size-6 shrink-0 items-center justify-center rounded-full border text-xs font-semibold tabular-nums transition-colors',
                          active && 'border-primary bg-primary text-primary-foreground',
                          done && !active && 'border-success/40 bg-success/15 text-success',
                        )}
                      >
                        {done && !active ? <Check className="size-3.5" strokeWidth={3} /> : i + 1}
                      </span>
                      <span className="flex-1">{t(s.label)}</span>
                      {s.optional && <span className="text-[11px] text-muted-foreground">{t('onb.optional')}</span>}
                    </button>
                  </li>
                )
              })}
            </ol>
          </nav>
        </aside>

        {/* Step content */}
        <main ref={top} tabIndex={-1} className="min-w-0 outline-none" key={current}>
          <div className="animate-in">
            {current === 'language' && <LanguageStep onNext={next} />}
            {current === 'profile' && <ProfileStep onNext={next} onBack={back} />}
            {current === 'share' && (
              <ShareStep
                header={<StepHeader step="share" title={t('onb.share.title')} description={t('onb.share.desc')} />}
                footer={(go, busy, disabled) => <StepFooter onBack={back} onNext={() => void Promise.resolve(go()).then(next, () => undefined)} loading={busy} nextDisabled={disabled} onSkip={next} />}
              />
            )}
            {current === 'kno' && (
              <KnoStep
                header={<StepHeader step="kno" title={t('onb.kno.title')} description={t('onb.kno.desc')} />}
                footer={() => <StepFooter onBack={back} onNext={next} />}
              />
            )}
            {current === 'done' && <DoneStep onBack={back} onboarding={onboarding} />}
          </div>
        </main>
      </div>
    </div>
  )
}

function StepHeader({ step, title, description }: { step: StepId; title: string; description?: React.ReactNode }) {
  const t = useT()
  const s = STEPS.find((x) => x.id === step)!
  return (
    <div className="mb-8 grid gap-2">
      <div className="flex items-center gap-2 text-[13px] text-muted-foreground max-md:hidden">
        {t('onb.stepOf', { n: STEPS.indexOf(s) + 1, total: STEPS.length })}
        {s.optional && <Badge variant="muted">{t('onb.optional')}</Badge>}
      </div>
      <h1 className="text-2xl font-semibold tracking-tight text-balance md:text-[28px]">{title}</h1>
      {description && <p className="max-w-2xl text-[15px] text-muted-foreground">{description}</p>}
    </div>
  )
}

function StepFooter({ onBack, onNext, nextLabel, nextDisabled, loading, onSkip, skipLabel, busy }: { onBack?: () => void; onNext?: () => void; nextLabel?: string; nextDisabled?: boolean; loading?: boolean; onSkip?: () => void; skipLabel?: string; busy?: boolean }) {
  const t = useT()
  return (
    <div className="mt-10 flex flex-col-reverse gap-3 border-t pt-6 sm:flex-row sm:items-center">
      {onBack && (
        <Button variant="ghost" onClick={onBack} disabled={busy}>
          <ArrowLeft /> {t('common.back')}
        </Button>
      )}
      <div className="flex-1" />
      {onSkip && (
        <Button variant="outline" onClick={onSkip} disabled={busy}>
          {skipLabel || t('onb.skip')}
        </Button>
      )}
      {onNext && (
        <Button onClick={onNext} disabled={nextDisabled} loading={loading}>
          {nextLabel || t('common.continue')} <ArrowRight />
        </Button>
      )}
    </div>
  )
}

/** A step whose data could not be read (the server did not answer): say it, and try again. */
function StepLoadError({ onRetry }: { onRetry: () => void }) {
  const t = useT()
  return (
    <Callout
      tone="error"
      title={t('onb.loadFailed')}
      action={
        <Button size="sm" variant="outline" onClick={onRetry}>
          {t('common.retry')}
        </Button>
      }
    >
      {t('onb.loadFailedDesc')}
    </Callout>
  )
}

function LanguageStep({ onNext }: { onNext: () => void }) {
  const t = useT()
  const { data: settings, isError, refetch } = useSettings()
  const save = useSaveSettings()
  const language = useUI((s) => s.language)
  const setLanguage = useUI((s) => s.setLanguage)
  const [tz, setTz] = React.useState<string | null>(null)
  React.useEffect(() => {
    if (settings && tz === null) setTz(!settings.timezone || (settings.timezone === 'UTC' && !lsStore.get(LS_TZ)) ? browserTimezone() : settings.timezone)
  }, [settings, tz])
  return (
    <>
      <StepHeader step="language" title={t('onb.language.title')} description={t('onb.language.desc')} />
      {tz === null && isError ? (
        <StepLoadError onRetry={() => void refetch()} />
      ) : tz === null ? (
        <div className="grid gap-5">
          <Skeleton className="h-16 w-64" />
          <Skeleton className="h-16" />
        </div>
      ) : (
        <div className="max-w-lg">
          <RegionFields language={language} timezone={tz} onLanguage={(l: Language) => setLanguage(l)} onTimezone={setTz} />
        </div>
      )}
      <StepFooter
        loading={save.isPending}
        nextDisabled={tz === null}
        onNext={() =>
          save.mutate(
            { language, timezone: tz || 'UTC' },
            {
              onSuccess: () => {
                lsStore.set(LS_TZ, '1')
                onNext()
              },
            },
          )
        }
      />
    </>
  )
}

function ProfileStep({ onNext, onBack }: { onNext: () => void; onBack: () => void }) {
  const t = useT()
  const { data: profile } = useProfile()
  const { data: about } = useAbout()
  const saveProfile = useSaveProfile()
  const saveAbout = useSaveAbout()
  const [name, setName] = React.useState<string | null>(null)
  const [me, setMe] = React.useState<About | null>(null)
  React.useEffect(() => {
    if (profile && name === null) setName(profile.name)
  }, [profile, name])
  React.useEffect(() => {
    if (about && me === null) setMe(about)
  }, [about, me])
  const ready = profile && name !== null && me !== null
  const go = async () => {
    if (!ready) return
    if (name.trim() !== profile.name) await saveProfile.mutateAsync({ ...profile, name: name.trim().slice(0, 32) })
    await saveAbout.mutateAsync(me)
    onNext()
  }
  const field = (key: keyof About, label: string, type = 'text') => (
    <div className="grid gap-1.5">
      <Label htmlFor={`onb-${key}`}>{label}</Label>
      <Input id={`onb-${key}`} type={type} value={me?.[key] || ''} onChange={(e) => me && setMe({ ...me, [key]: e.target.value })} className="max-w-sm" autoComplete="off" />
    </div>
  )
  return (
    <>
      <StepHeader step="profile" title={t('onb.profile.title')} description={t('kok.about.desc')} />
      {!ready ? (
        <Skeleton className="h-40 max-w-lg" />
      ) : (
        <div className="grid max-w-lg gap-5">
          <div className="grid gap-1.5">
            <Label htmlFor="onb-pseudo">{t('profile.name')}</Label>
            <Input id="onb-pseudo" value={name} maxLength={32} placeholder={t('profile.namePlaceholder')} onChange={(e) => setName(e.target.value)} className="max-w-sm" />
          </div>
          {field('full_name', t('kok.about.fullName'))}
          {field('email', t('kok.about.email'), 'email')}
          {field('phone', t('kok.about.phone'), 'tel')}
        </div>
      )}
      <StepFooter onBack={onBack} onNext={go} loading={saveProfile.isPending || saveAbout.isPending} nextDisabled={!ready} />
    </>
  )
}

function DoneStep({ onBack, onboarding }: { onBack: () => void; onboarding: OnboardingState | undefined }) {
  const t = useT()
  const navigate = useNavigate()
  const complete = useCompleteOnboarding()
  const ui = useUI()
  const [perm, ask] = usePermission()
  const toggleDone = async (on: boolean) => {
    ui.setNotify({ notifyDone: on })
    if (on && perm !== 'granted' && (await ask()) === 'denied') toast.error(t('notify.blocked'), t('notify.blockedDesc'))
  }
  const rows: { label: TKey; text?: string; ok: boolean; optional?: boolean }[] = [{ label: 'onb.summary.password', ok: !!onboarding?.steps.password }]
  return (
    <>
      <StepHeader step="done" title={t('onb.done.title')} description={t('onb.done.desc')} />
      <div className="grid gap-8">
        <ul className="grid gap-2 rounded-xl border p-4 sm:grid-cols-2">
          {rows.map((r) => (
            <li key={r.label} className="flex items-center gap-2.5 text-sm">
              <span className={cn('flex size-5 items-center justify-center rounded-full', r.ok ? 'bg-success/15 text-success' : 'bg-muted text-muted-foreground')}>
                {r.ok ? <Check className="size-3.5" strokeWidth={3} /> : <span className="size-1.5 rounded-full bg-current" />}
              </span>
              <span className={cn(!r.ok && 'text-muted-foreground')}>{r.text ?? t(r.label)}</span>
              {!r.ok && <span className="text-xs text-muted-foreground">{r.optional ? t('onb.summary.skipped') : t('onb.summary.todo')}</span>}
            </li>
          ))}
        </ul>
        <div className="rounded-xl border p-4">
          <SettingRow label={t('onb.done.notify')} description={t('onb.done.notifyDesc')} htmlFor="onb-notify">
            <Switch id="onb-notify" checked={ui.notifyDone} onCheckedChange={toggleDone} />
          </SettingRow>
        </div>
      </div>
      <StepFooter
        onBack={onBack}
        loading={complete.isPending}
        nextLabel={t('onb.done.finish')}
        onNext={() =>
          complete.mutate(undefined, {
            onSuccess: () => {
              lsStore.remove(LS_KEY)
              navigate('/', { replace: true })
            },
          })
        }
      />
    </>
  )
}

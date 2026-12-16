// People (/people): who uses this server from their phone or computer (the member editions of the apps), with a
// nickname, a priority in the queue, allowed hours, minutes and tokens a day, the features and the models allowed,
// and their devices. Everything stays on this server (kokpit.db).
import * as React from 'react'
import { KeyRound, Pause, Play, Plus, Smartphone, Trash2, UsersRound } from 'lucide-react'
import { useLang, useT, type TKey } from '@/i18n'
import { Badge, Button, Card, Checkbox, EmptyState, Input, Select, Skeleton, confirm } from '@/components/ui'
import { Page } from '@/components/shell/Page'
import { fmtRelative } from '@/lib/format'
import { useAddMember, useNewCode, usePatchMember, usePauseAll, usePeople, useRemoveMember, useRevokeDevice, type Member, type PeopleOverview } from './api'

export default function PeoplePage() {
  const t = useT()
  const { data, isLoading } = usePeople()
  const pauseAll = usePauseAll()
  const add = useAddMember()
  const [name, setName] = React.useState('')
  return (
    <Page
      title={t('nav.people')}
      description={t('kok.people.desc')}
      actions={
        data && (
          <Button variant={data.paused_all ? 'default' : 'outline'} size="sm" onClick={() => pauseAll.mutate(!data.paused_all)} aria-pressed={data.paused_all}>
            {data.paused_all ? <Play /> : <Pause />}
            {data.paused_all ? t('kok.people.resumeAll') : t('kok.people.pauseAll')}
          </Button>
        )
      }
    >
      <form
        className="mb-6 flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          if (name.trim()) add.mutate(name.trim(), { onSuccess: () => setName('') })
        }}
      >
        <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={40} placeholder={t('kok.people.name')} aria-label={t('kok.people.name')} className="max-w-xs" />
        <Button type="submit" loading={add.isPending} disabled={!name.trim()}>
          <Plus />
          {t('kok.people.add')}
        </Button>
        <span className="text-sm text-muted-foreground">
          {t('kok.people.theirPage')} <code className="text-foreground">{location.origin}/kokpit/</code>
        </span>
      </form>
      {isLoading || !data ? (
        <Skeleton className="h-64" />
      ) : data.members.length === 0 ? (
        <EmptyState icon={UsersRound} title={t('kok.people.none')} description={t('kok.people.noneDesc')} />
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          {data.members.map((m) => (
            <Person key={m.id} m={m} data={data} />
          ))}
        </div>
      )}
    </Page>
  )
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-1.5">
      <div className="text-xs font-medium text-muted-foreground">{label}</div>
      <div className="flex flex-wrap items-center gap-2">{children}</div>
    </div>
  )
}

function Person({ m, data }: { m: Member; data: PeopleOverview }) {
  const t = useT()
  const lang = useLang()
  const patch = usePatchMember()
  const remove = useRemoveMember()
  const code = useNewCode()
  const revoke = useRevokeDevice()
  const [nick, setNick] = React.useState(m.name)
  const [start, end] = m.hours ? m.hours.split('-') : ['', '']
  const [from, setFrom] = React.useState(start)
  const [to, setTo] = React.useState(end)
  const [minutes, setMinutes] = React.useState(String(m.daily_minutes))
  const [tokens, setTokens] = React.useState(String(m.daily_tokens))
  const [shown, setShown] = React.useState('')
  const set = (changes: Partial<Member>) => patch.mutate({ id: m.id, ...changes })
  const all = m.models === null
  const names = [...new Set([...data.models, ...(m.models || [])])]
  const [doing, place] = (m.activity || '').split(' ')
  return (
    <Card className="grid gap-4 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <h2 className="truncate text-[15px] font-semibold">{m.name}</h2>
          {m.paused && <Badge variant="warning">{t('kok.people.paused')}</Badge>}
          {doing === 'writing' && <Badge variant="success">{t('kok.people.writing')}</Badge>}
          {doing === 'waiting' && <Badge variant="muted">{t('kok.people.waiting', { place })}</Badge>}
        </div>
        <div className="flex gap-2">
          <Button size="sm" variant="outline" onClick={() => set({ paused: !m.paused })} aria-pressed={m.paused}>
            {m.paused ? <Play /> : <Pause />}
            {m.paused ? t('kok.people.resume') : t('kok.people.pause')}
          </Button>
          <Button
            size="sm"
            variant="ghost"
            aria-label={t('kok.people.remove')}
            onClick={async () => {
              if (await confirm({ title: t('kok.people.remove'), description: t('kok.people.removeDesc'), destructive: true })) remove.mutate(m.id)
            }}
          >
            <Trash2 />
          </Button>
        </div>
      </div>

      <Row label={t('kok.people.nickname')}>
        <Input value={nick} onChange={(e) => setNick(e.target.value)} maxLength={40} className="max-w-56" aria-label={t('kok.people.nickname')} />
        <Button size="sm" variant="secondary" disabled={!nick.trim() || nick === m.name} onClick={() => set({ name: nick.trim() })}>
          {t('common.save')}
        </Button>
      </Row>

      <Row label={t('kok.people.priority')}>
        <Select
          value={String(m.priority)}
          onValueChange={(v) => set({ priority: Number(v) })}
          aria-label={t('kok.people.priority')}
          className="w-48"
          options={[1, 2, 3, 4, 5].map((n) => ({ value: String(n), label: n === 1 ? t('kok.people.first') : n === 5 ? t('kok.people.last') : String(n) }))}
        />
      </Row>

      <Row label={t('kok.people.hours')}>
        <Input type="time" value={from} onChange={(e) => setFrom(e.target.value)} className="w-32" aria-label={t('kok.people.from')} />
        <span className="text-sm text-muted-foreground">→</span>
        <Input type="time" value={to} onChange={(e) => setTo(e.target.value)} className="w-32" aria-label={t('kok.people.to')} />
        <Button size="sm" variant="secondary" disabled={!from || !to} onClick={() => set({ hours: `${from}-${to}` })}>
          {t('common.save')}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          onClick={() => {
            setFrom('')
            setTo('')
            set({ hours: '' })
          }}
        >
          {t('kok.people.anyTime')}
        </Button>
      </Row>

      <div className="grid gap-4 sm:grid-cols-2">
        <Row label={t('kok.people.minutes')}>
          <Input type="number" min={0} max={1440} step={15} value={minutes} onChange={(e) => setMinutes(e.target.value)} className="w-24" aria-label={t('kok.people.minutes')} />
          <Button size="sm" variant="secondary" onClick={() => set({ daily_minutes: Number(minutes) })}>
            {t('common.save')}
          </Button>
          <span className="text-xs text-muted-foreground">{t('kok.people.usedMin', { n: m.minutes_today })}</span>
        </Row>
        <Row label={t('kok.people.tokens')}>
          <Input type="number" min={0} step={1000} value={tokens} onChange={(e) => setTokens(e.target.value)} className="w-28" aria-label={t('kok.people.tokens')} />
          <Button size="sm" variant="secondary" onClick={() => set({ daily_tokens: Number(tokens) })}>
            {t('common.save')}
          </Button>
          <span className="text-xs text-muted-foreground">{t('kok.people.usedTok', { n: m.used_today })}</span>
        </Row>
      </div>

      <Row label={t('kok.people.features')}>
        {data.features.map((f) => {
          const on = m.features.includes(f)
          return (
            <Button key={f} size="sm" variant={on ? 'default' : 'outline'} aria-pressed={on} onClick={() => set({ features: on ? m.features.filter((x) => x !== f) : [...m.features, f] })}>
              {t(`kok.feature.${f}` as TKey)}
            </Button>
          )
        })}
      </Row>

      <Row label={t('kok.people.models')}>
        <div className="grid w-full gap-1.5">
          <label className="flex items-center gap-2 text-sm">
            <Checkbox checked={all} onCheckedChange={(v) => set({ models: v === true ? null : [] })} />
            {t('kok.people.allModels')}
          </label>
          {names.map((n) => {
            const added = data.added.includes(n)
            const on = all ? !added : (m.models || []).includes(n)
            return (
              <label key={n} className="flex items-center gap-2 text-sm text-muted-foreground">
                <Checkbox checked={on} disabled={all} onCheckedChange={(v) => set({ models: v === true ? [...(m.models || []), n] : (m.models || []).filter((x) => x !== n) })} />
                <span className="truncate">{n}</span>
              </label>
            )
          })}
          {data.models.length === 0 && <p className="text-xs text-muted-foreground">{t('kok.people.noModels')}</p>}
        </div>
      </Row>

      <Row label={t('kok.people.devices')}>
        <ul className="grid w-full gap-1">
          {m.devices.length === 0 && <li className="text-sm text-muted-foreground">{t('kok.people.noDevice')}</li>}
          {m.devices.map((d) => (
            <li key={d.id} className="flex items-center justify-between gap-2 text-sm">
              <span className="flex min-w-0 items-center gap-2">
                <Smartphone className="size-4 shrink-0 text-muted-foreground" />
                <span className="truncate">{d.name}</span>
                <span className="text-xs text-muted-foreground">{fmtRelative(d.seen, lang)}</span>
              </span>
              <Button size="sm" variant="ghost" onClick={() => revoke.mutate(d.id)}>
                {t('kok.people.revoke')}
              </Button>
            </li>
          ))}
        </ul>
        <Button size="sm" variant="outline" loading={code.isPending} onClick={() => code.mutate(m.id, { onSuccess: (r) => setShown(r.code) })}>
          <KeyRound />
          {t('kok.people.newCode')}
        </Button>
        {shown && (
          <span className="flex items-center gap-2 text-sm">
            <code className="rounded-md bg-muted px-2 py-1 text-base font-semibold tracking-widest">{shown}</code>
            <span className="text-xs text-muted-foreground">{t('kok.people.codeHelp')}</span>
          </span>
        )}
      </Row>
    </Card>
  )
}

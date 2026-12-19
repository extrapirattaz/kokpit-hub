// People (/people): who uses this server from their phone or computer (the member editions of the apps), with a
// nickname, a priority in the queue, allowed hours, minutes and tokens a day, the features and the models allowed,
// and their devices. Everything stays on this server (kokpit.db).
import * as React from 'react'
import { KeyRound, Pause, Play, Plus, ShieldCheck, Smartphone, Sparkles, Trash2, UsersRound } from 'lucide-react'
import { useLang, useT, type TKey } from '@/i18n'
import { Badge, Button, Card, Checkbox, EmptyState, Input, Select, Skeleton, Textarea, confirm } from '@/components/ui'
import { Page } from '@/components/shell/Page'
import { fmtRelative } from '@/lib/format'
import { useAddMember, useNewCode, usePatchMember, usePauseAll, usePeople, useRemoveAdviser, useRemoveMember, useRevokeDevice, useSaveAdviser, type Adviser, type Member, type MemberChanges, type PeopleOverview } from './api'

type Role = 'admin' | 'user'
const MIN_PW: Record<Role, number> = { admin: 12, user: 8 }

export default function PeoplePage() {
  const t = useT()
  const { data, isLoading } = usePeople()
  const pauseAll = usePauseAll()
  const add = useAddMember()
  const [name, setName] = React.useState('')
  const [password, setPassword] = React.useState('')
  const [role, setRole] = React.useState<Role>('user')
  const pwOk = role === 'admin' ? password.length >= MIN_PW.admin : !password || password.length >= MIN_PW.user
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
          if (name.trim() && pwOk)
            add.mutate({ name: name.trim(), password: password || undefined, role }, {
              onSuccess: () => {
                setName('')
                setPassword('')
              },
            })
        }}
      >
        <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={40} placeholder={t('kok.people.name')} aria-label={t('kok.people.name')} className="max-w-48" />
        <Input type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} maxLength={200}
          placeholder={t(role === 'admin' ? 'kok.people.passwordAdmin' : 'kok.people.passwordUser')} aria-label={t('kok.people.password')} className="max-w-56" />
        <Select value={role} onValueChange={(v) => setRole(v as Role)} aria-label={t('kok.people.role')} className="w-44"
          options={[{ value: 'user', label: t('kok.people.roleUser') }, { value: 'admin', label: t('kok.people.roleAdmin') }]} />
        <Button type="submit" loading={add.isPending} disabled={!name.trim() || !pwOk}>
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
      {data && <Advisers list={data.advisers} />}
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
  const [pw, setPw] = React.useState('')
  const set = (changes: MemberChanges) => patch.mutate({ id: m.id, ...changes })
  const all = m.models === null
  const names = [...new Set([...data.models, ...(m.models || [])])]
  const [doing, place] = (m.activity || '').split(' ')
  return (
    <Card className="grid gap-4 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <h2 className="truncate text-[15px] font-semibold">{m.name}</h2>
          {m.role === 'admin' && <Badge variant="outline"><ShieldCheck className="size-3" />{t('kok.people.roleAdmin')}</Badge>}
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

      <Row label={t('kok.people.account')}>
        <Select value={m.role} onValueChange={(v) => set({ role: v as Role })} aria-label={t('kok.people.role')} className="w-44"
          options={[{ value: 'user', label: t('kok.people.roleUser') }, { value: 'admin', label: t('kok.people.roleAdmin') }]} />
        <Input type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} maxLength={200} className="max-w-48"
          placeholder={t(m.has_password ? 'kok.people.newPassword' : 'kok.people.password')} aria-label={t('kok.people.password')} />
        <Button size="sm" variant="secondary" disabled={pw.length < MIN_PW[m.role]} onClick={() => patch.mutate({ id: m.id, password: pw }, { onSuccess: () => setPw('') })}>
          {t('common.save')}
        </Button>
        <span className="w-full text-xs text-muted-foreground">
          {m.role === 'admin' ? t('kok.people.adminHelp', { n: MIN_PW.admin }) : m.has_password ? t('kok.people.userHelp') : t('kok.people.codeOnly')}
        </span>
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

      <Subset label={t('kok.people.advisers')} all={t('kok.people.allAdvisers')} value={m.advisers}
        items={data.advisers.map((a) => ({ id: a.id, name: a.name }))} onChange={(v) => set({ advisers: v })} />

      <Subset label={t('kok.people.voiceModels')} all={t('kok.people.allVoice')} value={m.voice_models} empty={t('kok.people.noVoice')}
        items={data.voice_models.map((v) => ({ id: v, name: `Whisper ${v}` }))} onChange={(v) => set({ voice_models: v })} />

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

/** "All of them" or a ticked subset (advisers, dictation models): null means all, including the ones added later. */
function Subset({ label, all, value, items, empty, onChange }: {
  label: string; all: string; value: string[] | null; items: { id: string; name: string }[]; empty?: string; onChange: (v: string[] | null) => void
}) {
  const every = value === null
  return (
    <Row label={label}>
      <div className="grid w-full gap-1.5">
        <label className="flex items-center gap-2 text-sm">
          <Checkbox checked={every} onCheckedChange={(v) => onChange(v === true ? null : [])} />
          {all}
        </label>
        {items.map((it) => (
          <label key={it.id} className="flex items-center gap-2 text-sm text-muted-foreground">
            <Checkbox checked={every || (value || []).includes(it.id)} disabled={every}
              onCheckedChange={(v) => onChange(v === true ? [...(value || []), it.id] : (value || []).filter((x) => x !== it.id))} />
            <span className="truncate">{it.name}</span>
          </label>
        ))}
        {items.length === 0 && empty && <p className="text-xs text-muted-foreground">{empty}</p>}
      </div>
    </Row>
  )
}

/** The advisers everyone may ask (People -> each person chooses which): the built-in ones and the owner's own. */
function Advisers({ list }: { list: Adviser[] }) {
  const t = useT()
  const save = useSaveAdviser()
  const remove = useRemoveAdviser()
  const [editing, setEditing] = React.useState<{ id: string; name: string; prompt: string; isNew: boolean } | null>(null)
  const slug = (n: string) => n.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40)
  return (
    <section className="mt-8 grid gap-3" data-testid="kok-advisers">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="flex items-center gap-2 text-[15px] font-semibold"><Sparkles className="size-4" />{t('kok.advisers.title')}</h2>
          <p className="text-sm text-muted-foreground">{t('kok.advisers.desc')}</p>
        </div>
        <Button size="sm" variant="outline" onClick={() => setEditing({ id: '', name: '', prompt: '', isNew: true })}>
          <Plus />
          {t('kok.advisers.add')}
        </Button>
      </div>
      {editing && (
        <Card className="grid gap-3 p-4">
          <Input value={editing.name} maxLength={40} placeholder={t('kok.advisers.name')} aria-label={t('kok.advisers.name')}
            onChange={(e) => setEditing({ ...editing, name: e.target.value, id: editing.isNew ? slug(e.target.value) : editing.id })} />
          <Textarea value={editing.prompt} maxLength={4000} rows={4} placeholder={t('kok.advisers.prompt')} aria-label={t('kok.advisers.prompt')}
            onChange={(e) => setEditing({ ...editing, prompt: e.target.value })} />
          <div className="flex gap-2">
            <Button size="sm" loading={save.isPending} disabled={!editing.id || !editing.name.trim() || editing.prompt.trim().length < 10}
              onClick={() => save.mutate({ id: editing.id, name: editing.name.trim(), prompt: editing.prompt }, { onSuccess: () => setEditing(null) })}>
              {t('common.save')}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setEditing(null)}>{t('common.cancel')}</Button>
          </div>
        </Card>
      )}
      <div className="grid gap-2 md:grid-cols-2">
        {list.map((a) => (
          <Card key={a.id} className="flex items-start justify-between gap-3 p-3">
            <button type="button" className="min-w-0 text-left" onClick={() => setEditing({ id: a.id, name: a.name, prompt: a.prompt, isNew: false })}>
              <div className="flex items-center gap-2 text-sm font-medium">{a.name}{a.builtin && <Badge variant="muted">{t('kok.advisers.builtin')}</Badge>}</div>
              <p className="line-clamp-2 text-xs text-muted-foreground">{a.prompt}</p>
            </button>
            <Button size="sm" variant="ghost" aria-label={t('kok.advisers.remove')} title={t('kok.advisers.remove')}
              onClick={async () => {
                if (await confirm({ title: t('kok.advisers.remove'), description: t('kok.advisers.removeDesc'), destructive: true })) remove.mutate(a.id)
              }}>
              <Trash2 />
            </Button>
          </Card>
        ))}
      </div>
    </section>
  )
}

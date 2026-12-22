// The advisers (Advisers page, /advisers): the built-in ones and the owner's own. Each card says who may ask it:
// everyone, or the people ticked here (the same list as each person's card in People).
import * as React from 'react'
import { Bot, MessageCircle, Pencil, Plus, Sparkles, Trash2, UsersRound } from 'lucide-react'
import { useT, type TKey } from '@/i18n'
import { Badge, Button, Card, Checkbox, Input, Textarea, confirm } from '@/components/ui'
import { usePatchMember, usePeople, useRemoveAdviser, useSaveAdviser, type Adviser, type Member } from './api'

const slug = (n: string) =>
  n.normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40)

/** `null` (every adviser) stays null while it allows `id`; otherwise the explicit list, `id` added or taken out. */
export function allowAdviser(m: Member, id: string, on: boolean, all: string[]): string[] | null {
  const now = m.advisers ?? all
  if (on) return m.advisers === null ? null : [...new Set([...now, id])]
  return now.filter((x) => x !== id)
}

/** A built-in adviser's name in the page's language (the server keeps the English one). */
export function useAdviserName() {
  const t = useT()
  return (a: { id: string; name: string; builtin?: boolean }) => {
    const key = `kok.adviserName.${a.id}` as TKey
    const out = a.builtin !== false ? t(key) : ''
    return out && out !== key ? out : a.name
  }
}

/** `draft`: a new adviser another one filled in; the owner saves it. */
export function AdvisersManager({ onTalk, onAgent, draft }: { onTalk: (id: string) => void; onAgent: (a: Adviser) => void; draft?: { name: string; text: string } | null }) {
  const t = useT()
  const nameOf = useAdviserName()
  const { data } = usePeople()
  const save = useSaveAdviser()
  const remove = useRemoveAdviser()
  const patch = usePatchMember()
  const [editing, setEditing] = React.useState<{ id: string; name: string; prompt: string; isNew: boolean } | null>(() =>
    draft ? { id: slug(draft.name), name: draft.name, prompt: draft.text, isNew: true } : null)
  const list: Adviser[] = data?.advisers || []
  const people = (data?.members || []).filter((m) => m.role !== 'admin')     // administrators have every adviser
  const all = list.map((a) => a.id)
  const set = (m: Member, id: string, on: boolean) => patch.mutate({ id: m.id, advisers: allowAdviser(m, id, on, all) })
  return (
    <section className="grid gap-4" data-testid="kok-advisers">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="flex items-center gap-2 text-[15px] font-semibold"><Sparkles className="size-4" />{t('kok.advisers.title')}</h2>
          <p className="text-sm text-muted-foreground">{t('kok.advisers.desc')}</p>
        </div>
        <Button size="sm" onClick={() => setEditing({ id: '', name: '', prompt: '', isNew: true })}>
          <Plus />
          {t('kok.advisers.add')}
        </Button>
      </div>
      {editing && (
        <Card className="grid gap-3 p-4">
          <Input autoFocus value={editing.name} maxLength={40} placeholder={t('kok.advisers.name')} aria-label={t('kok.advisers.name')}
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
      <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,17rem),1fr))] gap-3">
        {list.map((a) => {
          const allowed = people.filter((m) => m.advisers === null || m.advisers.includes(a.id))
          return (
            <Card key={a.id} className="grid min-w-0 content-start gap-3 p-4" data-testid={`adviser-${a.id}`}>
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex items-center gap-2 text-sm font-semibold">{nameOf(a)}{a.builtin && <Badge variant="muted">{t('kok.advisers.builtin')}</Badge>}</div>
                  <p className="line-clamp-3 text-xs text-muted-foreground">{a.prompt}</p>
                </div>
                <div className="flex shrink-0 gap-1">
                  <Button size="icon-sm" variant="ghost" aria-label={t('kok.advisers.edit')} title={t('kok.advisers.edit')}
                    onClick={() => setEditing({ id: a.id, name: a.name, prompt: a.prompt, isNew: false })}>
                    <Pencil />
                  </Button>
                  <Button size="icon-sm" variant="ghost" aria-label={t('kok.advisers.remove')} title={t('kok.advisers.remove')}
                    onClick={async () => {
                      if (await confirm({ title: t('kok.advisers.remove'), description: t('kok.advisers.removeDesc'), destructive: true })) remove.mutate(a.id)
                    }}>
                    <Trash2 />
                  </Button>
                </div>
              </div>
              <div className="grid gap-1.5 rounded-lg bg-muted/50 p-2.5">
                <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 text-xs font-medium">
                  <span className="flex items-center gap-1.5 whitespace-nowrap"><UsersRound className="size-3.5" />{t('kok.advisers.who')}</span>
                  {people.length > 0 && (
                    <span className="flex gap-1">
                      <Button size="sm" variant="ghost" onClick={() => people.forEach((m) => set(m, a.id, true))}>{t('kok.advisers.everyone')}</Button>
                      <Button size="sm" variant="ghost" onClick={() => people.forEach((m) => set(m, a.id, false))}>{t('kok.advisers.nobody')}</Button>
                    </span>
                  )}
                </div>
                {people.length === 0 ? (
                  <p className="text-xs text-muted-foreground">{t('kok.advisers.onlyAdmins')}</p>
                ) : (
                  <div className="flex flex-wrap gap-x-4 gap-y-1">
                    {people.map((m) => (
                      <label key={m.id} className="flex items-center gap-2 text-sm">
                        <Checkbox checked={allowed.includes(m)} onCheckedChange={(v) => set(m, a.id, v === true)} />
                        {m.name}
                      </label>
                    ))}
                  </div>
                )}
              </div>
              <div className="flex flex-wrap gap-2">
                <Button size="sm" variant="outline" onClick={() => onTalk(a.id)}>
                  <MessageCircle />
                  {t('kok.advisers.talk')}
                </Button>
                <Button size="sm" variant="ghost" title={t('kok.advisers.agentTip')} onClick={() => onAgent(a)} data-testid={`adviser-agent-${a.id}`}>
                  <Bot />
                  {t('kok.advisers.agent')}
                </Button>
              </div>
            </Card>
          )
        })}
      </div>
    </section>
  )
}

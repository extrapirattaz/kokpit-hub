// Connectors > Skills: finding a skill in skills.sh, the directory of those on GitHub, and adding it for every harness. The
// window that adds one says whose it is; an adviser opens it too (`?tab=skills&add=<owner/repository/skill>`).
import * as React from 'react'
import { useSearchParams } from 'react-router'
import { ExternalLink, Plus, Search } from 'lucide-react'
import { useLang, useT } from '@/i18n'
import { errorMessage } from '@/lib/api'
import { fmtNumber } from '@/lib/format'
import { Badge, Button, Card, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, Input, Skeleton, toast } from '@/components/ui'
import { Section } from '@/components/shell/Page'
import { Callout } from '@/features/common'
import { useSkillFind, useSkillInstall } from './connectorsApi'

export function SkillSearch() {
  const t = useT()
  const lang = useLang()
  const [params, setParams] = useSearchParams()
  const asked = params.get('add') || ''
  const [q, setQ] = React.useState(asked.split('/').pop() || '')
  const [words, setWords] = React.useState(q)
  React.useEffect(() => {
    const id = window.setTimeout(() => setWords(q.trim()), 400)
    return () => window.clearTimeout(id)
  }, [q])
  const { data, error } = useSkillFind(words)
  const ask = (id: string) => setParams({ tab: 'skills', ...(id && { add: id }) }, { replace: true })
  return (
    <Section title={t('kok.skill.find')} description={t('kok.skill.findDesc')}>
      <div className="relative max-w-md">
        <Search className="absolute top-2.5 left-2.5 size-4 text-muted-foreground" />
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('kok.skill.placeholder')} aria-label={t('kok.skill.find')} className="pl-8" data-testid="skill-find" data-tour="skill-find" />
      </div>
      {error ? <Callout tone="error">{errorMessage(error)}</Callout> : words.length > 1 && !data ? <Skeleton className="h-24" /> : data && (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" data-testid="skill-results">
          {data.skills.map((s) => (
            <Card key={s.id} className="grid content-between gap-3 p-4">
              <div className="grid min-w-0 gap-1">
                <span className="flex min-w-0 items-center gap-2 text-sm font-semibold"><span className="truncate">{s.name}</span>{s.installed && <Badge variant="success">{t('kok.conn.on')}</Badge>}</span>
                <span className="truncate text-xs text-muted-foreground">{s.source} · {t('kok.skill.installs', { n: fmtNumber(s.installs, lang) })}</span>
              </div>
              {!s.installed && <Button size="sm" className="w-fit" onClick={() => ask(s.id)}><Plus /> {t('kok.conn.add')}</Button>}
            </Card>
          ))}
          {!data.skills.length && <p className="text-sm text-muted-foreground">{t('kok.reg.none')}</p>}
        </div>
      )}
      {asked && <AddSkill key={asked} id={asked} onClose={() => ask('')} />}
    </Section>
  )
}

function AddSkill({ id, onClose }: { id: string; onClose: () => void }) {
  const t = useT()
  const install = useSkillInstall()
  const [owner, repo] = id.split('/')
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-md" data-testid="skill-dialog">
        <DialogHeader>
          <DialogTitle>{id.split('/').pop()}</DialogTitle>
          <DialogDescription>{t('kok.skill.from', { source: `${owner}/${repo}` })}</DialogDescription>
        </DialogHeader>
        <Callout tone="warning">{t('kok.skill.trust')}</Callout>
        <DialogFooter>
          <Button variant="ghost" asChild><a href={`https://github.com/${encodeURIComponent(owner)}/${encodeURIComponent(repo || '')}`} target="_blank" rel="noreferrer"><ExternalLink /> GitHub</a></Button>
          <Button variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
          <Button loading={install.isPending} data-testid="skill-add"
            onClick={() => install.mutate(id, { onSuccess: (s) => { toast.success(t('kok.conn.added', { name: s.name }), t('kok.plug.ready')); onClose() } })}><Plus /> {t('kok.conn.add')}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

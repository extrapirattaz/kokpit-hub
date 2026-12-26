// Debug (/debug): what the local models are doing now, then what went wrong (conversations, scheduled tasks, harnesses,
// services, logs), in one page. "Copy the report" gives the whole of what is shown; the server hid the secrets already.
import * as React from 'react'
import { Link } from 'react-router'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Copy } from 'lucide-react'
import { useLang, useT, type TKey } from '@/i18n'
import { api } from '@/lib/api'
import { fmtRelative } from '@/lib/format'
import { copyText } from '@/lib/utils'
import { useSaveSettings } from '@/lib/queries'
import { Button, Card, EmptyState, Input, Select, Skeleton, StatusDot, toast } from '@/components/ui'
import { Sensitive } from '@/components/ui/sensitive'
import { Page, Section } from '@/components/shell/Page'

type Call = { key: string; at: number; model: string; status: number; ttft_ms: number | null; gen_ms: number; ms: number; in: number; out: number; stop: string }
type Turn = { id: string; title: string; model: string; harness: string; at: number; error: string }
type Job = { id: string; name: string; at: number; code: number | null; error: string }
type Line = { at: number; unit: string; level: string; text: string }
type Debug = {
  stats: boolean; running: Turn[]; failed: Turn[]; live: Call[]; refused: Call[]; jobs: Job[]
  harnesses: Record<string, string>; services: { key: string; name: string; up: boolean; state: string }[]; runner: string[]; lines: Line[]
}

const LIVE_MS = 2000
const TYPING_MS = 300
const PARTS = ['all', 'models', 'turns', 'jobs', 'harnesses', 'services', 'logs'] as const
const SINCE = ['1h', '24h', '7d'] as const
const LEVELS = ['error', 'warning', 'info'] as const
type Part = (typeof PARTS)[number]
type Row = { key: string; ok?: boolean; title: string; detail: string; at?: number; to?: string }

/** Tokens a second of a call, "" before its first words. */
const speed = (c: Call) => (c.gen_ms > 0 && c.out > 1 ? `${Math.round((c.out / c.gen_ms) * 1000)} tok/s` : '')
const callRow = (c: Call, ok: boolean): Row => ({
  key: `${c.key}-${c.at}`, ok, title: c.model || c.key, at: c.at,
  detail: [ok ? '' : `HTTP ${c.status}`, `${c.in} → ${c.out} tokens`, speed(c), c.ttft_ms ? `TTFT ${(c.ttft_ms / 1000).toFixed(1)} s` : `${(c.ms / 1000).toFixed(1)} s`].filter(Boolean).join(' · '),
})
const turnRow = (s: Turn, ok: boolean): Row => ({ key: s.id, ok, title: s.title || s.id, detail: [s.harness, s.model, s.error].filter(Boolean).join(' · '), at: s.at, to: `/sessions?session=${encodeURIComponent(s.id)}` })
const logText = (d: Debug) => [...d.runner, ...d.lines.map((l) => `${new Date(l.at * 1000).toISOString()} ${l.unit} ${l.level}: ${l.text}`)].join('\n')

export default function DebugPage() {
  const t = useT()
  const lang = useLang()
  const save = useSaveSettings()
  const [part, setPart] = React.useState<Part>('all')
  const [since, setSince] = React.useState<(typeof SINCE)[number]>('24h')
  const [level, setLevel] = React.useState<(typeof LEVELS)[number]>('warning')
  const [text, setText] = React.useState('')
  const [q, setQ] = React.useState('')
  React.useEffect(() => {
    const id = window.setTimeout(() => setQ(text.trim()), TYPING_MS)
    return () => window.clearTimeout(id)
  }, [text])
  const { data, error } = useQuery({
    queryKey: ['kokpit', 'debug', since, level, q], queryFn: () => api.get<Debug>('/api/kokpit/debug', { since, level, q }),
    refetchInterval: LIVE_MS, placeholderData: keepPreviousData,
  })
  const blocks: { part: Part; title: TKey; rows: Row[]; none: TKey }[] = !data ? [] : [
    { part: 'models', title: 'kok.debug.live', rows: [...data.live.map((c) => callRow(c, true)), ...data.running.map((s) => turnRow(s, true))], none: 'kok.debug.quiet' },
    { part: 'models', title: 'kok.debug.refused', rows: data.refused.map((c) => callRow(c, false)), none: 'kok.debug.none' },
    { part: 'turns', title: 'kok.debug.failed', rows: data.failed.map((s) => turnRow(s, false)), none: 'kok.debug.none' },
    { part: 'jobs', title: 'kok.debug.jobs', rows: data.jobs.map((j) => ({ key: `${j.id}-${j.at}`, ok: false, title: j.name, detail: [j.code === null ? '' : `code ${j.code}`, j.error].filter(Boolean).join(' · '), at: j.at })), none: 'kok.debug.none' },
    { part: 'harnesses', title: 'kok.debug.harnesses', rows: Object.entries(data.harnesses).map(([k, v]) => ({ key: k, ok: false, title: k, detail: v })), none: 'kok.debug.none' },
    { part: 'services', title: 'kok.debug.services', rows: data.services.map((s) => ({ key: s.key, ok: s.up, title: s.name, detail: s.state })), none: 'kok.debug.none' },
  ]
  const shown = blocks.filter((b) => part === 'all' || b.part === part)
  const logs = data && (part === 'all' || part === 'logs') ? logText(data) : null
  const copy = async () => {
    const report = [`Kokpit Hub · ${new Date().toISOString()} · ${since}`,
      ...shown.map((b) => [`## ${t(b.title)}`, ...(b.rows.length ? b.rows.map((r) => `- ${r.at ? `${new Date(r.at * 1000).toISOString()} ` : ''}${r.title}${r.ok === false ? ' [KO]' : ''}: ${r.detail}`) : ['-'])].join('\n')),
      ...(logs === null ? [] : [`## ${t('kok.debug.logs')}\n${logs || '-'}`])].join('\n\n')
    if (await copyText(report)) toast.success(t('kok.debug.copied'))
    else toast.error(t('kok.debug.notCopied'))
  }
  return (
    <Page title={t('nav.debug')} description={t('kok.debug.desc')} width="wide"
      actions={<Button size="sm" disabled={!data} onClick={() => void copy()} data-testid="debug-copy"><Copy /> {t('kok.debug.copy')}</Button>}>
      <div className="mb-6 flex flex-wrap gap-2">
        <Select value={part} onValueChange={(v) => setPart(v as Part)} options={PARTS.map((p) => ({ value: p, label: t(`kok.debug.part.${p}`) }))} className="h-8 w-44" aria-label={t('kok.debug.show')} data-testid="debug-part" />
        <Select value={since} onValueChange={(v) => setSince(v as typeof since)} options={SINCE.map((v) => ({ value: v, label: t(`kok.debug.since.${v}`) }))} className="h-8 w-44" aria-label={t('kok.debug.period')} />
        <Select value={level} onValueChange={(v) => setLevel(v as typeof level)} options={LEVELS.map((v) => ({ value: v, label: t(`kok.debug.level.${v}`) }))} className="h-8 w-44" aria-label={t('kok.debug.level')} />
        <Input value={text} onChange={(e) => setText(e.target.value)} placeholder={t('kok.debug.search')} aria-label={t('kok.debug.search')} maxLength={200} className="h-8 min-w-40 flex-1" />
      </div>
      {error && !data ? <EmptyState tone="error" title={t('kok.debug.unread')} /> : !data ? <Skeleton className="h-64" /> : (
        <div className="grid grid-cols-1 gap-8">
          {!data.stats && (part === 'all' || part === 'models') && (
            <Card className="flex-row flex-wrap items-center gap-3 p-4 text-sm">
              <span className="min-w-0 flex-1 basis-60 text-muted-foreground">{t('kok.debug.statsOff')}</span>
              <Button size="sm" variant="outline" loading={save.isPending} onClick={() => save.mutate({ stats_mode: true })}>{t('kok.debug.statsOn')}</Button>
            </Card>
          )}
          {shown.map((b) => (
            <Section key={b.title} title={t(b.title)}>
              {!b.rows.length ? <p className="text-sm text-muted-foreground">{t(b.none)}</p> : (
                <Card className="divide-y">{b.rows.map((r) => <DebugRow key={r.key} row={r} when={r.at ? fmtRelative(r.at, lang) : ''} />)}</Card>
              )}
            </Section>
          ))}
          {logs !== null && (
            <Section title={t('kok.debug.logs')}>
              <Sensitive block placeholder={<div className="h-80 rounded-lg bg-muted" />}>
                <pre tabIndex={0} aria-label={t('kok.debug.logs')} className="max-h-[32rem] overflow-auto rounded-lg border bg-fill-1 p-3 font-mono text-[12px] leading-relaxed whitespace-pre-wrap break-all" data-testid="debug-logs">{logs || t('kok.debug.none')}</pre>
              </Sensitive>
            </Section>
          )}
        </div>
      )}
    </Page>
  )
}

function DebugRow({ row, when }: { row: Row; when: string }) {
  const t = useT()
  const inside = (
    <>
      <StatusDot tone={row.ok ? 'ok' : 'error'} className="mt-1.5 shrink-0" label={t(row.ok ? 'kok.debug.ok' : 'kok.debug.ko')} />
      <span className="grid min-w-0 flex-1 gap-0.5">
        <span className="truncate font-medium">{row.title}</span>
        {row.detail && <span className="text-xs break-words text-muted-foreground">{row.detail}</span>}
      </span>
      {when && <span className="shrink-0 text-xs text-muted-foreground">{when}</span>}
    </>
  )
  const look = 'flex items-start gap-3 px-4 py-2.5 text-sm'
  return row.to ? <Link to={row.to} className={`${look} outline-none hover:bg-fill-1 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset`}>{inside}</Link> : <div className={look}>{inside}</div>
}

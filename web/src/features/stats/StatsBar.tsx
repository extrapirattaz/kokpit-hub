/* Stats mode (Settings -> Features, `stats_mode`): the figures of a local model under the conversation, live while it
   writes, then those of its last answer; "Details" opens everything known of each call. The server measures them
   (kokpit_stats.py) and is asked every second only while an answer is being written. */
import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Activity } from 'lucide-react'
import { api } from '@/lib/api'
import { useLang, useT, type TKey } from '@/i18n'
import { fmtNumber } from '@/lib/format'
import { useSettings } from '@/lib/queries'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui'
import { fmtMs, fmtTokens } from '@/pages/sessions/util'
import { contextOf, readSpeed, speed, summary, type Call, type Stats } from './figures'

const EVERY = 1000

/** `path`: of the session or the chat (`/api/sessions/<id>`). `since`: when its last message was sent (epoch seconds). */
export function StatsBar({ path, model, running, since }: { path: string; model?: string; running: boolean; since?: number | null }) {
  const { data: s } = useSettings()
  return s?.stats_mode ? <Bar path={path} model={model} running={running} since={since || 0} /> : null
}

function Bar({ path, model, running, since }: { path: string; model?: string; running: boolean; since: number }) {
  const t = useT()
  const lang = useLang()
  const qc = useQueryClient()
  const [open, setOpen] = React.useState(false)
  const key = React.useMemo(() => ['stats', path, model || ''], [path, model])
  const { data } = useQuery({
    queryKey: key,
    queryFn: () => api.get<Stats>(`${path}/stats`, model ? { model } : undefined),
    refetchInterval: (q) => (running || q.state.data?.live?.length ? EVERY : false),
    staleTime: 0,
  })
  // the last figures are written just after the answer ends
  React.useEffect(() => {
    if (running) return
    const id = setTimeout(() => void qc.invalidateQueries({ queryKey: key }), EVERY)
    return () => clearTimeout(id)
  }, [running, qc, key])
  if (!data?.on) return null
  const live = data.live.at(-1)
  const calls = [...data.calls, ...data.live]
  const now = summary(calls, since)
  const last = calls.at(-1)
  if (!last) return null
  const n = (v: number, digits = 0) => fmtNumber(v, lang, { maximumFractionDigits: digits })
  const rate = live ? speed(live) : now.speed
  const used = contextOf(last)
  const facts = [
    rate != null && t('meter.rate', { n: n(rate, rate < 10 ? 1 : 0) }),
    `${last.exact || !live ? '' : '~'}${t('meter.tokens', { n: n(now.out) })}`,
    now.first != null && t('meter.first', { time: fmtMs(now.first) }),
    used > 0 && (data.window ? t('meter.context', { used: fmtTokens(used), window: fmtTokens(data.window), pct: n((used / data.window) * 100) }) : t('meter.contextOnly', { used: fmtTokens(used) })),
    now.calls > 1 && t('meter.calls', { count: now.calls }),
    data.gpus.length > 0 && `GPU ${data.gpus.map((g) => n(g.busy)).join(' / ')} %`,
  ].filter(Boolean) as string[]
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        title={t('meter.open')}
        data-testid="stats-bar"
        className="flex min-h-7 w-full flex-wrap items-center gap-x-2 gap-y-0.5 rounded-md px-1 text-left text-[11px] text-muted-foreground tabular-nums outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring pointer-coarse:min-h-10"
      >
        <Activity className={live ? 'size-3.5 shrink-0 text-primary' : 'size-3.5 shrink-0'} aria-hidden />
        {facts.flatMap((f, i) => (i ? [<span key={`s${i}`} aria-hidden>·</span>, <span key={i}>{f}</span>] : [<span key={i} className="font-medium text-foreground">{f}</span>]))}
      </button>
      {open && <Details data={data} calls={calls} since={since} onClose={() => setOpen(false)} />}
    </>
  )
}

function Fact({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="grid gap-0.5 rounded-lg border bg-fill-1 px-2.5 py-1.5">
      <span className="text-[11px] text-muted-foreground">{label}</span>
      <span className="text-sm font-medium break-words tabular-nums">{value}</span>
    </div>
  )
}

const COLUMNS = ['at', 'speed', 'out', 'reasoning', 'in', 'cached', 'read', 'ttft', 'time', 'stop'] as const

function Details({ data, calls, since, onClose }: { data: Stats; calls: Call[]; since: number; onClose: () => void }) {
  const t = useT()
  const lang = useLang()
  const n = (v: number | null, digits = 0) => (v == null ? '–' : fmtNumber(v, lang, { maximumFractionDigits: digits }))
  const last = calls[calls.length - 1]
  const now = summary(calls, since)
  const used = contextOf(last)
  const total = data.total
  const cell = (c: Call): Record<(typeof COLUMNS)[number], string> => ({
    at: new Date(c.at * 1000).toLocaleTimeString(lang),
    speed: n(speed(c), 1),
    out: `${c.exact ? '' : '~'}${n(c.out)}`,
    reasoning: c.reasoning ? n(c.reasoning) : '–',
    in: n(c.in),
    cached: c.in ? fmtNumber(c.cached / c.in, lang, { style: 'percent', maximumFractionDigits: 0 }) : '–',
    read: n(readSpeed(c)),
    ttft: c.ttft_ms == null ? '–' : fmtMs(c.ttft_ms),
    time: fmtMs(c.ms),
    stop: c.end == null ? t('meter.writing') : c.status && c.status >= 400 ? String(c.status) : c.stop || '–',
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="md:max-w-4xl" data-testid="stats-details">
        <DialogHeader>
          <DialogTitle>{t('meter.title')}</DialogTitle>
          <DialogDescription>{t('meter.desc')}</DialogDescription>
        </DialogHeader>
        <div className="grid min-w-0 gap-4">
          <section className="grid gap-2">
            <h3 className="text-xs font-medium text-muted-foreground">{t('meter.answer')}</h3>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <Fact label={t('meter.col.speed')} value={n(now.speed, 1)} />
              <Fact label={t('meter.col.out')} value={n(now.out)} />
              <Fact label={t('meter.col.ttft')} value={now.first == null ? '–' : fmtMs(now.first)} />
              <Fact label={t('meter.modelTime')} value={fmtMs(now.ms)} />
              <Fact label={t('meter.model')} value={last.model || '–'} />
              <Fact label={t('meter.contextLabel')} value={data.window ? `${n(used)} / ${n(data.window)}` : n(used)} />
              <Fact label={t('meter.asked')} value={t('meter.askedValue', { messages: last.messages, tools: last.tools })} />
              <Fact label={t('meter.limits')} value={`${last.max_tokens ? n(last.max_tokens) : '–'} · ${last.temperature ?? '–'}`} />
            </div>
          </section>
          {data.gpus.length > 0 && (
            <section className="grid gap-2 sm:grid-cols-2">
              {data.gpus.map((g, i) => (
                <Fact key={i} label={g.name} value={[`${n(g.busy)} %`, `${n(g.used_mb / 1024, 1)} / ${n(g.total_mb / 1024, 1)} GB`, g.celsius != null && `${g.celsius} °C`, g.watts != null && `${g.watts} W`].filter(Boolean).join(' · ')} />
              ))}
            </section>
          )}
          <section className="grid min-w-0 gap-2">
            <h3 className="text-xs font-medium text-muted-foreground">{t('meter.list')}</h3>
            <div className="max-h-[40vh] overflow-auto rounded-lg border" tabIndex={0}>
              <table className="w-full text-right text-xs whitespace-nowrap tabular-nums">
                <thead className="sticky top-0 bg-popover text-muted-foreground">
                  <tr>{COLUMNS.map((c) => <th key={c} scope="col" className="px-2.5 py-1.5 font-medium first:text-left">{t(`meter.col.${c}` as TKey)}</th>)}</tr>
                </thead>
                <tbody className="divide-y">
                  {[...calls].reverse().map((c) => {
                    const row = cell(c)
                    return <tr key={c.at} title={c.model}>{COLUMNS.map((k) => <td key={k} className="px-2.5 py-1.5 first:text-left">{row[k]}</td>)}</tr>
                  })}
                </tbody>
              </table>
            </div>
            {!!total.calls && (
              <p className="text-xs text-muted-foreground tabular-nums">
                {t('meter.total', { calls: n(total.calls), out: n(total.out || 0), in: n(total.in || 0), time: fmtMs(total.ms || 0) })}
              </p>
            )}
          </section>
        </div>
      </DialogContent>
    </Dialog>
  )
}

// Mixte (/mixte): a plan across several models. Each step has its model and says which steps it waits for; the
// graph shows the waves (steps of a wave run together with Ultra). Saved as presets; run as a session of a project.
import * as React from 'react'
import { useNavigate } from 'react-router'
import { useQueryClient } from '@tanstack/react-query'
import { Play, Plus, Save, Sparkles, Trash2 } from 'lucide-react'
import { useT, type TFn } from '@/i18n'
import { errorMessage } from '@/lib/api'
import { useChatModels, useWorkspace } from '@/lib/queries'
import { Button, Card, Checkbox, Input, Select, Textarea, confirm, toast } from '@/components/ui'
import { Page } from '@/components/shell/Page'
import { mixteApi, mixteKey, useMixte, type Plan, type PlanNode } from './api'

const BOX_W = 176
const BOX_H = 50
const GAP_X = 56
const GAP_Y = 18

/** The plan shown first: local models when the server has some (the review by another model than the work). */
function starter(t: TFn, models: string[] = []): Plan {
  const local = models.filter((m) => !/rerank|embed|ocr/i.test(m))   // they cannot write nor review
  const [a, b] = local.length ? [local[0], local[1] ?? local[0]] : ['ollama/qwen3:8b', 'ollama/gpt-oss:20b']
  return {
    name: t('kok.mixte.newPlan'),
    ultra: false,
    nodes: [
      { id: 's1', title: t('kok.mixte.analysis'), model: a, kind: 'session', brief: '', readonly: true, review: false, after: [] },
      { id: 's2', title: t('kok.mixte.build'), model: a, kind: 'session', brief: '', readonly: false, review: false, after: ['s1'] },
      { id: 's3', title: t('kok.mixte.review'), model: b, kind: 'session', brief: '', readonly: true, review: true, after: ['s2'] },
    ],
  }
}

export default function MixtePage() {
  const t = useT()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const { data } = useMixte()
  const { data: chatModels } = useChatModels()
  const models = React.useMemo(() => (chatModels?.models || []).filter((m) => !m.missing).map((m) => m.id), [chatModels])
  const { data: ws } = useWorkspace()
  const [plan, setRaw] = React.useState<Plan>(() => starter(t))
  const [touched, setTouched] = React.useState(false)
  const setPlan: typeof setRaw = (v) => {
    setTouched(true)
    setRaw(v)
  }
  // the local models arrive after the first paint: the untouched starter plan takes them
  React.useEffect(() => {
    if (!touched && models.length) setRaw(starter(t, models))
  }, [models, touched, t])
  const [preset, setPreset] = React.useState('')
  const [project, setProject] = React.useState('')
  const [checked, setChecked] = React.useState<{ graph: Plan; waves: string[][] } | null>(null)
  const [note, setNote] = React.useState('')
  const [task, setTask] = React.useState('')
  const [drafting, setDrafting] = React.useState(false)
  const projects = (ws?.projects || []).map((p) => p.name)
  const target = projects.includes(project) ? project : projects[0] || ''

  React.useEffect(() => {
    let stale = false                          // an answer for a plan changed since is dropped
    const timer = setTimeout(() => {
      mixteApi.check(plan).then(
        (r) => {
          if (stale) return
          setChecked(r)
          setNote('')
        },
        (e) => {
          if (stale) return
          setChecked(null)
          setNote(errorMessage(e))
        },
      )
    }, 300)
    return () => {
      stale = true
      clearTimeout(timer)
    }
  }, [plan])

  const edit = (id: string, changes: Partial<PlanNode>) => setPlan((p) => ({ ...p, nodes: p.nodes.map((n) => (n.id === id ? { ...n, ...changes } : n)) }))
  const freeId = () => {
    for (let i = 1; ; i++) if (!plan.nodes.some((n) => n.id === `s${i}`)) return `s${i}`
  }
  const act = async (fn: () => Promise<void>) => {
    try {
      await fn()
    } catch (e) {
      toast.error(errorMessage(e))
    }
  }

  return (
    <Page
      title={t('nav.mixte')}
      description={t('kok.mixte.desc')}
      width="wide"
      actions={
        <>
          <Select
            value={preset}
            onValueChange={(id) =>
              act(async () => {
                const found = await mixteApi.get(id)
                setPreset(found.id)
                setPlan(found.graph)
              })
            }
            placeholder={t('kok.mixte.presets')}
            aria-label={t('kok.mixte.presets')}
            className="h-8 w-48 max-md:w-40"
            options={(data?.presets || []).map((p) => ({ value: p.id, label: p.name }))}
          />
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              setPlan(starter(t, models))
              setPreset('')
            }}
          >
            <Plus />
            <span className="max-md:sr-only">{t('kok.mixte.newPlan')}</span>
          </Button>
        </>
      }
    >
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <div className="grid content-start gap-4">
          <Card className="grid gap-2 p-4">
            <span className="text-sm font-medium">{t('kok.mixte.agent')}</span>
            <span className="text-xs text-muted-foreground">{t('kok.mixte.agentDesc')}</span>
            <Textarea value={task} onChange={(e) => setTask(e.target.value)} rows={3} maxLength={4000} aria-label={t('kok.mixte.agent')} />
            <Button
              size="sm"
              className="justify-self-start"
              disabled={!task.trim() || drafting}
              onClick={() =>
                act(async () => {
                  setDrafting(true)
                  try {
                    const r = await mixteApi.draft(task)
                    setPlan(r.graph)
                    setPreset('')
                    toast.success(t('kok.mixte.agentDone', { model: r.planner }))
                  } finally {
                    setDrafting(false)
                  }
                })
              }
            >
              <Sparkles />
              {t('kok.mixte.agentGo')}
            </Button>
          </Card>
          <div className="flex flex-wrap items-center gap-3">
            <Input value={plan.name} onChange={(e) => setPlan({ ...plan, name: e.target.value })} maxLength={90} className="max-w-xs" aria-label={t('kok.mixte.planName')} />
            <label className="flex items-center gap-2 text-sm">
              <Checkbox checked={plan.ultra} onCheckedChange={(v) => setPlan({ ...plan, ultra: v === true })} />
              {t('kok.mixte.ultra')}
            </label>
          </div>
          {plan.nodes.map((n) => (
            <Card key={n.id} className="grid gap-3 p-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">{n.id}</span>
                <Input value={n.title} onChange={(e) => edit(n.id, { title: e.target.value })} maxLength={80} placeholder={t('kok.mixte.step')} className="h-8 w-44" aria-label={t('kok.mixte.step')} />
                <Input value={n.model} list="mixte-models" onChange={(e) => edit(n.id, { model: e.target.value })} maxLength={120} placeholder={t('kok.mixte.model')} className="h-8 w-48" aria-label={t('kok.mixte.model')} />
                <Select
                  value={n.kind}
                  onValueChange={(v) => edit(n.id, { kind: v as PlanNode['kind'] })}
                  aria-label={t('kok.mixte.kind')}
                  className="h-8 w-40"
                  options={[
                    { value: 'session', label: t('kok.mixte.session') },
                    { value: 'local', label: t('kok.mixte.local') },
                  ]}
                />
                <label className="flex items-center gap-1.5 text-xs">
                  <Checkbox checked={n.readonly} onCheckedChange={(v) => edit(n.id, { readonly: v === true })} />
                  {t('kok.mixte.readonly')}
                </label>
                <label className="flex items-center gap-1.5 text-xs">
                  <Checkbox checked={n.review} onCheckedChange={(v) => edit(n.id, { review: v === true })} />
                  {t('kok.mixte.reviewFlag')}
                </label>
                <Button
                  size="icon-sm"
                  variant="ghost"
                  aria-label={t('kok.mixte.removeStep')}
                  disabled={plan.nodes.length < 2}
                  onClick={() => setPlan((p) => ({ ...p, nodes: p.nodes.filter((o) => o.id !== n.id).map((o) => ({ ...o, after: o.after.filter((x) => x !== n.id) })) }))}
                >
                  <Trash2 />
                </Button>
              </div>
              <Textarea value={n.brief} onChange={(e) => edit(n.id, { brief: e.target.value })} maxLength={2000} minRows={2} placeholder={t('kok.mixte.brief')} aria-label={t('kok.mixte.brief')} />
              {plan.nodes.length > 1 && (
                <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
                  {t('kok.mixte.after')}
                  {plan.nodes
                    .filter((o) => o.id !== n.id)
                    .map((o) => (
                      <label key={o.id} className="flex items-center gap-1.5">
                        <Checkbox checked={n.after.includes(o.id)} onCheckedChange={(v) => edit(n.id, { after: v === true ? [...n.after, o.id] : n.after.filter((x) => x !== o.id) })} />
                        {o.id} {o.title}
                      </label>
                    ))}
                </div>
              )}
            </Card>
          ))}
          <Button
            variant="outline"
            className="justify-self-start"
            onClick={() => {
              const last = plan.nodes[plan.nodes.length - 1]
              setPlan({ ...plan, nodes: [...plan.nodes, { id: freeId(), title: '', model: '', kind: 'session', brief: '', readonly: false, review: false, after: last ? [last.id] : [] }] })
            }}
          >
            <Plus />
            {t('kok.mixte.addStep')}
          </Button>
          <datalist id="mixte-models">
            {models.map((m) => (
              <option key={m} value={m} />
            ))}
          </datalist>
        </div>

        <div className="grid content-start gap-4">
          <Card className="overflow-x-auto p-4">{checked ? <Graph plan={checked.graph} waves={checked.waves} t={t} /> : <p className="text-sm text-destructive">{note}</p>}</Card>
          {checked && <p className="text-sm text-muted-foreground">{checked.waves.map((w, i) => `${t('kok.mixte.wave')} ${i + 1} : ${w.join(' + ')}`).join('  →  ')}</p>}
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              onClick={() =>
                act(async () => {
                  let res = await mixteApi.save(plan)
                  if (res.conflict) {
                    if (!(await confirm({ title: t('kok.mixte.replace') }))) return
                    res = await mixteApi.save(plan, true)
                  }
                  setPreset(res.id)
                  await qc.invalidateQueries({ queryKey: mixteKey })
                  toast.success(t('kok.mixte.saved'))
                })
              }
            >
              <Save />
              {t('kok.mixte.save')}
            </Button>
            {preset && (
              <Button
                variant="ghost"
                onClick={() =>
                  act(async () => {
                    if (!(await confirm({ title: t('kok.mixte.deletePreset'), destructive: true }))) return
                    await mixteApi.remove(preset)
                    setPreset('')
                    await qc.invalidateQueries({ queryKey: mixteKey })
                  })
                }
              >
                <Trash2 />
                {t('kok.mixte.deletePreset')}
              </Button>
            )}
            <div className="flex-1" />
            <Select value={target} onValueChange={setProject} aria-label={t('kok.mixte.project')} placeholder={t('kok.mixte.project')} className="h-9 w-48" options={projects.map((p) => ({ value: p, label: p }))} />
            <Button
              disabled={!checked || !target}
              onClick={() =>
                act(async () => {
                  if (!(await confirm({ title: t('kok.mixte.run'), description: t('kok.mixte.runDesc') }))) return
                  const res = await mixteApi.run(plan, `${target}/main`)
                  navigate(`/sessions/${encodeURIComponent(res.session)}`)
                })
              }
            >
              <Play />
              {t('kok.mixte.run')}
            </Button>
          </div>
        </div>
      </div>
    </Page>
  )
}

function Graph({ plan, waves, t }: { plan: Plan; waves: string[][]; t: TFn }) {
  const where: Record<string, { x: number; y: number }> = {}
  waves.forEach((wave, x) => wave.forEach((id, y) => (where[id] = { x: 8 + x * (BOX_W + GAP_X), y: 8 + y * (BOX_H + GAP_Y) })))
  const width = 16 + waves.length * (BOX_W + GAP_X) - GAP_X
  const height = 16 + Math.max(1, ...waves.map((w) => w.length)) * (BOX_H + GAP_Y) - GAP_Y
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={waves.map((w, i) => `${t('kok.mixte.wave')} ${i + 1}: ${w.join(', ')}`).join('. ')}>
      {plan.nodes.flatMap((n) =>
        n.after
          .filter((a) => where[a] && where[n.id])
          .map((a) => {
            const s = where[a]
            const e = where[n.id]
            const mid = (s.x + BOX_W + e.x) / 2
            return <path key={`${a}-${n.id}`} d={`M${s.x + BOX_W} ${s.y + BOX_H / 2} C${mid} ${s.y + BOX_H / 2} ${mid} ${e.y + BOX_H / 2} ${e.x} ${e.y + BOX_H / 2}`} className="fill-none stroke-primary/70" strokeWidth={1.5} />
          }),
      )}
      {plan.nodes.map((n) => {
        const p = where[n.id]
        if (!p) return null
        return (
          <g key={n.id}>
            <rect x={p.x} y={p.y} width={BOX_W} height={BOX_H} rx={8} className={n.review ? 'fill-primary/15 stroke-primary' : 'fill-card stroke-border'} strokeWidth={1.2} strokeDasharray={n.readonly ? '4 3' : undefined} />
            <text x={p.x + 10} y={p.y + 20} className="fill-foreground text-[12px] font-semibold">
              {`${n.id} · ${n.title}`.slice(0, 26)}
            </text>
            <text x={p.x + 10} y={p.y + 38} className="fill-muted-foreground text-[11px]">
              {`${n.model} · ${t(n.kind === 'local' ? 'kok.mixte.local' : 'kok.mixte.session')}`.slice(0, 30)}
            </text>
          </g>
        )
      })}
    </svg>
  )
}

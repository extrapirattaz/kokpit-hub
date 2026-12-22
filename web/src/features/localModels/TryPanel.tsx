// "Talk to it" (Local models, under each kind of model): a quick try of one model. The talk stays in this page's memory
// and closing the page forgets it; Download keeps an image, a video or a sound. In Project mode every image, video and
// sound is also written in the project (`Créations`). Text, vision, image, voice and dictation go through the local
// models' own address (api/local_models.py, with the owner's default key); the image and video models of ComfyUI
// through api/kokpit_try.py.
import * as React from 'react'
import { Download, Eraser, Mic, Send, Square } from 'lucide-react'
import { useT } from '@/i18n'
import { api, errorMessage } from '@/lib/api'
import type { LocalModel } from '@/lib/types'
import { Button, Card, Input, Select, Spinner, Textarea } from '@/components/ui'
import { Callout } from '@/features/common'
import { useFocusProject } from '@/features/desktop/focus'

type Kind = 'text' | 'vision' | 'image' | 'tts' | 'transcript' | 'video' | 'embeddings' | '3d'
type Line = { who: 'me' | 'ai'; text?: string; image?: string; audio?: string; video?: string; saved?: string; unsaved?: string }
type Job = { state: 'working' | 'done' | 'failed'; kind?: string; media?: string; saved?: string; unsaved?: string; message?: string }
const GW = '/api/local-models/v1'
const TRIED: Kind[] = ['text', 'vision', 'image', 'video', 'tts', 'transcript']

async function gateway(path: string, body: BodyInit, json = true): Promise<Response> {
  const { value } = await api.get<{ value: string }>('/api/local-models/key')
  const r = await fetch(`${GW}/${path}`, {
    method: 'POST',
    headers: { authorization: `Bearer ${value}`, ...(json ? { 'content-type': 'application/json' } : {}) },
    body,
  })
  if (!r.ok) {
    const e = await r.json().catch(() => ({}))
    throw new Error(e?.error?.message || e?.message || `HTTP ${r.status}`)
  }
  return r
}

/** A model that can be talked to: served, or a model of ComfyUI the server has a workflow for. */
export const canTalk = (m: LocalModel) => m.server !== 'disk' || !!m.talk

/** Asks ComfyUI for an image or a video and waits for it: a video takes minutes, longer than one request may. */
async function fromComfy(model: string, prompt: string, project: string): Promise<Line> {
  const { job } = await api.post<{ job: string }>('/api/kokpit/try/comfy', { model, prompt, project })
  for (let lost = 0; ;) {
    await new Promise((r) => setTimeout(r, 2000))
    let now: Job
    try {
      now = await api.get<Job>(`/api/kokpit/try/comfy/${job}`)
      lost = 0
    } catch (e) {
      if (++lost > 30) throw e                          // a minute without the server: said
      continue
    }
    if (now.state === 'failed') throw new Error(now.message)
    if (now.state === 'done')
      return { who: 'ai', [now.kind === 'video' ? 'video' : 'image']: now.media, saved: now.saved, unsaved: now.unsaved }
  }
}

const asDataUrl = (b: Blob) =>
  new Promise<string>((ok, no) => {
    const r = new FileReader()
    r.onload = () => ok(r.result as string)
    r.onerror = () => no(r.error)
    r.readAsDataURL(b)
  })

/** What a served model made, written in the project too; a failure is said, the result stays on the page. */
async function keepIn(project: string, prompt: string, data: string): Promise<Pick<Line, 'saved' | 'unsaved'>> {
  if (!project || !data.startsWith('data:')) return {}
  try {
    return await api.post<{ saved: string }>('/api/kokpit/try/keep', { project, prompt, data })
  } catch (e) {
    return { unsaved: errorMessage(e) }
  }
}

export function TryPanel({ kind, models, picked }: { kind: Kind; models: LocalModel[]; picked?: string | null }) {
  const t = useT()
  const list = React.useMemo(() => models.filter(canTalk), [models])
  const project = useFocusProject() || ''
  const [model, setModel] = React.useState('')
  const [lines, setLines] = React.useState<Line[]>([])
  const [text, setText] = React.useState('')
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState('')
  const ref = React.useRef<HTMLDivElement>(null)
  React.useEffect(() => {
    if (picked) {
      setModel(picked)
      ref.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  }, [picked])
  React.useEffect(() => {
    if (!model && list.length) setModel(list[0].id)
  }, [model, list])
  // the sounds made here are freed when the page forgets them
  React.useEffect(() => () => lines.forEach((l) => l.audio?.startsWith('blob:') && URL.revokeObjectURL(l.audio)), [lines])
  if (!TRIED.includes(kind)) return null

  const run = async (input: string, audio?: Blob) => {
    setBusy(true)
    setError('')
    const mine: Line = { who: 'me', text: audio ? '🎙' : input }
    setLines((l) => [...l, mine])
    try {
      let out: Line
      if (kind === 'text' || kind === 'vision') {
        const history = [...lines, mine].filter((l) => l.text).map((l) => ({ role: l.who === 'me' ? 'user' : 'assistant', content: l.text! }))
        const r = await (await gateway('chat/completions', JSON.stringify({ model, messages: history, stream: false }))).json()
        out = { who: 'ai', text: r.choices?.[0]?.message?.content || '' }
      } else if (kind === 'image') {
        if (model.startsWith('comfyui/')) {
          out = await fromComfy(model, input, project)
        } else {
          const r = await (await gateway('images/generations', JSON.stringify({ model, prompt: input, n: 1, response_format: 'b64_json' }))).json()
          const d = r.data?.[0] || {}
          const image: string = d.b64_json ? `data:image/png;base64,${d.b64_json}` : d.url
          out = { who: 'ai', image, ...(await keepIn(project, input, image)) }
        }
      } else if (kind === 'video') {
        if (!model.startsWith('comfyui/')) throw new Error(t('kok.try.noVideo'))
        out = await fromComfy(model, input, project)
      } else if (kind === 'tts') {
        const blob = await (await gateway('audio/speech', JSON.stringify({ model, input, response_format: 'wav' }))).blob()
        out = { who: 'ai', audio: URL.createObjectURL(blob), ...(project ? await keepIn(project, input, await asDataUrl(blob)) : {}) }
      } else {
        const form = new FormData()
        form.append('model', model)
        form.append('file', audio!, 'audio.webm')
        const r = await (await gateway('audio/transcriptions', form, false)).json()
        out = { who: 'ai', text: r.text || '' }
      }
      setLines((l) => [...l, out])
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const send = (e: React.FormEvent) => {
    e.preventDefault()
    if (!text.trim() || busy || !model) return
    void run(text.trim())
    setText('')
  }
  const placeholder = t(kind === 'image' ? 'kok.try.draw' : kind === 'video' ? 'kok.try.film' : kind === 'tts' ? 'kok.try.say' : 'kok.try.ask')

  return (
    <div ref={ref} className="scroll-mt-4">
      <Card className="grid grid-cols-1 gap-4 p-4" data-testid="local-try">
        <div className="grid gap-1">
          <h3 className="text-[15px] font-semibold">{t('kok.try.title')}</h3>
          <p className="text-[13px] text-muted-foreground">{project ? t('kok.try.inProject', { project }) : t('kok.try.desc')}</p>
        </div>
        {!list.length ? (
          <p className="text-[13px] text-muted-foreground">{t('kok.try.none')}</p>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[13px] text-muted-foreground">{t('kok.try.model')}</span>
              <Select value={model} onValueChange={setModel} options={list.map((m) => ({ value: m.id, label: m.id }))} aria-label={t('kok.try.model')} />
              {lines.length > 0 && <Button size="sm" variant="ghost" onClick={() => setLines([])}><Eraser /> {t('kok.try.clear')}</Button>}
            </div>
            {lines.length > 0 && (
              <div className="grid max-h-[28rem] gap-3 overflow-y-auto rounded-lg border bg-sunken p-3">
                {lines.map((l, i) => (
                  <div key={i} className={l.who === 'me' ? 'justify-self-end rounded-lg bg-primary/10 px-3 py-2 text-sm' : 'grid gap-2 text-sm'}>
                    {l.text && <p className="whitespace-pre-wrap">{l.text}</p>}
                    {l.image && (
                      <>
                        <img src={l.image} alt="" className="max-h-96 w-fit rounded-lg border" />
                        <Button size="sm" variant="outline" className="w-fit" asChild><a href={l.image} download={`kokpit-${i}.png`}><Download /> {t('kok.try.download')}</a></Button>
                      </>
                    )}
                    {l.video && (
                      <>
                        <video src={l.video} controls autoPlay loop className="max-h-96 w-full max-w-2xl rounded-lg border" />
                        <Button size="sm" variant="outline" className="w-fit" asChild><a href={l.video} download={`kokpit-${i}.mp4`}><Download /> {t('kok.try.download')}</a></Button>
                      </>
                    )}
                    {l.saved && <p className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{t('kok.try.saved', { file: l.saved })}</p>}
                    {l.unsaved && <Callout tone="error">{t('kok.try.unsaved', { why: l.unsaved })}</Callout>}
                    {l.audio && (
                      <>
                        <audio src={l.audio} controls autoPlay className="w-full max-w-md" />
                        <Button size="sm" variant="outline" className="w-fit" asChild><a href={l.audio} download={`kokpit-${i}.wav`}><Download /> {t('kok.try.download')}</a></Button>
                      </>
                    )}
                  </div>
                ))}
                {busy && <span className="flex items-center gap-2 text-xs text-muted-foreground"><Spinner /> {t('kok.try.working')}</span>}
              </div>
            )}
            {error && <Callout tone="error">{error}</Callout>}
            {kind === 'transcript' ? (
              <Recorder disabled={busy} onAudio={(b) => void run('', b)} />
            ) : (
              <form onSubmit={send} className="flex items-end gap-2">
                {kind === 'tts' ? (
                  <Textarea value={text} onChange={(e) => setText(e.target.value)} placeholder={placeholder} rows={2} className="flex-1" />
                ) : (
                  <Input value={text} onChange={(e) => setText(e.target.value)} placeholder={placeholder} className="flex-1" />
                )}
                <Button type="submit" loading={busy} disabled={!text.trim()}><Send /> {t('kok.try.send')}</Button>
              </form>
            )}
          </>
        )}
      </Card>
    </div>
  )
}

/** The microphone (or a file) for a dictation model: the recording stays in memory until sent. */
function Recorder({ disabled, onAudio }: { disabled: boolean; onAudio: (b: Blob) => void }) {
  const t = useT()
  const [rec, setRec] = React.useState<MediaRecorder | null>(null)
  const [error, setError] = React.useState('')
  const start = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const r = new MediaRecorder(stream)
      const parts: Blob[] = []
      r.ondataavailable = (e) => parts.push(e.data)
      r.onstop = () => {
        stream.getTracks().forEach((x) => x.stop())
        onAudio(new Blob(parts, { type: r.mimeType }))
      }
      r.start()
      setRec(r)
    } catch (e) {
      setError(errorMessage(e))
    }
  }
  return (
    <div className="flex flex-wrap items-center gap-3">
      {rec ? (
        <Button variant="destructive" onClick={() => { rec.stop(); setRec(null) }}><Square /> {t('kok.try.stop')}</Button>
      ) : (
        <Button onClick={() => void start()} disabled={disabled}><Mic /> {t('kok.try.record')}</Button>
      )}
      <label className="text-[13px] text-muted-foreground">
        {t('kok.try.file')} <input type="file" accept="audio/*" className="text-xs" disabled={disabled} onChange={(e) => e.target.files?.[0] && onAudio(e.target.files[0])} />
      </label>
      {error && <span className="text-xs text-destructive">{error}</span>}
    </div>
  )
}

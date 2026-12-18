// Kokpit (server api/kokpit.py): the people who use this server, their devices and limits, the machines, the
// Mixte plans and the owner's own conversations with the local models (Talk).
import { useQuery } from '@tanstack/react-query'
import { api, seg } from '@/lib/api'
import { useMut } from '@/lib/queries/util'

export type Device = { id: string; name: string; seen: number }
export type Member = {
  id: string
  name: string
  paused: boolean
  features: string[]
  models: string[] | null
  daily_tokens: number
  used_today: number
  priority: number
  hours: string
  daily_minutes: number
  minutes_today: number
  devices: Device[]
  activity: string
}
export type PeopleOverview = { members: Member[]; paused_all: boolean; features: string[]; models: string[]; added: string[] }

export type Machine = {
  key: string
  kind?: string
  label: string
  role: string
  os?: string
  ram_gb?: number
  online: boolean
  gpus?: { name: string; used_mb: number; total_mb: number; busy: number }[]
  servers: { source: string; ok: boolean; count: number }[]
}
export type MachinesOverview = { machines: Machine[]; sync: { unit: string; state: string }[]; local_models: boolean }

export type PlanNode = { id: string; title: string; model: string; kind: 'session' | 'local'; brief: string; readonly: boolean; review: boolean; after: string[] }
export type Plan = { name: string; ultra: boolean; nodes: PlanNode[] }

export type ChatSummary = { id: string; mode: string; adviser: string; title: string; updated: number }
export type ChatMessage = { role: 'user' | 'assistant'; content: string; model: string; created: number }
export type Chat = { id: string; mode: string; adviser: string; title: string; messages: ChatMessage[] }
export type TalkOverview = { chats: ChatSummary[]; advisers: { id: string; name: string }[]; models: { id: string; loaded: boolean; machine?: string }[]; features: string[]; /** The server has the Hermes agent. */ hermes?: boolean }

const keys = { people: ['kokpit', 'people'] as const, machines: ['kokpit', 'machines'] as const, mixte: ['kokpit', 'mixte'] as const, talk: ['kokpit', 'talk'] as const }

export function usePeople() {
  return useQuery({ queryKey: keys.people, queryFn: () => api.get<PeopleOverview>('/api/kokpit'), refetchInterval: 20_000 })
}

export function usePatchMember() {
  return useMut(({ id, ...changes }: { id: string } & Partial<Member>) => api.patch<Member>(`/api/kokpit/members/${seg(id)}`, changes), { invalidate: [keys.people] })
}

export function useAddMember() {
  return useMut((name: string) => api.post<Member>('/api/kokpit/members', { name }), { invalidate: [keys.people] })
}

export function useRemoveMember() {
  return useMut((id: string) => api.del(`/api/kokpit/members/${seg(id)}`), { invalidate: [keys.people] })
}

export function useNewCode() {
  return useMut((id: string) => api.post<{ code: string }>(`/api/kokpit/members/${seg(id)}/code`), { invalidate: [keys.people] })
}

export function useRevokeDevice() {
  return useMut((id: string) => api.del(`/api/kokpit/devices/${seg(id)}`), { invalidate: [keys.people] })
}

export function usePauseAll() {
  return useMut((paused: boolean) => api.put('/api/kokpit/pause', { paused }), { invalidate: [keys.people] })
}

export function useMachines() {
  return useQuery({ queryKey: keys.machines, queryFn: () => api.get<MachinesOverview>('/api/kokpit/machines'), refetchInterval: 30_000 })
}

export function useNameMachine() {
  return useMut(({ key, ...b }: { key: string; label?: string; role?: string }) => api.put(`/api/kokpit/machines/${seg(key)}`, b), { invalidate: [keys.machines] })
}

export function useForgetMachine() {
  return useMut((key: string) => api.del(`/api/kokpit/machines/${seg(key)}`), { invalidate: [keys.machines] })
}

export function useMixte() {
  return useQuery({ queryKey: keys.mixte, queryFn: () => api.get<{ presets: { id: string; name: string }[]; models: string[] }>('/api/kokpit/mixte') })
}

export const mixteApi = {
  get: (id: string) => api.get<{ id: string; graph: Plan }>(`/api/kokpit/mixte/${seg(id)}`),
  check: (graph: Plan) => api.post<{ graph: Plan; waves: string[][] }>('/api/kokpit/mixte/check', { graph }),
  save: (graph: Plan, replace = false) => api.post<{ id: string; conflict?: boolean }>('/api/kokpit/mixte', { graph, replace }),
  remove: (id: string) => api.del(`/api/kokpit/mixte/${seg(id)}`),
  draft: (task: string) => api.post<{ planner: string; graph: Plan }>('/api/kokpit/mixte/draft', { task }),
  run: (graph: Plan, topic: string) => api.post<{ session: string }>('/api/kokpit/mixte/run', { graph, topic }),
}
export const mixteKey = keys.mixte

export function useTalk() {
  return useQuery({ queryKey: keys.talk, queryFn: () => api.get<TalkOverview>('/api/kokpit/talk') })
}

export function useTalkChat(id: string | null) {
  return useQuery({ queryKey: [...keys.talk, id], queryFn: () => api.get<Chat>(`/api/kokpit/talk/${seg(id!)}`), enabled: !!id })
}

export function useNewTalk() {
  return useMut((v: { mode: string; adviser?: string }) => api.post<ChatSummary>('/api/kokpit/talk', v), { invalidate: [keys.talk] })
}

export function useHideTalk() {
  return useMut((id: string) => api.del(`/api/kokpit/talk/${seg(id)}`), { invalidate: [keys.talk] })
}

export const talkKey = keys.talk

export type TalkLine = { delta?: string; queued?: number; done?: boolean; error?: string; message?: string }

/** Sends one message and reads the answer as it is written (JSON lines: {delta} | {queued} | {done} | {error}). */
export async function sendTalk(id: string, text: string, model: string, onLine: (line: TalkLine) => void, signal: AbortSignal, harness = '') {
  const res = await fetch(`/api/kokpit/talk/${seg(id)}/messages`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Maxxing': '1' },
    body: JSON.stringify({ text, model, harness }),
    credentials: 'same-origin',
    signal,
  })
  if (!res.ok || !res.body) {
    const d = await res.json().catch(() => ({}))
    onLine({ error: d.error || `http_${res.status}`, message: d.message || res.statusText })
    return
  }
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
  let rest = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    rest += value
    const lines = rest.split('\n')
    rest = lines.pop() || ''
    lines.forEach((l) => readLine(l, onLine))
  }
  readLine(rest, onLine)                       // a last line without its newline
}

/** One line of the answer; a line that is not JSON (a proxy's keep-alive, an error page) is skipped. */
function readLine(l: string, onLine: (line: TalkLine) => void) {
  if (!l.trim()) return
  let line: TalkLine
  try {
    line = JSON.parse(l) as TalkLine
  } catch {
    return
  }
  onLine(line)
}

// ---- projects: a folder of the server, a project of the KNO vault ------------------------------------------------
export type KnoProject = { id: string; name: string; status: string; folder: string }
export type KnoStatus = { available: boolean; vault: string; connected: boolean; projects: KnoProject[] }
const knoKey = ['kokpit', 'kno'] as const

export function useKno() {
  return useQuery({ queryKey: knoKey, queryFn: () => api.get<KnoStatus>('/api/kokpit/kno'), staleTime: 30_000 })
}

export function useKnoConnect() {
  return useMut(() => api.post<KnoStatus>('/api/kokpit/kno/connect'), { invalidate: [knoKey] })
}

export function useProjectLink() {
  return useMut(
    ({ name, ...changes }: { name: string; folder?: string; kno?: string }) => api.patch(`/api/kokpit/projects/${seg(name)}`, changes),
    { invalidate: [['workspace', 'tree']] },
  )
}

export function useFolders(path: string) {
  return useQuery({
    queryKey: ['kokpit', 'folders', path],
    queryFn: () => api.get<{ path: string; parent: string; folders: string[] }>(`/api/kokpit/folders?path=${encodeURIComponent(path)}`),
    retry: false,
  })
}

// ---- who the owner is: for the AIs only, stored on this server -----------------------------------------------------
export type About = { full_name: string; email: string; phone: string }
const aboutKey = ['kokpit', 'about'] as const

export function useAbout() {
  return useQuery({ queryKey: aboutKey, queryFn: () => api.get<About>('/api/kokpit/about') })
}

export function useSaveAbout() {
  return useMut((about: About) => api.put<About>('/api/kokpit/about', about), { invalidate: [aboutKey] })
}

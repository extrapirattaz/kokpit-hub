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
  /** admin: signs in to the whole app with its name and password; user: the member page */
  role: 'admin' | 'user'
  has_password: boolean
  /** null: every adviser / every downloaded dictation model */
  advisers: string[] | null
  voice_models: string[] | null
}
export type MemberChanges = Partial<Omit<Member, 'has_password' | 'devices'>> & { password?: string }
export type Adviser = { id: string; name: string; prompt: string; builtin: boolean }
export type PeopleOverview = { members: Member[]; paused_all: boolean; features: string[]; models: string[]; added: string[]; voice_models: string[]; advisers: Adviser[] }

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
  /** What it is for, in the owner's words. */
  note?: string
  /** Its load now (this server; this computer through the Windows app). */
  stats?: { cpu?: number; ram_used_gb?: number; ram_total_gb?: number; disk_used_gb?: number; disk_total_gb?: number; up_s?: number }
  disks?: { name: string; used_gb: number; total_gb: number }[]
  cpu_name?: string
}
export type MachineLabel = { label?: string; role?: string; note?: string }
export type MachinesOverview = { machines: Machine[]; sync: { unit: string; state: string }[]; local_models: boolean; labels?: Record<string, MachineLabel> }

export type PlanNode = { id: string; title: string; model: string; kind: 'session' | 'local'; brief: string; readonly: boolean; review: boolean; after: string[] }
export type Plan = { name: string; ultra: boolean; nodes: PlanNode[] }

export type ChatSummary = { id: string; mode: string; adviser: string; title: string; updated: number }
export type ChatMessage = { role: 'user' | 'assistant'; content: string; model: string; created: number }
export type Chat = { id: string; mode: string; adviser: string; title: string; messages: ChatMessage[] }
export type TalkOverview = { chats: ChatSummary[]; advisers: { id: string; name: string }[]; models: { id: string; loaded: boolean; machine?: string }[]; features: string[]; /** The server can run a sandbox: Chat with tools and Internet. */ tools?: boolean }

const keys = { people: ['kokpit', 'people'] as const, machines: ['kokpit', 'machines'] as const, mixte: ['kokpit', 'mixte'] as const, talk: ['kokpit', 'talk'] as const }

export function usePeople() {
  return useQuery({ queryKey: keys.people, queryFn: () => api.get<PeopleOverview>('/api/kokpit'), refetchInterval: 20_000 })
}

export function usePatchMember() {
  return useMut(({ id, ...changes }: { id: string } & MemberChanges) => api.patch<Member>(`/api/kokpit/members/${seg(id)}`, changes), { invalidate: [keys.people] })
}

export function useAddMember() {
  return useMut((b: { name: string; password?: string; role?: 'admin' | 'user' }) => api.post<Member>('/api/kokpit/members', b), { invalidate: [keys.people] })
}

const advisersKey = ['kokpit', 'advisers'] as const

export function useAdvisers() {
  return useQuery({ queryKey: advisersKey, queryFn: () => api.get<{ advisers: Adviser[] }>('/api/kokpit/advisers') })
}

export function useSaveAdviser() {
  return useMut(({ id, ...b }: { id: string; name: string; prompt: string }) => api.put<Adviser>(`/api/kokpit/advisers/${seg(id)}`, b), {
    invalidate: [advisersKey, keys.talk],
  })
}

export function useRemoveAdviser() {
  return useMut((id: string) => api.del(`/api/kokpit/advisers/${seg(id)}`), { invalidate: [advisersKey, keys.talk] })
}

export type FullAccess = { user: string; root_ready: boolean; is_root: boolean; setup: string; undo: string }

export function useFullAccess(enabled = true) {
  return useQuery({ queryKey: ['kokpit', 'full-access'], queryFn: () => api.get<FullAccess>('/api/kokpit/full-access'), enabled, staleTime: 15_000 })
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
  return useMut(({ key, ...b }: { key: string; label?: string; role?: string; note?: string }) => api.put(`/api/kokpit/machines/${seg(key)}`, b), { invalidate: [keys.machines] })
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
/** Chat with tools and Internet: a sandbox on the server, removed (conversation included) once closed. */
export const toolsChat = {
  send: (text: string, sid: string) => api.post<{ sid: string }>('/api/kokpit/talk-tools', { text, sid }),
  read: (sid: string) => api.get<{ state: string; answer: string; error: string | null }>(`/api/kokpit/talk-tools/${seg(sid)}`),
  // keepalive: still sent when the page is being closed
  close: (sid: string) =>
    fetch(`/api/kokpit/talk-tools/${seg(sid)}`, { method: 'DELETE', headers: { 'X-Maxxing': '1' }, credentials: 'same-origin', keepalive: true }).catch(() => undefined),
}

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

/** The folder every computer keeps the same as this server's (kokpit_sync.shared_root). */
export type Shared = { path: string; exists: boolean }
const sharedKey = ['kokpit', 'shared'] as const
export function useShared() {
  return useQuery({ queryKey: sharedKey, queryFn: () => api.get<Shared>('/api/kokpit/sync/shared') })
}
export function useSetShared() {
  return useMut((path: string) => api.put<Shared>('/api/kokpit/sync/shared', { path }), { invalidate: [sharedKey] })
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

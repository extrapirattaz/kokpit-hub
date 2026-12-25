// Kokpit (server api/kokpit.py): the people who use this server, their devices and limits, the machines, the
// Mixte plans and the owner's own conversations with the local models (Talk).
import type { AgentAvatar } from '@/lib/types'
import { useQuery } from '@tanstack/react-query'
import { api, seg } from '@/lib/api'
import { useMut } from '@/lib/queries/util'
import type { TalkAction } from './prepared'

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
/** `avatar` and `role`: its face, and its role once made an agent (for the owner). */
export type Adviser = { id: string; name: string; prompt: string; builtin: boolean; avatar: AgentAvatar; role: string }
/** `builtin` undefined: a helper, that exists in a project only. */
export type AdviserFace = Pick<Adviser, 'id' | 'name' | 'avatar' | 'role'> & { builtin?: boolean }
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
  /** The role Kokpit advises and why (a key of the texts `onb.machines.why.*`). */
  advice?: { role: string; why: string }
  /** The owner has not said what it is yet. */
  asked?: boolean
}
export type MachineLabel = { label?: string; role?: string; note?: string }
export type MachinesOverview = { machines: Machine[]; sync: { unit: string; state: string }[]; local_models: boolean; labels?: Record<string, MachineLabel> }

export type PlanNode = { id: string; title: string; model: string; kind: 'session' | 'local'; brief: string; readonly: boolean; review: boolean; after: string[] }
export type Plan = { name: string; ultra: boolean; nodes: PlanNode[] }

export type ChatSummary = { id: string; mode: string; adviser: string; title: string; updated: number; /** opened in this project ('' = none) */ project?: string }
export type ChatMessage = { role: 'user' | 'assistant'; content: string; model: string; created: number }
export type Chat = { id: string; mode: string; adviser: string; title: string; project?: string; messages: ChatMessage[] }
export type TalkOverview = { chats: ChatSummary[]; advisers: Adviser[]; /** the advisers that exist in a project only */ helpers?: AdviserFace[]; models: { id: string; /** The model without its engine: the server picks the engine. */ name?: string; loaded: boolean; machine?: string }[]; features: string[]; /** The server can run a sandbox: Chat with tools and Internet. */ tools?: boolean }

const keys = { first: ['kokpit', 'first'] as const, people: ['kokpit', 'people'] as const, machines: ['kokpit', 'machines'] as const, mixte: ['kokpit', 'mixte'] as const, talk: ['kokpit', 'talk'] as const }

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

/** The first start (kokpit_first.py): the AI of this machine, and the downloads in progress. */
export type FirstJob = { id: string; state: 'running' | 'done' | 'failed'; step: '' | 'engine' | 'install' | 'start' | 'model'; done: number; total: number; error: string }
export type FirstState = {
  memory_gb: number
  /** The memory above is a graphics card's. */
  card: boolean
  engines: { source: string; count: number }[]
  /** Why the Hub cannot install an engine by itself here ('' = it can, or one runs). */
  cannot_install: '' | 'mac' | 'zstd' | 'systemd'
  models: { id: string; name: string; engine: string; gb: number; loaded: boolean; context: number }[]
  default_model: string
  suggestions: { name: string; gb: number; need: number; fits: boolean; advised: boolean; installed: boolean }[]
  jobs: FirstJob[]
}

export function useFirst() {
  return useQuery({ queryKey: keys.first, queryFn: () => api.get<FirstState>('/api/first'), refetchInterval: (q) => (q.state.data?.jobs.some((j) => j.state === 'running') ? 1000 : 10_000) })
}

export function useFirstPull() {
  return useMut((model: string) => api.post<FirstJob>('/api/first/pull', { model }), { invalidate: [keys.first] })
}

export function useFirstChoose() {
  return useMut((model: string) => api.post<{ default_model: string }>('/api/first/choose', { model }), { invalidate: [keys.first] })
}

/** The machines that answer on the home network. */
export function useScan() {
  return useMut(() => api.post<{ machines: { host: string; name: string; role: string }[] }>('/api/first/scan', {}))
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
  return useMut((v: { mode: string; adviser?: string; project?: string }) => api.post<ChatSummary>('/api/kokpit/talk', v), { invalidate: [keys.talk] })
}

export function useHideTalk() {
  return useMut((id: string) => api.del(`/api/kokpit/talk/${seg(id)}`), { invalidate: [keys.talk] })
}

export const talkKey = keys.talk

export type TalkLine = {
  delta?: string
  queued?: number
  /** The model reads a long conversation again: [pieces read, pieces]. */
  converting?: [number, number]
  /** What it looks up, with its arguments (JSON). */
  tool?: string
  about?: string
  action?: TalkAction
  done?: boolean
  error?: string
  message?: string
}
export type BoxFile = { path: string; size: number }

/** Chat with tools and Internet: a sandbox on the server, removed (conversation included) once closed. */
export const toolsChat = {
  send: (text: string, sid: string, box?: { model: string; harness: string } | null) => api.post<{ sid: string }>('/api/kokpit/talk-tools', { text, sid, ...box }),
  read: (sid: string) => api.get<{ state: string; answer: string; error: string | null; files?: BoxFile[] }>(`/api/kokpit/talk-tools/${seg(sid)}`),
  fileUrl: (sid: string, path: string) => `/api/kokpit/talk-tools/${seg(sid)}/files/${path.split('/').map(encodeURIComponent).join('/')}`,
  // keepalive: still sent when the page is being closed
  close: (sid: string) =>
    fetch(`/api/kokpit/talk-tools/${seg(sid)}`, { method: 'DELETE', headers: { 'X-Maxxing': '1' }, credentials: 'same-origin', keepalive: true }).catch(() => undefined),
}

/** Sends one message and reads the answer as it is written (JSON lines: TalkLine). `control`: an adviser may prepare screens. */
export const sendTalk = (id: string, text: string, model: string, onLine: (line: TalkLine) => void, signal: AbortSignal, control = false) =>
  talkLines(`/api/kokpit/talk/${seg(id)}/messages`, { text, model, control }, onLine, signal)

/** A model was picked in a conversation: it reads a long one again now, not at the next question. */
export const prepareTalk = (id: string, model: string, onLine: (line: TalkLine) => void, signal: AbortSignal) =>
  talkLines(`/api/kokpit/talk/${seg(id)}/prepare`, { model }, onLine, signal)

async function talkLines(url: string, body: object, onLine: (line: TalkLine) => void, signal: AbortSignal) {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Maxxing': '1' },
    body: JSON.stringify(body),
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
export type KnoStatus = { installed: boolean; available: boolean; vault: string; connected: boolean; projects: KnoProject[] }
const knoKey = ['kokpit', 'kno'] as const

export function useKno() {
  return useQuery({ queryKey: knoKey, queryFn: () => api.get<KnoStatus>('/api/kokpit/kno'), staleTime: 30_000 })
}

export function useKnoConnect() {
  return useMut(() => api.post<KnoStatus>('/api/kokpit/kno/connect'), { invalidate: [knoKey] })
}

export function useKnoDisconnect() {
  return useMut(() => api.post<KnoStatus>('/api/kokpit/kno/disconnect'), { invalidate: [knoKey] })
}

export function useProjectLink() {
  return useMut(
    ({ name, ...changes }: { name: string; folder?: string; kno?: string; pc?: { device: string; dir: string } }) => api.patch(`/api/kokpit/projects/${seg(name)}`, changes),
    { invalidate: [['workspace', 'tree'], ['kokpit', 'project']] },
  )
}

/** `pc`: its folder on a computer, where a Windows harness works; `computers`: the synced folders (kokpit_sync.py). */
export type ProjectOverview = { name: string; folder: string; pc: { device: string; dir: string } | null; computers: { id: string; device: string; dir: string; at: number }[]; ideas: { title: string; path: string; at: number }[] }
export function useProjectPage(name: string) {
  return useQuery({ queryKey: ['kokpit', 'project', name], queryFn: () => api.get<ProjectOverview>(`/api/kokpit/projects/${seg(name)}`), refetchInterval: 15_000, enabled: !!name })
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

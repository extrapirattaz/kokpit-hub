// Projects kept the same on this computer and on the server ("Sync", SyncDialog.tsx), both ways, in the background while
// the Windows app is open: the server decides what to carry (core/src/sync.rs), the app reads and writes this computer's
// side (apps/windows/src/files.rs), this module carries the files every PERIOD_MS.
import { useSyncExternalStore } from 'react'
import { api, errorMessage } from '@/lib/api'
import { call } from './appBridge'

type Stat = [number, number]
type Pair = { id: string; dir: string; folder: string; skip: string[]; files: number; at: number }
type Action = { op: 'up' | 'down' | 'conflict' | 'trash-pc' | 'trash-srv' | 'big'; path: string; pc: Stat | null; srv: Stat | null; to?: string; as?: string }
type Status = { busy: boolean; at?: number; big: number; errors: string[]; count?: number }

const PERIOD_MS = 15_000
const ERRORS_SHOWN = 5
// a member or a signed-out page has no synced folder: no sign-in redirect from here
const quiet = { noAuthRedirect: true }
/** The name of this computer, '' outside the Windows app. */
export const thisDevice = () => device()
const device = () => (window.__KOKPIT_DEVICE__?.sync && window.__KOKPIT_DEVICE__.name) || ''
const base = (id: string) => `/api/kokpit/sync/${id}`

let store: { pairs: Pair[]; status: Record<string, Status>; error: string } = { pairs: [], status: {}, error: '' }
const subs = new Set<() => void>()
const set = (next: Partial<typeof store>) => {
  store = { ...store, ...next }
  subs.forEach((f) => f())
}
const subscribe = (f: () => void) => {
  subs.add(f)
  return () => void subs.delete(f)
}
const setStatus = (id: string, s: Status) => set({ status: { ...store.status, [id]: s } })

/** One action of the server's plan, carried between the app and the server. */
async function carry(p: Pair, a: Action) {
  const up = async (srv: Stat | null) => {
    const r = await call<{ data: string; pc: Stat }>('read', { dir: p.dir, path: a.path })
    await api.put(`${base(p.id)}/file`, { path: a.path, data: r.data, pc: r.pc, srv }, quiet)
  }
  const fetchFile = () => api.get<{ data: string; srv: Stat }>(`${base(p.id)}/file`, { path: a.path }, quiet)
  switch (a.op) {
    case 'up':
      return up(a.srv)
    case 'down': {
      const f = await fetchFile()
      const w = await call<{ pc: Stat }>('write', { dir: p.dir, path: a.path, data: f.data, expect: a.pc })
      return api.post(`${base(p.id)}/done`, { path: a.path, pc: w.pc, srv: f.srv }, quiet)
    }
    case 'conflict': {
      // the server's version next to this computer's, which then goes up
      const f = await fetchFile()
      await call('write', { dir: p.dir, path: a.as, data: f.data, expect: null })
      return up(f.srv)
    }
    case 'trash-pc':
      await call('move', { dir: p.dir, path: a.path, to: a.to, expect: a.pc })
      return api.post(`${base(p.id)}/done`, { path: a.path, pc: null, srv: null }, quiet)
    case 'trash-srv':
      return api.post(`${base(p.id)}/trash`, { path: a.path, to: a.to, srv: a.srv }, quiet)
  }
}

async function syncPair(p: Pair) {
  const errors: string[] = []
  let big = 0
  let count: number | undefined
  setStatus(p.id, { busy: true, at: store.status[p.id]?.at, big: 0, errors: [], count: store.status[p.id]?.count })
  try {
    const { files, unread } = await call<{ files: Record<string, Stat>; unread?: string[] }>('scan', { dir: p.dir, skip: p.skip })
    count = Object.keys(files).length // what this folder holds: the server's copy holds the same once carried
    const { actions, ...now } = await api.post<Pair & { actions: Action[] }>(`${base(p.id)}/plan`, { files, unread }, quiet)
    set({ pairs: store.pairs.map((x) => (x.id === p.id ? now : x)) })
    for (const a of actions) {
      if (a.op === 'big') {
        big++
        continue
      }
      try {
        await carry(p, a)
      } catch (e) {
        errors.push(`${a.path} : ${errorMessage(e)}`) // one file that fails does not stop the others; tried again next time
      }
    }
  } catch (e) {
    errors.push(errorMessage(e))
  }
  setStatus(p.id, { busy: false, at: Date.now(), big, errors: errors.slice(0, ERRORS_SHOWN), count })
}

let running = false
export async function syncNow() {
  if (running || !device()) return
  running = true
  try {
    const pairs = await api.get<Pair[]>('/api/kokpit/sync', { device: device() }, quiet)
    set({ pairs, error: '' })
    for (const p of pairs) await syncPair(p)
  } catch (e) {
    set({ error: errorMessage(e) }) // signed out or the server away: shown, tried again next time
  } finally {
    running = false
  }
}

let started = false
/** Called once by main.tsx in the Windows app: syncs now, then every PERIOD_MS while the app is open. */
export function startSync() {
  if (started || !window.ipc || !device()) return
  started = true
  void syncNow()
  window.setInterval(() => void syncNow(), PERIOD_MS)
}

/** This page runs in the Windows app of a computer that may keep folders the same as the server's. */
export const canSync = () => !!window.ipc && !!device()

/** Keep `dir` of this computer the same as the folder of `project`. */
export async function keepFolder(dir: string, project: string) {
  const made = await api.post<Pair>('/api/kokpit/sync', { device: device(), dir, project })
  if (!store.pairs.some((p) => p.id === made.id)) set({ pairs: [...store.pairs, made] })
  void syncNow()
}

/** Both folders stay as they are. */
export async function stopSync(id: string) {
  await api.del(base(id))
  set({ pairs: store.pairs.filter((p) => p.id !== id) })
}

/** What this computer's exchanges say, by pair. */
export const useSyncStatus = () => useSyncExternalStore(subscribe, () => store).status

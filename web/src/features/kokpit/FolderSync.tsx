// Folders of this computer kept the same as folders of the server, both ways, in the background while the Windows app
// is open: the server decides what to carry (core/src/sync.rs), the app reads and writes this computer's
// side (apps/windows/src/files.rs), this module carries the files every PERIOD_MS. A project of the server can then
// work in the server's copy; what its agents change comes back here.
import { useEffect, useState, useSyncExternalStore } from 'react'
import { useNavigate } from 'react-router'
import { FolderOpen, FolderPlus } from 'lucide-react'
import { useT } from '@/i18n'
import { api, errorMessage } from '@/lib/api'
import { Button, Card, Switch } from '@/components/ui'
import { Section } from '@/components/shell/Page'
import { ask, call, newId, useAppFolders } from './appBridge'
import { NewProjectDialog } from './ProjectDialog'

type Stat = [number, number]
type Pair = { id: string; dir: string; folder: string; skip: string[]; files: number; at: number; shared?: boolean }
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
  setStatus(p.id, { busy: false, at: Date.now(), big, errors, count })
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

/** Keep `dir` of this computer the same as a folder of the server: one of its own, the one of `project`, or the folder
 *  shared by every computer. A folder inside one already kept keeps its place there (`folder`), with no second pair. */
export async function keepFolder(dir: string, into: { project?: string; shared?: boolean } = {}) {
  const made = await api.post<Pair>('/api/kokpit/sync', { device: device(), dir, ...into })
  if (!store.pairs.some((p) => p.id === made.id)) set({ pairs: [...store.pairs, made] })
  void syncNow()
  return made
}
export const shareFolder = (dir: string) => keepFolder(dir, { shared: true })

export function FolderSync() {
  const t = useT()
  const navigate = useNavigate()
  const { pairs, status, error } = useSyncExternalStore(subscribe, () => store)
  const { list: folders } = useAppFolders()
  const [busy, setBusy] = useState('')
  const [fail, setFail] = useState('')
  const [project, setProject] = useState<Pair | null>(null)
  useEffect(() => ask({ op: 'folders', id: newId() }), [])
  if (!window.ipc || !device()) return null
  const dirs = [...new Set([...folders, ...pairs.map((p) => p.dir)])]

  const toggle = async (dir: string, on: boolean) => {
    setBusy(dir)
    setFail('')
    try {
      const pair = pairs.find((p) => p.dir === dir)
      if (on) {
        await keepFolder(dir)
      } else if (pair) {
        await api.del(base(pair.id))
        set({ pairs: store.pairs.filter((p) => p.id !== pair.id) })
      }
      void syncNow()
    } catch (e) {
      setFail(errorMessage(e))
    } finally {
      setBusy('')
    }
  }
  return (
    <Section title={t('kok.sync.title')} description={t('kok.sync.desc')}>
      <Card className="grid gap-3 p-4 text-sm">
        {dirs.map((dir) => {
          const pair = pairs.find((p) => p.dir === dir)
          const s = pair ? status[pair.id] : undefined
          return (
            <div key={dir} className="grid gap-1 border-b pb-3 last:border-0 last:pb-0">
              <div className="flex items-center gap-3">
                <span className="min-w-0 flex-1 truncate font-mono text-xs" title={dir}>
                  {dir}
                </span>
                <Switch checked={!!pair} disabled={busy === dir} onCheckedChange={(on) => void toggle(dir, on)} aria-label={t('kok.sync.toggle', { dir })} />
              </div>
              {pair && (
                <>
                  <p className="text-muted-foreground">
                    {t(pair.shared ? 'kok.sync.shared' : 'kok.sync.server')} <span className="font-mono text-xs">{pair.folder}</span>
                  </p>
                  <p className="text-muted-foreground">
                    {s?.busy ? t('kok.sync.busy') : s?.at ? t('kok.sync.at', { time: new Date(s.at).toLocaleTimeString(), files: s.count ?? pair.files }) : t('kok.sync.waiting')}
                  </p>
                  {s?.big ? <p className="text-warning">{t('kok.sync.big', { n: s.big })}</p> : null}
                  {s?.errors.slice(0, ERRORS_SHOWN).map((e, i) => (
                    <p key={i} className="text-destructive">
                      {e}
                    </p>
                  ))}
                  <Button size="sm" variant="outline" className="justify-self-start" onClick={() => setProject(pair)}>
                    <FolderPlus />
                    {t('kok.sync.project')}
                  </Button>
                </>
              )}
            </div>
          )
        })}
        {dirs.length === 0 && <p className="text-muted-foreground">{t('kok.sync.none')}</p>}
        <Button variant="outline" className="justify-self-start" onClick={() => ask({ op: 'pick', id: newId() })}>
          <FolderOpen />
          {t('kok.here.pick')}
        </Button>
        {(fail || error) && <p className="text-destructive">{fail || error}</p>}
      </Card>
      {project && (
        <NewProjectDialog
          name={project.folder.split('/').pop()}
          folder={project.folder}
          onClose={() => setProject(null)}
          onCreated={(path) => navigate(`/sessions?path=${encodeURIComponent(path)}&new=1`)}
        />
      )}
    </Section>
  )
}

// The SSH link the Windows app keeps with the server (apps/windows/src/ssh.rs), and VS Code's models: the server keeps the
// list (kokpit_models.py), the app writes it into VS Code on this computer (apps/windows/src/vscode.rs).
import { useSyncExternalStore } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { TFn } from '@/i18n'
import { confirm, toast } from '@/components/ui'
import { api, errorMessage } from '@/lib/api'
import { call } from './appBridge'
import type { TalkAction } from './prepared'

export type Port = { name: string; here: number; there: number; open: boolean; ours: boolean }
export type LinkState = {
  to: string
  suggested: string
  auto: boolean
  wanted: boolean
  /** connected since (seconds), null when not */
  since: number | null
  error: string
  ports: Port[]
  share: { possible: boolean; dir: string; up: boolean; error: string }
}
type Request = { do: 'status' | 'connect' | 'disconnect' | 'terminal' | 'folder' } | { do: 'open'; name: string } | { do: 'set'; to?: string; auto?: boolean; share?: string }

/** This page runs in a Windows app that keeps the link. */
export const canLink = () => !!window.ipc && !!window.__KOKPIT_DEVICE__?.link
const KEY = ['kokpit', 'link'] as const
const ask = (r: Request) => call<LinkState>('ssh', r, 15_000)

export function useLink() {
  return useQuery({ queryKey: KEY, queryFn: () => ask({ do: 'status' }), enabled: canLink(), refetchInterval: (q) => (q.state.data?.wanted && !q.state.data.since ? 1000 : 5000), retry: false })
}
export function useLinkAction(t: TFn) {
  const qc = useQueryClient()
  return useMutation({ mutationFn: ask, onSuccess: (s) => qc.setQueryData(KEY, s), onError: (e) => toast.error(t('kok.link.failed'), errorMessage(e)) })
}

// ---- VS Code ---------------------------------------------------------------------------------------------------------
export type ListedModel = { id: string; context: number; via: string; tools: boolean }
const VSCODE_MS = 60_000
const quiet = { noAuthRedirect: true }
let applied: { done: string; installed: boolean; error: string } = { done: '', installed: true, error: '' }
const subs = new Set<() => void>()
const setApplied = (next: Partial<typeof applied>) => {
  applied = { ...applied, ...next }
  subs.forEach((f) => f())
}
/** What this app last wrote into VS Code (`done`: the list, as JSON). */
export const useApplied = () => useSyncExternalStore((f) => (subs.add(f), () => void subs.delete(f)), () => applied)

export async function applyVscode() {
  if (!canLink()) return
  try {
    const { models } = await api.get<{ models: ListedModel[] }>('/api/kokpit/vscode', undefined, quiet)
    const done = JSON.stringify(models)
    if (done === applied.done && !applied.error) return
    const { installed } = await call<{ installed: boolean }>('vscode', { models })
    setApplied({ done, installed, error: '' })
  } catch (e) {
    setApplied({ error: errorMessage(e) }) // signed out, the server away or VS Code writing: tried again next time
  }
}
/** Called once by main.tsx in the Windows app. */
export function startVscode() {
  void applyVscode()
  window.setInterval(() => void applyVscode(), VSCODE_MS)
}

export const vscodeKey = ['kokpit', 'vscode'] as const
export const makeModel = (b: { model: string; context: number; name?: string; vscode: boolean }) =>
  api.post<{ result: string; context: number }>('/api/kokpit/models', b).then(async (r) => (await applyVscode(), r))
export const thousands = (tokens: number) => Math.floor(tokens / 1024)

/** A model an adviser prepared: made once the owner says yes. */
export async function askModel(a: Extract<TalkAction, { do: 'model' }>, t: TFn) {
  const what = t(a.copy ? 'kok.make.copy' : 'kok.make.use', { result: a.result, n: thousands(a.context) })
  if (!(await confirm({ title: t('kok.make.title', { model: a.model }), description: a.vscode ? `${what} ${t('kok.make.vscode')}` : what, confirmText: t('kok.make.go') }))) return
  try {
    const r = await makeModel({ model: a.model, context: a.context, name: a.name, vscode: a.vscode })
    toast.success(t('kok.make.done', { result: r.result }))
  } catch (e) {
    toast.error(t('kok.make.failed'), errorMessage(e))
  }
}

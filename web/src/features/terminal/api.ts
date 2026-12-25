// Terminals of the web app (server: maxxing/terminal.py, api/term.py). Off by default (Settings -> Features ->
// Terminal, password asked again); a drawer under a session's conversation (TermDrawer.tsx), never for agents.
import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'

type TermInfo = { id: string; cwd: string; title: string; started: number; last: number; alive: boolean; clients: number }
type TermState = { enabled: boolean; terms: TermInfo[]; max: number }

export const termKey = ['term'] as const

export function useTermState(enabled = true) {
  return useQuery({ queryKey: termKey, queryFn: termApi.state, enabled, staleTime: 5_000 })
}

export const termApi = {
  state: () => api.get<TermState>('/api/term'),
  enable: (password: string) => api.post<{ enabled: boolean }>('/api/term/enable', { password }),
  disable: () => api.post<{ enabled: boolean; closed: number }>('/api/term/disable', {}),
  open: (cwd: string, cols: number, rows: number, native?: { harness: string; model: string; session?: string }, pc = '') => api.post<TermInfo & { token: string }>('/api/term', { cwd, cols, rows, ...(pc ? { pc } : {}), ...(native ? { native_harness: native.harness, native_model: native.model, native_session: native.session ?? '' } : {}) }),
  token: (id: string) => api.post<{ token: string }>(`/api/term/${id}/token`, {}),
  close: (id: string) => api.del<{ ok: boolean }>(`/api/term/${id}`),
}

/** The tools the server opens on a model of its own (terminal.py NATIVE), and the names people know them by. */
export const NATIVE: Record<string, string> = {
  'claude-code': 'Claude Code', codex: 'Codex', copilot: 'Copilot', opencode: 'OpenCode', qwen: 'Qwen Code', pi: 'Pi + Oppi',
  'deepseek-harness': 'DeepSeek Harness', vibe: 'Mistral Vibe', hermes: 'Hermes',
}

export function termSocketUrl(id: string, token: string): string {
  const u = new URL(`/api/term/${id}/ws`, window.location.href)
  u.protocol = u.protocol === 'https:' ? 'wss:' : 'ws:'
  u.searchParams.set('token', token)
  return u.toString()
}

/** Agents never get a terminal: their sessions live in an agent folder. */
export const isAgentPath = (path: string) => /(^|\/)agents\//.test(path)

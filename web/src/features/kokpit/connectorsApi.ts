// Connectors page (server api/kokpit_connectors.py): the MCP catalogue, the Google account, Claude Code's plugins and
// skills, the import from Claude Code and Codex. In the Windows app, sign-in pages open in the browser and their return is
// caught by the app (apps/windows/src/hub.rs): nothing to paste.
import { useQuery } from '@tanstack/react-query'
import { api, seg } from '@/lib/api'
import { useMut } from '@/lib/queries/util'
import { call } from './appBridge'

export type Field = { name: string; en: string; fr: string; secret?: boolean }
export type Connector = {
  id: string
  name: string
  cat: string
  kind: 'remote' | 'local' | 'google' | 'url'
  auth?: 'oauth' | 'token' | 'none'
  token?: string
  help?: string
  fields?: Field[]
  en: string
  fr: string
  installed: boolean
  state: string | null
  server_id: string | null
}
export type GoogleState = { client: boolean; account: string | null; tools: string[]; redirect: string }
export type Plugin = { pluginId: string; name: string; description: string; marketplaceName: string; installCount?: number; installed: boolean }
export type InstalledPlugin = { id: string; version?: string; enabled: boolean; displayName?: string; summary?: string }
/** What a plugin adds, read in its folder; `known` false: it lives in another repository, not on this computer yet. */
type Part = { name: string; description?: string; target?: string }
export type PluginContents = {
  id: string; known: boolean; description: string; homepage: string; commands: Part[]; skills: Part[]; agents: Part[]; mcp: Part[]
  hooks: { event: string; matcher: string; message: string; command: string }[]
  /** it also draws in Claude Code's own window */
  draws: boolean
}
/** A server of the official MCP registry; `runs`: the command or the address it really uses. */
export type RegistryServer = { id: string; name: string; description: string; home: string; runs: string; local: boolean; installed: boolean; fields: { name: string; about: string; secret: boolean; required: boolean; default: string }[] }
export type Marketplace = { name: string; source?: string; url?: string; repo?: string }
/** `desktop`: a plugin of the Claude desktop app */
export type ImportKind = 'mcp' | 'skills' | 'marketplaces' | 'plugins' | 'desktop'
type ImportItem = { name?: string; id?: string; exists?: boolean; works_here?: boolean }
/** `no_plugins`: why this server cannot install plugins (no Claude Code), or "". */
export type ImportPreview = Record<ImportKind, ImportItem[]> & { no_plugins: string }
export type Bundle = { files: Record<string, string> }

const K = { all: ['kokpit', 'connectors'] as const, plugins: ['kokpit', 'plugins'] as const, skills: ['kokpit', 'skills'] as const }
const ROOT = '/api/kokpit/connectors'

export const useConnectors = () => useQuery({ queryKey: K.all, queryFn: () => api.get<{ connectors: Connector[]; google: GoogleState }>(ROOT) })
export const usePlugins = (on: boolean) =>
  useQuery({ queryKey: K.plugins, queryFn: () => api.get<{ installed: InstalledPlugin[]; available: Plugin[]; marketplaces: Marketplace[]; /** known by name, large: downloaded when asked for */ suggested?: { name: string; repo: string }[]; /** the first visit: the marketplaces are being downloaded */ loading?: boolean }>(`${ROOT}/plugins`), enabled: on, staleTime: 60_000, refetchInterval: (q) => (q.state.data?.loading ? 4000 : false) })
export const usePluginContents = (id: string) =>
  useQuery({ queryKey: [...K.plugins, 'contents', id], queryFn: () => api.get<PluginContents>(`${ROOT}/plugins/contents?id=${encodeURIComponent(id)}`), staleTime: 60_000 })
export const useRegistry = (q: string) =>
  useQuery({ queryKey: ['kokpit', 'registry', q], queryFn: () => api.get<{ servers: RegistryServer[] }>(`${ROOT}/registry?q=${encodeURIComponent(q)}`), enabled: q.length > 1, staleTime: 5 * 60_000, placeholderData: (old) => old })
export const useRegistryServer = (id: string) =>
  useQuery({ queryKey: ['kokpit', 'registry', 'one', id], queryFn: () => api.get<{ servers: RegistryServer[] }>(`${ROOT}/registry?id=${encodeURIComponent(id)}`), enabled: !!id, retry: false })
export const useRegistryInstall = () =>
  useMut((b: { id: string; values: Record<string, string>; runs: string }) => api.post<{ id?: string }>(`${ROOT}/registry`, b), { invalidate: [K.all, ['mcp'], ['kokpit', 'registry']] })
export const useSkillList = (on: boolean) => useQuery({ queryKey: K.skills, queryFn: () => api.get<{ skills: { name: string; description?: string; origin: string; path: string; hidden?: boolean }[]; /** names: those that came from elsewhere */ removable: string[] }>(`${ROOT}/skills`), enabled: on })
/** A skill of skills.sh; `id`: owner/repository/skill. */
export type FoundSkill = { id: string; name: string; source: string; installs: number; installed: boolean }
export const useSkillFind = (q: string) =>
  useQuery({ queryKey: [...K.skills, 'find', q], queryFn: () => api.get<{ skills: FoundSkill[] }>(`${ROOT}/skills/find?q=${encodeURIComponent(q)}`), enabled: q.length > 1, staleTime: 5 * 60_000, retry: false, placeholderData: (old) => old })
export const useSkillInstall = () => useMut((id: string) => api.post<{ name: string }>(`${ROOT}/skills/install`, { id }), { invalidate: [K.skills, ['skills']] })
export const useSkillRemove = () => useMut((name: string) => api.del(`${ROOT}/skills/${seg(name)}`), { invalidate: [K.skills, ['skills']] })

export const useInstallConnector = () =>
  useMut(({ id, values }: { id: string; values: Record<string, string> }) => api.post<{ id?: string; auth?: string }>(`${ROOT}/item/${seg(id)}`, { values }), { invalidate: [K.all, ['mcp']] })
export const useRemoveConnector = () => useMut((id: string) => api.del(`${ROOT}/item/${seg(id)}`), { invalidate: [K.all, ['mcp']] })
export const useGoogleClient = () => useMut((client: string) => api.put<GoogleState>(`${ROOT}/google/client`, { client }), { invalidate: [K.all] })
export const useGoogleForget = () => useMut(() => api.del(`${ROOT}/google`), { invalidate: [K.all, ['mcp']] })
export const googleStart = () => api.post<{ url: string; key: string; redirect: string }>(`${ROOT}/google/login`, { tools: [] })
export const googleFinish = (key: string, redirect: string) => api.post<GoogleState>(`${ROOT}/google/finish`, { key, redirect })

export const usePluginAction = () =>
  useMut(({ path, ...body }: { path: 'install' | 'uninstall' | 'enable' | 'marketplaces' } & Record<string, unknown>) => api.post(`${ROOT}/plugins/${path}`, body), {
    invalidate: [K.plugins, K.skills],
  })
export const useRemoveMarketplace = () => useMut((name: string) => api.del(`${ROOT}/plugins/marketplaces/${seg(name)}`), { invalidate: [K.plugins] })

export const importPreview = (bundle: Bundle | null) => api.post<ImportPreview>(`${ROOT}/import/preview`, bundle ? { bundle } : {})
export const importOne = (bundle: Bundle | null, kind: ImportKind, name: string) =>
  api.post<{ state: 'added' | 'updated' | 'same' | 'kept' | 'reserved' }>(`${ROOT}/import/one`, { kind, name, ...(bundle && { bundle }) })

/** In the Windows app: the sign-in page in the browser, and the address it comes back to, caught here. */
export const inApp = () => typeof window !== 'undefined' && !!window.ipc
export async function signInHere(url: string, redirect: string): Promise<string> {
  const back = call<{ url: string }>('catch', { redirect }, 16 * 60_000)
  await call('open', { url })
  return (await back).url
}
/** What Claude Code and Codex keep on this PC (an app from before 1.0 has no `skills`: it sent every file at once; from
 *  before 1.1, no `desktop`). */
export const readPc = () => call<Bundle & { skills?: string[]; desktop?: string[] }>('claude', {})
export const readPcOne = (one: { skill: string } | { plugin: string }) => call<Bundle>('claude', one)

// Connectors page (server api/kokpit_connectors.py): the MCP catalogue, the Google account, Claude Code's plugins and
// skills, the import from Claude Code. In the Windows app, sign-in pages open in the browser and their return is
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
export type Marketplace = { name: string; source?: string; url?: string; repo?: string }
export type ImportItem = { name?: string; id?: string; exists: boolean; works_here?: boolean; target?: string; origin?: string; description?: string; source?: string }
export type ImportPreview = { from: string; mcp: ImportItem[]; skills: ImportItem[]; marketplaces: ImportItem[]; plugins: ImportItem[] }
export type Bundle = { files: Record<string, string> }

const K = { all: ['kokpit', 'connectors'] as const, plugins: ['kokpit', 'plugins'] as const, skills: ['kokpit', 'skills'] as const }
const ROOT = '/api/kokpit/connectors'

export const useConnectors = () => useQuery({ queryKey: K.all, queryFn: () => api.get<{ connectors: Connector[]; google: GoogleState }>(ROOT) })
export const usePlugins = (on: boolean) =>
  useQuery({ queryKey: K.plugins, queryFn: () => api.get<{ installed: InstalledPlugin[]; available: Plugin[]; marketplaces: Marketplace[] }>(`${ROOT}/plugins`), enabled: on, staleTime: 60_000 })
export const useSkillList = (on: boolean) => useQuery({ queryKey: K.skills, queryFn: () => api.get<{ skills: { name: string; description?: string; origin: string; path: string; hidden?: boolean }[] }>(`${ROOT}/skills`), enabled: on })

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
export const importApply = (bundle: Bundle | null, pick: Record<string, string[]>) =>
  api.post<Record<string, string[]>>(`${ROOT}/import/apply`, bundle ? { bundle, pick } : { pick })

/** In the Windows app: the sign-in page in the browser, and the address it comes back to, caught here. */
export const inApp = () => typeof window !== 'undefined' && !!window.ipc
export async function signInHere(url: string, redirect: string): Promise<string> {
  const back = call<{ url: string }>('catch', { redirect }, 16 * 60_000)
  await call('open', { url })
  return (await back).url
}
export const readPcClaude = () => call<Bundle>('claude', {})

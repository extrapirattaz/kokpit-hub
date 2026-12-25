import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import type { ChatModels, EngineCatalog, EngineImpact, EnginesState, ProvidersState } from '../types'
import { useMut } from './util'

// Engines (api/engines.py): ONE active engine for the whole of Harness; a session may run on another one it chose
// (Session.engine_choice, the model picker). The bus topic `engines` refreshes every key
// below (BUS_KEYS), the providers' too.
const engineKeys = {
  all: ['engines'] as const,
  state: ['engines', 'state'] as const,
  models: (id: string) => ['engines', 'models', id] as const,
  catalog: (id: string) => ['engines', 'catalog', id] as const,
  impact: (id: string) => ['engines', 'impact', id] as const,
  providers: ['engines', 'providers'] as const,
}

export function useEngines(enabled = true) {
  return useQuery({ queryKey: engineKeys.state, queryFn: () => api.get<EnginesState>('/api/engines'), enabled, staleTime: 30_000,
    select: (s) => ({ ...s, engines: s.engines.filter((e) => e.id !== 'maxxing-code') }) })
}

/** The active engine's row of the matrix (what the chat offers is read from it, never from its id). */
export function useActiveEngine() {
  const { data } = useEngines()
  const id = data?.active || data?.default || ''
  return { id, caps: data?.engines.find((e) => e.id === id) || null }
}

/** The engine a session's next turns run on: its own choice (Session.engine_choice, a new session's pick) while the
 *  server knows it, else the active one. `own`: it is the session's choice, not Harness's engine. */
export function useSessionEngine(choice?: string | null) {
  const { data } = useEngines()
  const active = data?.active || data?.default || ''
  const picked = (choice && data?.engines.find((e) => e.id === choice && e.status !== 'planned')) || null
  const id = picked ? picked.id : active
  return { id, caps: picked || data?.engines.find((e) => e.id === id) || null, own: !!picked && picked.id !== active, active }
}

export type EngineSettingsPatch = { model?: string; small_model?: string; favorites?: string[] }

/** `engine`: switch the whole of Harness (409 not_ready); `settings`: an engine's models and favourites. */
export function useSaveEngines() {
  return useMut((b: { engine?: string; auto_update?: boolean; settings?: Record<string, EngineSettingsPatch>; fallback?: string[] }) => api.put<EnginesState>('/api/engines', b), { invalidate: [engineKeys.all] })
}

/** Install (or move to) the pinned version: a download of a few minutes. */
export function useInstallEngine() {
  return useMut((id: string) => api.post<EnginesState>(`/api/engines/${encodeURIComponent(id)}/install`, {}), { invalidate: [engineKeys.all] })
}

/** Its publisher's newest version: it takes the place of the one in use only if it does a whole turn (502 not_compatible). */
export function useUpdateEngine() {
  return useMut((id: string) => api.post<EnginesState>(`/api/engines/${encodeURIComponent(id)}/update`, {}), { invalidate: [engineKeys.all] })
}

/** One whole turn of the version installed (seconds): `update.tested`. */
export function useCheckEngine() {
  return useMut((id: string) => api.post<EnginesState>(`/api/engines/${encodeURIComponent(id)}/check`, {}), { invalidate: [engineKeys.all] })
}

/** The chat's model list (composer, new session, Telegram): the active engine's, or `engine`'s. */
export function useChatModels(engine?: string) {
  const { data: st } = useEngines()
  const id = engine || st?.active || ''
  return useQuery({
    queryKey: engineKeys.models(id),
    queryFn: () => api.get<ChatModels>(`/api/engines/models?engine=${encodeURIComponent(id)}`),
    enabled: !!id,
    staleTime: 60_000,
  })
}

export function useEngineCatalog(engine: string, enabled: boolean) {
  return useQuery({
    queryKey: engineKeys.catalog(engine),
    queryFn: () => api.get<EngineCatalog>(`/api/engines/${encodeURIComponent(engine)}/catalog`),
    enabled,
    staleTime: 10 * 60_000,
  })
}

export function useEngineImpact(engine: string, enabled: boolean) {
  return useQuery({ queryKey: engineKeys.impact(engine), queryFn: () => api.get<EngineImpact>(`/api/engines/${encodeURIComponent(engine)}/impact`), enabled })
}

export function useProviders(usage = false) {
  return useQuery({ queryKey: [...engineKeys.providers, usage], queryFn: () => api.get<ProvidersState>(`/api/providers${usage ? '?usage=1' : ''}`), staleTime: 30_000 })
}

export function useSaveProvider() {
  return useMut((b: { id: string; key: string }) => api.put<ProvidersState>(`/api/providers/${encodeURIComponent(b.id)}`, { key: b.key }), { invalidate: [engineKeys.all] })
}

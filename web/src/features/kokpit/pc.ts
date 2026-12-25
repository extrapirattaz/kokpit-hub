// The harnesses of the owner's Windows computers ("Windows harness"): the app of a computer carries the program that
// runs them (apps/windows/src/harness.rs), the server knows which ones it has (server/maxxing/devices/runs.py).
import { useQuery } from '@tanstack/react-query'
import { api, seg } from '@/lib/api'
import { useDevices, useWorkspace } from '@/lib/queries'
import { useMut } from '@/lib/queries/util'
import type { Device, DeviceInvite, DevicesStatus } from '@/lib/types'
import { useUI } from '@/stores/ui'
import { useMachines } from './api'
import { call } from './appBridge'

type Harnesses = { harnesses: Record<string, { argv: string[]; version: string }> }
const harnessKey = (id: string) => ['kokpit', 'pc', id] as const
const hereKey = ['kokpit', 'here'] as const
const ASK_MS = 10 * 60_000 // the person reads and answers the app's own window
const ONLINE_MS = 20_000
const LOOK_AFTER_MS = 5_000

/** This page runs in the Windows app of a computer whose harnesses the Hub can use. */
export const inApp = () => !!window.ipc && !!window.__KOKPIT_DEVICE__?.harness

/** The computers whose harnesses this Hub may use. */
export function usePcs(): Device[] {
  const { data } = useDevices()
  return (data?.devices || []).filter((d) => d.confirmed && d.caps.includes('run'))
}

/** The device this computer is, '' until its person allowed it. */
export function useHere() {
  return useQuery({ queryKey: hereKey, queryFn: async () => (await call<{ device: string }>('harness', { do: 'state' })).device, enabled: inApp(), staleTime: Infinity })
}

export function usePcHarnesses(id = '') {
  return useQuery({ queryKey: harnessKey(id), queryFn: async () => (await api.get<Harnesses>(`/api/devices/${seg(id)}/harnesses`)).harnesses, enabled: !!id, staleTime: 60_000 })
}

/** Downloads a harness on a computer: a few minutes. */
export function useInstallOnPc(id: string) {
  return useMut((engine: string) => api.post<Harnesses>(`/api/devices/${seg(id)}/harnesses`, { engine }), { invalidate: [harnessKey(id)] })
}

/** This computer among the Hub's, once its person said yes in the app's own window: its device id. */
export async function linkHere(): Promise<string> {
  const { device } = await call<{ device: string }>('harness', { do: 'state' })
  const known = await api.get<DevicesStatus>('/api/devices')
  if (device && known.devices.some((d) => d.id === device && d.confirmed)) return device
  if (!known.feature) await api.put('/api/settings', { devices_feature: true })
  const { code } = await api.post<DeviceInvite>('/api/devices/invites', { os: 'windows' })
  const made = (await call<{ device: string }>('harness', { do: 'pair', code, lang: useUI.getState().language }, ASK_MS)).device
  await api.post(`/api/devices/${seg(made)}/confirm`, { ok: true })
  await api.put(`/api/devices/${seg(made)}`, { scope: [] }) // for the harnesses only: no agent drives this computer
  const until = Date.now() + ONLINE_MS
  while (Date.now() < until && !(await api.get<DevicesStatus>('/api/devices')).devices.some((d) => d.id === made && d.online)) await new Promise((r) => setTimeout(r, 500))
  await api.get(`/api/devices/${seg(made)}/harnesses`, { look: true })
  return made
}
export function useLinkHere() {
  return useMut(linkHere, { invalidate: [hereKey, ['devices'], ['kokpit', 'pc']] })
}

/** This computer's harnesses are no longer the Hub's to use. */
export function useUnlinkHere() {
  return useMut(
    async (device: string) => {
      await call('harness', { do: 'off' })
      await api.del(`/api/devices/${seg(device)}`)
    },
    { invalidate: [hereKey, ['devices'], ['kokpit', 'pc']] },
  )
}

/** Called once by main.tsx in the Windows app: connects again what was allowed, then looks at what is installed now. */
export async function startHarness() {
  const { device } = await call<{ device: string }>('harness', { do: 'state' }).catch(() => ({ device: '' }))
  if (device) setTimeout(() => void api.get(`/api/devices/${seg(device)}/harnesses`, { look: true }, { noAuthRedirect: true }).catch(() => undefined), LOOK_AFTER_MS)
}

/** The place of the conversations without a project: the one that has a folder on a computer for them. */
export const LOOSE = 'projects/general/topics/inbox'

/** Where a conversation of `path` can run: on this server, or on the computer that has its project's folder. */
export function usePlace(path: string) {
  const { data: ws } = useWorkspace()
  const { data: machines } = useMachines()
  const pcs = usePcs()
  const project = ws?.projects.find((p) => p.name === /^projects\/([^/]+)/.exec(path || LOOSE)?.[1])
  const pc = pcs.find((d) => d.id === project?.pc?.device)
  const { data: found } = usePcHarnesses(pc?.id)
  return {
    project,
    pc,
    /** "Ubuntu", "Debian"... */
    os: machines?.machines.find((m) => m.key === 'here')?.os?.split(' ')[0] || 'Linux',
    /** The harnesses installed on that computer. */
    engines: Object.keys(found || {}),
    offered: !!project && (!!pc || pcs.length > 0 || inApp()),
  }
}

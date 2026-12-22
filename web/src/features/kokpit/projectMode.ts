// The two modes of Kokpit: Normal (every project, as always) and Project (one project at a time, several kept open as
// tabs: ModeBar.tsx). In Project mode the pages show that project only, through the same filter as the Windows layout's
// (features/desktop/focus.ts `useFocusProject`). The address says which one is asked (projectRules.ts `modeAt`), so Back, a link to a
// session of another project and a tab all go the same way; each tab comes back where it was left. Kept on this device.
import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import { useDesktopOn } from '@/features/desktop/on'
import type { Mode } from './projectRules'

type Asked = { what: 'project' | 'agent' | 'settings'; project: string }
type State = Mode & {
  tabs: string[]
  /** where each project was left */
  urls: Record<string, string>
  normalUrl: string
  /** the window open over the page (ProjectWindows.tsx) */
  asked: Asked | null
  ask: (asked: Asked | null) => void
  apply: (to: Mode) => void
  close: (project: string) => void
  remember: (url: string) => void
}

export const useProjectMode = create<State>()(
  persist(
    (set) => ({
      on: false,
      active: '',
      tabs: [],
      urls: {},
      normalUrl: '/',
      asked: null,
      ask: (asked) => set({ asked }),
      apply: (to) =>
        set((s) => (to.on ? { on: true, active: to.active, tabs: to.active && !s.tabs.includes(to.active) ? [...s.tabs, to.active] : s.tabs } : { on: false })),
      close: (project) =>
        set((s) => {
          const { [project]: _gone, ...urls } = s.urls
          return { tabs: s.tabs.filter((x) => x !== project), urls, active: s.active === project ? '' : s.active }
        }),
      remember: (url) => set((s) => (!s.on ? { normalUrl: url } : s.active ? { urls: { ...s.urls, [s.active]: url } } : {})),
    }),
    { name: 'kokpit-project-mode', partialize: ({ on, active, tabs, urls, normalUrl }) => ({ on, active, tabs, urls, normalUrl }) },
  ),
)

/** Project mode is on (the Windows layout has its own project filter instead). */
export function useInProjectMode(): boolean {
  const on = useProjectMode((s) => s.on)
  return !useDesktopOn() && on
}

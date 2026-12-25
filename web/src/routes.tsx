// THE route table. To add a page:
//   1. create src/pages/<name>/index.tsx with `export default function XxxPage()` rendering <Page …>
//   2. add an entry below with `lazy: page(() => import('./pages/<name>'))` (code-split chunk); add the dictionary
//      groups it shows (i18n/groups.ts) as a 2nd argument, e.g. `page(() => import('./pages/tasks'), ['tasks'])`
//   3. if it belongs in the primary nav, add it to components/shell/nav.ts (sidebar, tab bar, palette, g-shortcut)
// Feature pages own their sub-paths (`sessions/*`): use nested <Routes> inside the page or add `children` here.
import * as React from 'react'
import { createBrowserRouter, Navigate, type RouteObject } from 'react-router'
import type { QueryClient } from '@tanstack/react-query'
import { AppShell } from '@/components/shell/AppShell'
import { RouteError, NotFound } from '@/components/shell/RouteError'
import { Root, AuthLayoutFallback } from '@/pages/Root'
import { prefetchPageData } from '@/pages/pageData'
import { withGroups } from '@/i18n'
import type { Group } from '@/i18n/groups'

type PageModule = { default: React.ComponentType }
const page = (load: () => Promise<PageModule>, groups: Group[] = []) => async () => ({ Component: (await withGroups(groups, load)()).default })

let client: QueryClient | null = null

const routes: RouteObject[] = [
  {
    Component: Root,
    errorElement: <RouteError />,
    HydrateFallback: AuthLayoutFallback,
    children: [
      { path: 'setup', lazy: page(() => import('./pages/auth/Setup'), ['auth']) },
      { path: 'login', lazy: page(() => import('./pages/auth/Login'), ['auth']) },
      { path: 'welcome', lazy: page(() => import('./pages/onboarding'), ['auth', 'settings', 'engines', 'kokpit']) },
      {
        Component: AppShell,
        errorElement: <RouteError />,
        // Starts the page's requests with its chunk download (not after it): see pages/pageData.ts.
        loader: ({ request }) => {
          const url = new URL(request.url)
          if (client) prefetchPageData(client, url.pathname, url.search)
          return null
        },
        // Again on a page change, or on a new file path (other query changes are the page's own business).
        shouldRevalidate: ({ currentUrl, nextUrl }) =>
          currentUrl.pathname !== nextUrl.pathname || (nextUrl.pathname === '/files' && currentUrl.search !== nextUrl.search),
        children: [
          { index: true, lazy: page(() => import('./pages/dashboard')) },
          { path: 'chat', lazy: page(() => import('./features/kokpit/TalkPage'), ['kokpit', 'composer', 'agents']) },
          { path: 'sessions/*', lazy: page(() => import('./pages/sessions'), ['files', 'engoff', 'pcolor', 'kokpit']) },
          { path: 'project/:name?', lazy: page(() => import('./features/kokpit/ProjectPage'), ['kokpit', 'agents']) },
          { path: 'infinite', lazy: page(() => import('./features/infinite/InfinitePage'), ['infinite']) },
          { path: 'mixte', lazy: page(() => import('./features/kokpit/MixtePage'), ['kokpit', 'agents']) },
          // the list of agents + the selected agent / one of its runs (the session column needs the files texts)
          { path: 'agents/*', lazy: page(() => import('./features/agents/AgentsLayout'), ['agents', 'tasks', 'files']) },
          { path: 'advisers', lazy: page(() => import('./features/kokpit/AdvisersPage'), ['kokpit', 'composer', 'agents']) },
          { path: 'people', lazy: page(() => import('./features/kokpit/PeoplePage'), ['kokpit']) },
          { path: 'machines', lazy: page(() => import('./features/kokpit/MachinesPage'), ['kokpit']) },
          { path: 'overview', lazy: page(() => import('./features/kokpit/OverviewPage'), ['kokpit']) },
          { path: 'connection', lazy: page(() => import('./features/kokpit/ConnectionPage'), ['kokpit']) },
          { path: 'connectors', lazy: page(() => import('./features/kokpit/ConnectorsPage'), ['kokpit', 'settings']) },
          { path: 'local-models', lazy: page(() => import('./features/localModels/LocalModelsPage'), ['local', 'kokpit']) },
          { path: 'files/*', lazy: page(() => import('./pages/files'), ['files', 'media', 'ctext', 'docs']) },
          { path: 'git', lazy: page(() => import('./features/git/GitPage'), ['git']) },
          { path: 'feed', lazy: page(() => import('./pages/feed'), ['team']) },
          // pages of before that are gone: their old links land on the home page (or on People for the team)
          ...['jarvis', 'tasks/*', 'crons/*', 'infra', 'mail/*', 'docs/*', 'x/*', 'browser'].map((path) => ({ path, element: <Navigate to="/" replace /> })),
          { path: 'team', element: <Navigate to="/people" replace /> },
          { path: 'settings/:section?', lazy: page(() => import('./pages/settings'), ['settings', 'auth', 'show', 'tasks', 'team', 'vmode', 'engines', 'listen', 'kokpit']) },
          { path: '*', Component: NotFound },
        ],
      },
    ],
  },
]

/** The pages of the app shell (the children of the AppShell route above), as plain routes: what a window of the
 *  Windows layout renders at its own address (features/desktop/Desktop.tsx, `useRoutes(pageRoutes, location)`).
 *  Derived from the table, so a page added there is a window too; its chunk comes through React.lazy. */
export const pageRoutes: RouteObject[] = (routes[0].children!.find((r) => r.Component === AppShell)!.children || []).map((r) => {
  if (!r.lazy) return r
  const load = r.lazy as () => Promise<{ Component: React.ComponentType }>
  const Component = React.lazy(async () => ({ default: (await load()).Component }))
  return r.index ? { index: true, Component } : { path: r.path, Component }
})

export function createAppRouter(qc: QueryClient) {
  client = qc
  return createBrowserRouter(routes)
}

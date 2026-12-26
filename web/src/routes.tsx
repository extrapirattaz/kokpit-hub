// THE route table. To add a page:
//   1. create src/pages/<name>/index.tsx with `export default function XxxPage()` rendering <Page …>
//   2. add an entry below with `lazy: page(() => import('./pages/<name>'))` (code-split chunk); add the dictionary
//      groups it shows (i18n/groups.ts) as a 2nd argument, e.g. `page(() => import('./pages/tasks'), ['tasks'])`
//   3. if it belongs in the primary nav, add it to components/shell/nav.ts (sidebar, tab bar, palette, g-shortcut)
// Feature pages own their sub-paths (`sessions/*`): use nested <Routes> inside the page or add `children` here.
import * as React from 'react'
import { createBrowserRouter, Navigate, useLocation, type RouteObject } from 'react-router'
import type { QueryClient } from '@tanstack/react-query'
import { AppShell } from '@/components/shell/AppShell'
import { RouteError, NotFound } from '@/components/shell/RouteError'
import { Root, AuthLayoutFallback } from '@/pages/Root'
import { prefetchPageData } from '@/pages/pageData'
import { withGroups } from '@/i18n'
import type { Group } from '@/i18n/groups'

type PageModule = { default: React.ComponentType }
/** A page that has tabs (Home, Agents): the row of tabs above it takes the top safe area in its place. */
const tab = (load: () => Promise<PageModule>, groups: Group[] = [], of: '/' | '/agents' = '/') =>
  page(async () => {
    const [{ default: Page }, { PageTabs }] = await Promise.all([load(), import('@/components/shell/PageTabs')])
    return { default: () => (<><PageTabs of={of} /><div className="contents" style={{ '--safe-top': '0px' } as React.CSSProperties}><Page /></div></>) }
  }, groups)
const page = (load: () => Promise<PageModule>, groups: Group[] = []) => async () => ({ Component: (await withGroups(groups, load)()).default })

const ChatHistory = React.lazy(withGroups(['kokpit', 'composer', 'agents'], () => import('./features/kokpit/TalkPage')))
const ChatWorkspace = React.lazy(withGroups(['files', 'engoff', 'pcolor', 'kokpit'], () => import('./pages/sessions')))
function ChatRoute() {
  const { search } = useLocation()
  return new URLSearchParams(search).get('c') ? <ChatHistory /> : <ChatWorkspace />
}
function SessionsRedirect() {
  const { pathname, search, hash, state } = useLocation()
  return <Navigate replace state={state} to={{ pathname: pathname.replace(/^\/sessions/, '/chat'), search, hash }} />
}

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
          { index: true, lazy: tab(() => import('./pages/dashboard'), ['kokpit']) },
          // the chats from before Chat and Work became one (?c=<id>), and the direct answers of a model without tools
          { path: 'chat/*', Component: ChatRoute },
          { path: 'sessions/*', Component: SessionsRedirect },
          { path: 'project/:name?', lazy: tab(() => import('./features/kokpit/ProjectPage'), ['kokpit', 'agents']) },
          { path: 'infinite', lazy: page(() => import('./features/infinite/InfinitePage'), ['infinite']) },
          { path: 'mixte', lazy: tab(() => import('./features/kokpit/MixtePage'), ['kokpit', 'agents'], '/agents') },
          // the list of agents + the selected agent / one of its runs (the session column needs the files texts)
          { path: 'agents/*', lazy: tab(() => import('./features/agents/AgentsLayout'), ['agents', 'tasks', 'files'], '/agents') },
          { path: 'people', lazy: page(() => import('./features/kokpit/PeoplePage'), ['kokpit']) },
          { path: 'machines', lazy: tab(() => import('./features/kokpit/MachinesPage'), ['kokpit']) },
          { path: 'debug', lazy: page(() => import('./features/kokpit/DebugPage'), ['kokpit']) },
          { path: 'connection', lazy: tab(() => import('./features/kokpit/ConnectionPage'), ['kokpit']) },
          { path: 'connectors', lazy: page(() => import('./features/kokpit/ConnectorsPage'), ['kokpit', 'settings']) },
          { path: 'local-models', lazy: page(() => import('./features/localModels/LocalModelsPage'), ['local', 'kokpit']) },
          { path: 'files/*', lazy: tab(() => import('./pages/files'), ['files', 'media', 'ctext', 'docs']) },
          { path: 'git', lazy: tab(() => import('./features/git/GitPage'), ['git']) },
          { path: 'feed', lazy: page(() => import('./pages/feed'), ['team']) },
          // pages of before that are gone: their old links land on the home page (or on People for the team)
          ...['jarvis', 'tasks/*', 'crons/*', 'infra', 'mail/*', 'docs/*', 'x/*', 'browser', 'overview'].map((path) => ({ path, element: <Navigate to="/" replace /> })),
          { path: 'team', element: <Navigate to="/people" replace /> },
          { path: 'advisers', element: <Navigate to="/agents" replace /> },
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

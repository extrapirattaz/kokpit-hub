// What reaches the owner (GET /api/kokpit/news: an agent's answer, a notification), on every page of the Hub
// (Settings -> Alerts, on by default):
// - away (tab hidden or window not focused): a system notification. The Windows app shows its own (its window
//   refuses the web one): every piece goes to op "notify" on window.ipc, the app shows it when its window is
//   minimized or behind, and a click on it sends {kind: "open", path} back. A browser shows its Notification. The
//   Android app rings by itself (MainActivity.Watch), so its page only gets the banner;
// - here: a banner with Open, unless that page is already on screen.
// The feed and the agents list (kept fresh by the global bus) say when to look; nothing goes through a push service.
import * as React from 'react'
import { useNavigate } from 'react-router'
import { api } from '@/lib/api'
import { useAgents, useFeed, useSettings } from '@/lib/queries'
import { useUI } from '@/stores/ui'
import { useT } from '@/i18n'
import { toast } from '@/components/ui'
import { ask, newId, onAppMessage } from '@/features/kokpit/appBridge'
import { onScreen, playChime, showSystemNotification } from './useDoneNotifier'

type News = { now: number; items: { key: string; at: number; title: string; body: string; url: string }[] }

/** At most this many system notifications per look (the rest stays in the notifications and the agents' threads). */
const RING_MAX = 3
const hubPage = (p: unknown): p is string => typeof p === 'string' && p.startsWith('/') && !p.startsWith('//')

export function useNewsNotifier() {
  const t = useT()
  const navigate = useNavigate()
  const on = useUI((s) => s.notifyAgents)
  const { data: s } = useSettings()
  const feed = useFeed()
  const agents = useAgents(on && !!s?.agents_page)
  const since = React.useRef(0)
  const busy = React.useRef(false)
  const again = React.useRef(false)

  const ring = React.useCallback(
    (items: News['items']) => {
      const away = document.hidden || !document.hasFocus()
      for (const n of items.slice(-RING_MAX)) {
        const open = () => navigate(n.url)
        const at = new URL(n.url, location.origin)
        const sid = at.searchParams.get('session')
        const shown = sid ? onScreen(sid) : location.pathname === at.pathname
        const banner = () => shown || toast.action(n.title, n.body.slice(0, 160), { label: t('notify.open'), onClick: open })
        // the Windows app gets each one: it alone knows whether its window is minimized or behind another
        if (window.ipc) ask({ op: 'notify', id: newId(), title: n.title, body: n.body, url: n.url })
        if (!away) banner()
        else if (!window.ipc && !showSystemNotification(n.title, n.body, open, `mx-news-${n.key}`, n.url)) banner()
      }
      if (items.length && useUI.getState().notifySound) playChime()
    },
    [navigate, t],
  )

  const look = React.useCallback(async () => {
    if (busy.current) {
      again.current = true
      return
    }
    busy.current = true
    try {
      do {
        again.current = false
        const r = await api.get<News>(`/api/kokpit/news?since=${since.current}`)
        const first = !since.current
        since.current = r.now
        if (!first) ring(r.items.filter((n) => hubPage(n.url)))
      } while (again.current)
    } catch {
      /* the server is away: the next change of the feed or of the agents looks again */
    } finally {
      busy.current = false
    }
  }, [ring])

  React.useEffect(() => {
    if (on) void look()
    else since.current = 0 // on again later: start from then, old news never ring
  }, [on, look, feed.dataUpdatedAt, agents.dataUpdatedAt])

  // the Windows app: its notification was clicked
  React.useEffect(() => onAppMessage((m) => m.kind === 'open' && hubPage(m.path) && navigate(m.path)), [navigate])
}

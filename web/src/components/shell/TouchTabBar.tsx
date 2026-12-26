// Touch layout (phones, tablets - html[data-compact]): the tab bar at the bottom of every screen - Home, Chat,
// Agents, People and Menu (a drawer with the switch Normal / Project / Infinite and every page of the computer sidebar, Settings included). The ☰ at the top left of a
// page still opens that page's list. Hidden while the on-screen keyboard is up (globals.css .mx-tabbar).
import * as React from 'react'
import { useLocation, useNavigate } from 'react-router'
import { Bot, FolderOpen, LayoutDashboard, Menu, MessageCircle, UsersRound } from 'lucide-react'
import { useHealth } from '@/lib/queries'
import { cn } from '@/lib/utils'
import { useLang, useT, type TKey } from '@/i18n'
import { CountBadge, CountDot } from '@/components/ui'
import { Drawer, DrawerContent, DrawerTitle } from '@/components/ui/drawer'
import { ModeSwitch } from '@/features/kokpit/ModeBar'
import { useInProjectMode } from '@/features/kokpit/projectMode'
import { tabOf, useNav, useSessionBadge } from './nav'
import { pageListId } from './PageList'
import { healthTone, StatusBlock } from './HealthIndicator'
import { UpdateIndicator, usePendingUpdate } from './UpdateIndicator'
import { useTouchNav } from './TouchNav'

const under = (path: string, to: string) => (to === '/' ? path === '/' : path === to || path.startsWith(to + '/'))

const TABS: { to: string; label: TKey; icon: React.ElementType; testid: string }[] = [
  { to: '/', label: 'nav.home', icon: LayoutDashboard, testid: 'tab-home' },
  { to: '/chat', label: 'nav.chat', icon: MessageCircle, testid: 'tab-sessions' },
  { to: '/agents', label: 'nav.agents', icon: Bot, testid: 'tab-agents' },
  { to: '/people', label: 'nav.people', icon: UsersRound, testid: 'tab-people' },
]
/** Project mode: the first tab opens the project's page (ModeBar sends `/` there), the files take the place of People. */
const PROJECT_TABS: typeof TABS = [{ ...TABS[0], label: 'shell.mode.project' }, TABS[1], TABS[2], { to: '/files', label: 'nav.files', icon: FolderOpen, testid: 'tab-files' }]

const tabClass =
  'relative flex h-12 min-w-0 flex-1 flex-col items-center justify-center gap-0.5 pt-2 pb-0.5 text-[11px] font-medium text-muted-foreground outline-none transition-colors active:text-foreground focus-visible:text-foreground [&>svg]:size-[22px] [&>svg]:[stroke-width:1.7]'

function Tab({ label, icon: Icon, active, onClick, badge, testid }: { label: TKey; icon: React.ElementType; active?: boolean; onClick: () => void; badge?: React.ReactNode; testid: string }) {
  const t = useT()
  return (
    <button type="button" onClick={onClick} aria-current={active ? 'page' : undefined} data-testid={testid} data-tour={testid} className={cn(tabClass, active && 'text-foreground [&>svg]:text-primary [&>svg]:[stroke-width:2]')}>
      <Icon />
      <span className="max-w-full truncate">{t(label)}</span>
      {badge && <span className="absolute top-0.5 left-1/2 ml-2">{badge}</span>}
    </button>
  )
}

export function TouchTabBar({ shell }: { shell?: boolean }) {
  const t = useT()
  const lang = useLang()
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const pages = useNav()
  const inProject = useInProjectMode()
  const [menu, setMenu] = React.useState(false)
  const { unread, running, errors } = useSessionBadge()
  React.useEffect(() => setMenu(false), [pathname])   // Android's Back changes the page: the menu closes with it
  // an update waits or the server needs attention: a dot on Menu (Settings is in it)
  const pending = usePendingUpdate()
  const { data: h } = useHealth()
  const tone = healthTone(h)
  const alert = pending ? 'bg-primary' : tone === 'error' ? 'bg-destructive' : tone === 'warn' ? 'bg-warning' : null
  // the page already open: its tab opens its list (the drawer's second level), else the tab opens the page
  const go = (to: string) => () => {
    setMenu(false)
    if (!under(pathname, to)) return navigate(to)
    if (to === '/chat') useTouchNav.getState().setPanel('sessions')
    else if (pageListId()) useTouchNav.getState().setPanel('list')
  }
  const sessionsBadge = unread > 0 ? <CountBadge count={unread} tone={errors ? 'error' : 'unread'} className="ring-2 ring-background" /> : running > 0 ? <CountDot tone="running" /> : null
  return (
    <nav aria-label={t('shell.navigation')} data-testid="touch-tabbar" data-tour="touch-tabbar" data-shell={shell || undefined} className="mx-tabbar flex shrink-0 items-stretch border-t border-border bg-background/95 pr-[var(--safe-right)] pb-[var(--mx-tabbar-pb)] pl-[var(--safe-left)]">
      {(inProject ? PROJECT_TABS : TABS).map((tab) => (
        <Tab key={tab.to} testid={tab.testid} label={tab.label} icon={tab.icon} active={!menu && (under(pathname, tab.to) || (tab.to === '/agents' && tabOf(pathname) === tab.to) || (tab.to === '/' && (under(pathname, '/project') || (tabOf(pathname) === '/' && !(inProject && under(pathname, '/files'))))))} onClick={go(tab.to)} badge={tab.to === '/chat' ? sessionsBadge : null} />
      ))}
      <Tab testid="tab-menu" label="nav.menu" icon={Menu} active={menu} onClick={() => setMenu(true)} badge={alert ? <span aria-hidden className={cn('block size-2 rounded-full ring-2 ring-background', alert)} /> : null} />
      <Drawer open={menu} onOpenChange={setMenu}>
        <DrawerContent side="right" aria-describedby={undefined} data-testid="touch-main-menu">
          <DrawerTitle className="px-4 pt-4 pb-2 text-base font-semibold">{t('nav.menu')}</DrawerTitle>
          <ModeSwitch className="mx-3 mb-2 flex w-auto shrink-0 flex-nowrap [&>button]:flex-1" onPick={() => setMenu(false)} />
          <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
            <div className="grid grid-cols-2 gap-1 px-2 pb-2">
              {pages.filter((p) => p.group === 'main' || p.group === 'end').map(({ to, label, icon: Icon }) => (
                <button key={to} type="button" aria-current={under(pathname, to) ? 'page' : undefined} onClick={go(to)} className={cn('flex h-11 min-w-0 items-center gap-2 rounded-lg px-2 text-left text-[13px] leading-tight font-medium text-muted-foreground active:bg-accent [&>svg]:size-5 [&>svg]:shrink-0', under(pathname, to) && 'bg-accent text-foreground [&>svg]:text-primary')}>
                  <Icon />
                  <span lang={lang} className="line-clamp-2 min-w-0 wrap-anywhere hyphens-auto">{t(label)}</span>
                </button>
              ))}
            </div>
            {/* the server's state and a waiting update: what the dot on Menu points to */}
            <div className="mt-auto px-3 pb-2">
              <UpdateIndicator />
              <StatusBlock />
            </div>
          </div>
        </DrawerContent>
      </Drawer>
    </nav>
  )
}

// The tabs of a menu entry (nav.ts, groups `home` and `agents`): the machines, the files and Git belong to Home, the plans
// across several models to Agents. In a project, the first tab of Home is the project's page.
import { NavLink, useLocation } from 'react-router'
import { useT } from '@/i18n'
import { cn } from '@/lib/utils'
import { useInProjectMode, useProjectMode } from '@/features/kokpit/projectMode'
import { navTourId, useNav } from './nav'

const HIDDEN = ['/connection']                 // opened by the card of the link, on the home page

export function PageTabs({ of }: { of: '/' | '/agents' }) {
  const t = useT()
  const { pathname } = useLocation()
  const nav = useNav()
  const inProject = useInProjectMode()
  const project = useProjectMode((s) => s.active)
  const first = inProject && of === '/' ? { to: project ? `/project/${encodeURIComponent(project)}` : '/project', label: 'shell.mode.project' as const }
    : { to: of, label: of === '/' ? 'nav.home' as const : 'nav.agents' as const }
  const others = nav.filter((n) => n.group === (of === '/' ? 'home' : 'agents') && !HIDDEN.includes(n.to))
  if (!others.length) return null
  const here = others.find((n) => pathname === n.to || pathname.startsWith(`${n.to}/`)) || first
  return (
    <nav aria-label={t(first.label)} data-testid="page-tabs" className="flex shrink-0 gap-1 overflow-x-auto border-b px-4 pt-[max(0.25rem,var(--safe-top))] max-md:px-2 [scrollbar-width:none]">
      {[first, ...others].map((n) => (
        <NavLink key={n.to} to={n.to} aria-current={n === here ? 'page' : undefined} data-tour={'icon' in n ? navTourId(n) : undefined}
          className={cn('relative shrink-0 rounded-t-md px-3 py-2 text-sm font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset pointer-coarse:py-3',
            n === here ? 'text-foreground after:absolute after:inset-x-2 after:bottom-0 after:h-0.5 after:rounded-full after:bg-primary' : 'text-muted-foreground hover:text-foreground')}>
          {t(n.label)}
        </NavLink>
      ))}
    </nav>
  )
}

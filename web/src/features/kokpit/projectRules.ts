// The rules of Project mode that need no page: what an address asks for, and the questions inside a message.
import type { Location, NavigationType } from 'react-router'

export type Mode = { on: boolean; active: string }
/** The page of the third mode: no project and nothing of the others around it. */
export const INFINITE = '/infinite'

/** The project an address of Work or of an agent is about (`/sessions?path=projects/<p>/…`, `/agents/<p>/<topic>/<name>`),
 *  '' for a conversation without a project, null when the address does not say. */
function workProject(loc: Pick<Location, 'pathname' | 'search'>): string | null {
  const agent = /^\/agents\/(?!groups\/)([^/]+)\/[^/]+\/[^/]+/.exec(loc.pathname)
  if (agent) return agent[1]
  if (loc.pathname !== '/sessions' && loc.pathname !== '/chat') return null
  const params = new URLSearchParams(loc.search)
  const path = params.get('path')
  if (path === null || !(params.has('session') || params.has('new'))) return null
  return /^projects\/([^/]+)/.exec(path)?.[1] ?? ''
}

/** The mode this address asks for, null when it leaves it as it is. A page that tidies its own address (REPLACE) asks
 *  for nothing. */
export function modeAt(loc: Location, type: NavigationType | `${NavigationType}`, on: boolean): Mode | null {
  const asked = (loc.state as { project?: string | null } | null)?.project
  if (asked === null) return { on: false, active: '' }
  if (asked) return { on: true, active: asked }
  const page = /^\/project(?:\/([^/]+))?\/?$/.exec(loc.pathname)
  if (page) return { on: true, active: decodeURIComponent(page[1] || '') }
  const work = on && type !== 'REPLACE' ? workProject(loc) : null
  return work === null ? null : { on: !!work, active: work }
}

/** Whether a path (`projects/<name>/…`, or a file under it) belongs to another project than the one on screen. */
export const elsewhere = (path: string, project: string | null) => {
  const m = project ? /(?:^|\/)projects\/([^/]+)/.exec(path) : null
  return !!m && m[1] !== project
}

export type Question = { question: string; options: string[]; why: string }
const BLOCK = /```kokpit-question\n(.*?)\n```/gs

/** A message cut into its texts and its questions. A block that cannot be read stays a text. */
export function questionsIn(content: string): (string | Question)[] {
  const out: (string | Question)[] = []
  let at = 0
  for (const m of content.matchAll(BLOCK)) {
    try {
      const q = JSON.parse(m[1]) as Question
      if (typeof q.question !== 'string') continue
      out.push(content.slice(at, m.index), { question: q.question, options: Array.isArray(q.options) ? q.options.map(String) : [], why: String(q.why || '') })
      at = m.index + m[0].length
    } catch {
      continue
    }
  }
  return [...out, content.slice(at)].filter((x) => typeof x !== 'string' || x.trim())
}

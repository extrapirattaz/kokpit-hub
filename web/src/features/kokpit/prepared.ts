// What an adviser prepares when the owner allows it (server kokpit_tools.py): a screen to show, a conversation, an
// adviser or an agent already filled in. Nothing is sent nor created here: the owner reads it and presses the button.
import { draftUrl } from '@/features/agents/EditWithClaude'

export type TalkAction =
  | { do: 'screen'; screen: string }
  | { do: 'conversation'; mode: 'chat' | 'sandbox' | 'work'; model: string; harness: string; message: string; /** the topic it works in ('' = none) */ topic?: string }
  | { do: 'adviser' | 'agent'; name: string; text: string }
  | { do: 'install'; kind: 'plugin' | 'skill' | 'connector' | 'mcp'; id: string }
  | { do: 'model'; model: string; name: string; result: string; context: number; copy: boolean; vscode: boolean }

/** Where the window that installs it is: it says what is added and run, the person presses the button. */
export const installUrl = (a: Extract<TalkAction, { do: 'install' }>) =>
  `/connectors?tab=${a.kind === 'plugin' ? 'plugins' : a.kind === 'skill' ? 'skills' : 'mcp'}&${a.kind === 'mcp' ? 'server' : 'add'}=${encodeURIComponent(a.id)}`

type Prepared = Extract<TalkAction, { do: 'conversation' }>
let prepared: Prepared | null = null

/** The conversation prepared for this page, if any. Read at the page's first render, then cleared by its effect. */
export const preparedFor = (page: 'chat' | 'work') => (prepared && (prepared.mode === 'work') === (page === 'work') ? prepared : null)
export const clearPrepared = () => {
  prepared = null
}

export const HARNESS_KEY = 'kokpit-harness'

/** Keeps the conversation for the page it opens in, and says where to go. */
export function prepareConversation(a: Prepared): string {
  prepared = a
  if (a.mode !== 'work') return '/chat'
  localStorage.setItem(HARNESS_KEY, a.harness)
  return draftUrl(a.topic || '', a.message)
}

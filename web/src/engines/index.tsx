// The engines in the interface. Everything specific to ONE engine lives in this folder (and features/claude, Claude
// Code's own sign-in and settings cards); the rest of the interface reads what the server says of an engine (its row
// of the matrix: label, capabilities, `login`, `needs`) and Harness events - never an engine's id.
// A new engine needs nothing here: it gets the generic panel of Settings -> Engine. Add an entry to ENGINE_UI only
// to give it cards of its own.
import * as React from 'react'
import type { TFn } from '@/i18n'
import type { ClaudeStatus, Engine, ToolKind } from '@/lib/types'
import { claudeAuthServer, claudeKind } from './claude'

export type EngineUi = {
  /** A card shown before the models (its account, its sign-in). */
  account?: React.ComponentType<{ e: Engine }>
  /** A card shown after the models (its own settings). */
  settings?: React.ComponentType<{ e: Engine }>
  /** The sign-in shown by "Add an account" (Settings -> Providers); an engine with a device-code login needs none. */
  addAccount?: React.ComponentType<{ e: Engine; onDone: () => void }>
  /** The first-run wizard has a step made for this engine (its sign-in); the others get the generic one. */
  ownOnboarding?: boolean
}

const ClaudeSettings = React.lazy(() => import('./claudeCards').then((m) => ({ default: m.ClaudeSettings })))

export const ENGINE_UI: Record<string, EngineUi> = {
  // Kokpit Hub is 100 % local: no Claude account nor sign-in, only its settings
  'claude-code': { settings: ClaudeSettings, ownOnboarding: true },
}

/** The kind of a tool known only by its name: a step stored before Harness kept kinds (those names are Claude Code's). */
export const legacyKind = (name: string): ToolKind => claudeKind(name)

/** The MCP server a tool call asks to sign in to, when the call is such a request (null else). */
export function authServer(use: { name: string; kind?: ToolKind; server?: string }): string | null {
  if (use.kind === 'mcp' && use.server) {
    const tool = [`mcp__${use.server}__`, `${use.server}__`, `${use.server}_`, `${use.server}.`].reduce((n, p) => (n.startsWith(p) ? n.slice(p.length) : n), use.name)
    if (/^(?:authenticate|complete_authentication)$/.test(tool)) return use.server
  }
  return claudeAuthServer(use.name)
}

/** Why no message can be answered now (the active engine is not signed in, has no key): shown on the composer.
 *  `claude`: Claude Code's own status, which also knows a sign-in that expired. */
export function engineAuthReason(_t: TFn, _e: Engine | null, _claude?: ClaudeStatus | null, _model?: string): string | null {
  return null   // Kokpit Hub: every turn runs on a local model (server: engines.local_only), which needs no account
}

/** The cost of this engine's turns is explained by texts of its own (Claude Code: billed with an API key, an estimate
 *  on a subscription); the others: by what the result says (`cost_kind`). */
export const ownCostTexts = (id: string): boolean => !!ENGINE_UI[id]?.ownOnboarding

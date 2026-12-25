// The Windows app's channel (wry's window.ipc; apps/windows/src/runner.rs answers through window.__kokpitRun). Only the
// Hub's own pages reach it and only the complete edition answers.

export type AppMsg = { id: string; kind: string; folders?: string[]; path?: string | null; ok?: unknown; error?: string; [k: string]: unknown }
declare global {
  interface Window {
    /** The Windows app's channel (wry). */
    ipc?: { postMessage(message: string): void }
    __kokpitRun?: (m: AppMsg) => void
  }
}

const listeners = new Set<(m: AppMsg) => void>()
const waiting = new Map<string, (m: AppMsg) => void>()
const picks = new Set<(m: AppMsg) => void>()

export const newId = () => `r${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`
export const ask = (m: Record<string, unknown>) => window.ipc?.postMessage(JSON.stringify(m))

export const onAppMessage = (f: (m: AppMsg) => void) => {
  listeners.add(f)
  return () => void listeners.delete(f)
}

/** One request with one answer: the app's `ok` value, or its `error` thrown. */
export function call<T>(op: string, args: Record<string, unknown>, ms = 120_000): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const id = newId()
    const timer = setTimeout(() => {
      waiting.delete(id)
      reject(new Error(`${op}: no answer from the app`))
    }, ms)
    waiting.set(id, (m) => {
      clearTimeout(timer)
      waiting.delete(id)
      if (m.error) reject(new Error(m.error))
      else resolve(m.ok as T)
    })
    ask({ op, id, ...args })
  })
}

/** Opens the app's own folder dialog: the folder picked, '' when it was closed. */
export function pickFolder(): Promise<string> {
  return new Promise((done) => {
    const id = newId()
    const picked = (m: AppMsg) => {
      if (m.id !== id) return
      picks.delete(picked)
      done(m.path || '')
    }
    picks.add(picked)
    ask({ op: 'pick', id })
  })
}

if (typeof window !== 'undefined' && window.ipc)
  window.__kokpitRun = (m) => {
    if (m.kind === 'folders') {
      picks.forEach((f) => f(m))
      return
    }
    const answer = waiting.get(m.id)
    if (answer) answer(m)
    else listeners.forEach((f) => f(m))
  }

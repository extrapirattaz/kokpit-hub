// The Windows app's channel (wry's window.ipc; apps/windows/src/runner.rs answers through window.__kokpitRun). Only the
// Hub's own pages reach it and only the complete edition answers. It also keeps the folders picked in the app's dialog.
import { useEffect, useRef, useSyncExternalStore } from 'react'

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
let folders: { list: string[]; picked?: string } = { list: [] }
const folderSubs = new Set<() => void>()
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

/** The folders picked in the app's dialog (the last one picked first). */
export function useAppFolders() {
  return useSyncExternalStore(
    (f) => {
      folderSubs.add(f)
      return () => void folderSubs.delete(f)
    },
    () => folders,
  )
}

/** Opens the app's own folder dialog; `then` gets the folder picked, nothing when it was closed. */
export function usePickFolder(then: (dir: string) => void) {
  const latest = useRef(then)
  latest.current = then
  const asked = useRef('')
  useEffect(() => {
    const picked = (m: AppMsg) => {
      if (m.id !== asked.current) return
      asked.current = ''
      if (m.path) latest.current(m.path)
    }
    picks.add(picked)
    return () => void picks.delete(picked)
  }, [])
  return () => {
    asked.current = newId()
    ask({ op: 'pick', id: asked.current })
  }
}

if (typeof window !== 'undefined' && window.ipc)
  window.__kokpitRun = (m) => {
    if (m.kind === 'folders') {
      folders = { list: m.folders || [], picked: m.path || folders.picked }
      folderSubs.forEach((f) => f())
      picks.forEach((f) => f(m))
      return
    }
    const answer = waiting.get(m.id)
    if (answer) answer(m)
    else listeners.forEach((f) => f(m))
  }

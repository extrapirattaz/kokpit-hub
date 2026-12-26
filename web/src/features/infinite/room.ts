// Infinite: an open conversation, seen from the page. One protected process on the server per room; closing it erases
// the conversation there.
import { api, seg } from '@/lib/api'
import { handshake, type Channel, type Line, type Sealed, type Vault } from './crypto'

export type Model = { id: string; name: string; erases: boolean; loaded?: boolean }
export type Overview = { models: Model[]; box: boolean; vault: Vault | null; saved: { id: string; head: Sealed }[] }
/** What the server's system granted the process: no memory dump, no swap for it, none for its sandbox. */
export type Held = { dump: boolean; swap: boolean; box_swap: boolean }
export type BoxFile = { path: string; size: number }
export type Said = {
  delta?: string
  thinking?: boolean
  command?: string
  output?: string
  files?: BoxFile[]
  older?: number
  error?: 'empty' | 'model_error' | 'server_unreachable'
}

const ROOT = '/api/kokpit/infinite'
const PING_MS = 30_000

export const overview = () => api.get<Overview>(ROOT)
export const keepVault = (vault: Vault) => api.post(`${ROOT}/vault`, vault)
export const forgetAll = () => api.del(`${ROOT}/vault`)
export const readSaved = (id: string) => api.get<{ body: Sealed }>(`${ROOT}/saved/${seg(id)}`)
export const keepSaved = (id: string, head: Sealed, body: Sealed) => api.put(`${ROOT}/saved/${seg(id)}`, { head, body })
export const removeSaved = (id: string) => api.del(`${ROOT}/saved/${seg(id)}`)

export class Room {
  readonly held: Held
  private url: string
  private channel: Channel | null
  private timer: ReturnType<typeof setInterval>

  private constructor(sid: string, held: Held, channel: Channel) {
    this.url = `${ROOT}/rooms/${seg(sid)}`
    this.held = held
    this.channel = channel
    this.timer = setInterval(() => void api.post(`${this.url}/ping`).catch(() => undefined), PING_MS)
  }

  static async open(): Promise<Room> {
    const half = await handshake()
    const r = await api.post<{ sid: string; pub: string; held: Held }>(`${ROOT}/rooms`, { pub: half.pub })
    return new Room(r.sid, r.held, await half.finish(r.pub))
  }

  private async send(op: 'ask' | 'file', data: unknown, clear: object, onSaid: (s: Said & { data?: string }) => void, signal?: AbortSignal) {
    if (!this.channel) throw new Error('closed')
    const read = this.channel.reader<Said & { data?: string }>()
    const res = await fetch(`${this.url}/${op}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Maxxing': '1' },
      body: JSON.stringify({ ...clear, ...(await this.channel.seal(op, data)) }),
      credentials: 'same-origin',
      cache: 'no-store',
      signal,
    })
    if (!res.ok || !res.body) throw new Error((await res.json().catch(() => ({}))).error || `http_${res.status}`)
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
    let rest = ''
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      const lines = (rest + value).split('\n')
      rest = lines.pop() || ''
      for (const raw of lines) {
        const line = JSON.parse(raw) as Line
        if (line.error) throw new Error(line.error)
        onSaid(await read(line))
      }
    }
  }

  ask(model: string, messages: { role: string; content: string }[], box: boolean, onSaid: (s: Said) => void, signal: AbortSignal) {
    return this.send('ask', { messages, box }, { model }, onSaid, signal)
  }

  async file(path: string): Promise<string> {
    let data = ''
    await this.send('file', { path }, {}, (s) => (data = s.data || ''))
    if (!data) throw new Error('not_found')
    return data
  }

  /** The process goes with all it knows. True once the model's server confirmed that it forgot too. */
  async close(): Promise<boolean> {
    if (!this.channel) return true
    this.channel = null
    clearInterval(this.timer)
    try {
      const r = await fetch(this.url, { method: 'DELETE', headers: { 'X-Maxxing': '1' }, credentials: 'same-origin', keepalive: true })
      return r.ok && (await r.json()).forgotten === true
    } catch {
      return false
    }
  }
}

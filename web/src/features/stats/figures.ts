// What the figures of the server (kokpit_stats.py, meter.py) come to: speeds, one answer made of several calls.
export type Call = {
  at: number; end: number | null; route: string; model: string; status: number
  ttft_ms: number | null; gen_ms: number; ms: number
  in: number; out: number; cached: number; reasoning: number; exact: boolean; chars: number
  messages: number; tools: number; max_tokens: number; temperature: number | null; stop: string
}
export type Gpu = { name: string; used_mb: number; total_mb: number; busy: number; celsius?: number; watts?: number }
export type Stats = {
  on: boolean; now: number; live: Call[]; calls: Call[]; window: number | null; gpus: Gpu[]
  total: { calls?: number; in?: number; out?: number; ms?: number }
}

/** Tokens per second while it writes: the first one came with `ttft_ms`. */
export function speed(c: Pick<Call, 'out' | 'gen_ms'>): number | null {
  return c.out > 1 && c.gen_ms > 0 ? ((c.out - 1) * 1000) / c.gen_ms : null
}

/** Tokens of the request read per second, those already in the model's memory aside. */
export function readSpeed(c: Pick<Call, 'in' | 'cached' | 'ttft_ms'>): number | null {
  return c.ttft_ms && c.in > c.cached ? ((c.in - c.cached) * 1000) / c.ttft_ms : null
}

export const contextOf = (c: Call): number => (c.in ? c.in + c.out : 0)

/** The calls made since a message; without one (or none since), the last call alone. */
export function summary(calls: Call[], since: number): { calls: number; out: number; ms: number; first: number | null; speed: number | null } {
  const own = since ? calls.filter((c) => c.at >= since - 3) : []
  const of = own.length ? own : calls.slice(-1)
  const timed = of.filter((c) => c.out > 1 && c.gen_ms > 0)
  const gen = timed.reduce((a, c) => a + c.gen_ms, 0)
  return {
    calls: of.length,
    out: of.reduce((a, c) => a + c.out, 0),
    ms: of.reduce((a, c) => a + c.ms, 0),
    first: of[0]?.ttft_ms ?? null,
    speed: gen ? (timed.reduce((a, c) => a + c.out - 1, 0) * 1000) / gen : null,
  }
}

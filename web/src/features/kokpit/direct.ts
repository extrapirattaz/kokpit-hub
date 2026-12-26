// A model that has no tools cannot drive a harness: in Chat it answers by itself, in a plain chat of the server.
import { api } from '@/lib/api'

/** The chat to go on in, or null: the harness takes the message. */
export async function answerDirectly(ref: string): Promise<{ id: string; model: string } | null> {
  const model = ref.slice(ref.indexOf('/') + 1)   // harnesses name a model `<provider>/<id>`, the server's chat by its id
  if (!model) return null
  try {
    if ((await api.get<{ tools: boolean }>('/api/kokpit/models/details', { model })).tools) return null
    return { id: (await api.post<{ id: string }>('/api/kokpit/talk', { mode: 'chat' })).id, model }
  } catch {
    return null                                   // a model of another computer: nothing is known of it
  }
}

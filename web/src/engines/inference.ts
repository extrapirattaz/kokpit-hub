export function inferenceOf(model: string): string {
  const parts = model.split('/')
  return parts[0] === 'delta' ? (parts[1] || 'delta') : (parts[0] || '')
}
export const inferenceLabel = (id: string) => ({
  ollama: 'Ollama', llamacpp: 'llama.cpp', sglang: 'SGLang', vllm: 'vLLM',
  dwarfstar: 'DwarfStar', lmstudio: 'LM Studio', localai: 'LocalAI', delta: 'Model router',
}[id] || id)

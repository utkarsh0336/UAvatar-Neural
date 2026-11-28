// UAV-017: what is happening right now, driven only by real session events (VAD, ASR, LLM, TTS).
export type Stage = 'idle' | 'listening' | 'processing' | 'thinking' | 'preparing'
const TEXT: Record<Exclude<Stage, 'idle'>, string> = {
  listening: 'Listening...', processing: 'Processing...', thinking: 'Nancy is thinking...', preparing: 'Preparing response...',
}

/** Next stage for an event; null = keep the current one. */
export function stageFor(type: string): Stage | null {
  switch (type) {
    case 'transcript.partial': return 'listening'          // VAD: speech started
    case 'transcript.processing': return 'processing'      // VAD: speech ended, Whisper running
    case 'transcript.final': case 'assistant.thinking': return 'thinking'
    case 'assistant.response': return 'preparing'          // text exists, voice not playing yet
    case 'assistant.speaking': case 'assistant.finished': case 'session.interrupted': case 'session.error': return 'idle'
    default: return null
  }
}

export function ChatStatus({ stage }: { stage: Stage }) {
  if (stage === 'idle') return null
  return (
    <div role="status" aria-live="polite" className="flex items-center gap-2 px-1 text-sm text-[#b9a8ff]">
      <span className="flex gap-1" aria-hidden="true">
        {[0, 1, 2].map(i => <span key={i} className="h-1.5 w-1.5 animate-bounce rounded-full bg-accent" style={{ animationDelay: `${i * 150}ms` }} />)}
      </span>{TEXT[stage]}
    </div>
  )
}

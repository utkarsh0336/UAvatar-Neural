import { useEffect, useState } from 'react'
import { api } from '../lib/api'

// UAV-036: Nancy's voice - saved per user, switched in a live call from the next sentence (no overlap).
export const VOICES = [{ id: 'anika', label: 'Indian English — Anika' }, { id: 'jade', label: 'American English — Jade' }] as const

export function VoicePicker({ onSwitch, className = '' }: { onSwitch?: (voice: string) => void; className?: string }) {
  const [voice, setVoice] = useState('')
  useEffect(() => { api<{ voice?: string }>('/users/me/preferences').then(p => setVoice(p.voice || 'jade')).catch(() => setVoice('jade')) }, [])
  async function choose(v: string) {
    setVoice(v)
    onSwitch?.(v)
    await api('/users/me/preferences', { method: 'PATCH', body: { voice: v } }).catch(() => {})
  }
  return (
    <select aria-label="Nancy's voice" value={voice} onChange={e => choose(e.target.value)} disabled={!voice}
      className={`field py-2 text-sm ${className}`}>
      {VOICES.map(v => <option key={v.id} value={v.id}>{v.label}</option>)}
    </select>
  )
}

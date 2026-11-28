import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Bookmark, Globe, Mic, MicOff, PanelRightClose, PanelRightOpen, PhoneOff, Sparkles, Square } from 'lucide-react'
import { api } from '../lib/api'
import { HistoryPanel } from '../components/Chrome'
import { VoicePicker } from '../components/VoicePicker'
import { ChatStatus, stageFor, type Stage } from '../components/ChatStatus'
import { VoiceLink, micErrorMessage, type NancyEvent } from '../lib/voice'

// UI-03/04/05. References: docs_web/image(8) (1).png (transcript shown), Animated(1) (1).jpg (transcript hidden).
type Line = { id: string; role: 'user' | 'assistant'; text: string }
type Phase = 'connecting' | 'listening' | 'hearing' | 'thinking' | 'speaking' | 'error' | 'ended'
const LABEL: Record<Phase, string> = { connecting: 'Nancy is getting ready…', listening: 'Listening — just speak', hearing: 'Hearing you…',
  thinking: 'Nancy is thinking…', speaking: 'Nancy is speaking — talk to interrupt', error: 'Connection problem', ended: 'Session ended' }

export default function VoiceSession() {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const link = useRef<VoiceLink | null>(null)
  const [lines, setLines] = useState<Line[]>([])
  const [phase, setPhase] = useState<Phase>('connecting')
  const [muted, setMuted] = useState(false)
  const [showT, setShowT] = useState(true)
  const [err, setErr] = useState('')
  const endRef = useRef<HTMLDivElement>(null)
  const [conv, setConv] = useState<{ id: string; version: number } | null>(null)
  const [saveMsg, setSaveMsg] = useState('')
  const [stage, setStage] = useState<Stage>('idle')
  const [level, setLevel] = useState(0)
  useEffect(() => { const t = window.setInterval(() => setLevel(link.current?.level || 0), 100); return () => window.clearInterval(t) }, [])

  async function save() {   // explicit Save only: the server snapshots its own finalized turns
    setSaveMsg('Saving…')
    try {
      const r = conv
        ? await api<{ id: string; version: number }>(`/conversations/${conv.id}/save`, { method: 'POST', body: { avatar_session_id: id, expected_version: conv.version } })
        : await api<{ id: string; version: number }>('/conversations', { method: 'POST', body: { avatar_session_id: id } })
      setConv({ id: r.id, version: r.version }); setSaveMsg('Saved')
    } catch (x) { setSaveMsg(x instanceof Error ? x.message : 'Could not save') }
  }

  useEffect(() => {
    let alive = true
    const wait = async () => {   // the worker loads Whisper and the voice first
      for (let i = 0; i < 240 && alive; i++) {
        const s = await api<{ status: string; conversation_id?: string; turns?: Line[] & { content: string }[] }>(`/sessions/${id}`).catch(() => ({ status: 'gone' } as { status: string }))
        if (s.status !== 'starting') {
          const t = (s as { turns?: { id: string; role: Line['role']; content: string }[] }).turns || []
          if (t.length) setLines(t.map(x => ({ id: x.id, role: x.role, text: x.content })))
          const cid = (s as { conversation_id?: string }).conversation_id
          if (cid) api<{ version: number }>(`/conversations/${cid}`).then(c => setConv({ id: cid, version: c.version })).catch(() => {})
          return s.status
        }
        await new Promise(r => setTimeout(r, 500))
      }
      return 'timeout'
    }
    wait().then(async st => {
      if (!alive) return
      if (st === 'gone' || st === 'failed' || st === 'timeout') { setPhase('error'); setErr('Nancy could not start. Please start a new session.'); return }
      const l = new VoiceLink(id, onEvent, code => { if (alive && code !== 1000 && code !== 4000) { setPhase('error'); setErr('The connection closed. Start a new session.') } })
      link.current = l
      try { await l.start() } catch (x) { setPhase('error'); setErr(micErrorMessage(x)) }
    })
    return () => { alive = false; link.current?.close() }
  }, [id])

  useEffect(() => { endRef.current?.scrollIntoView({ block: 'end' }) }, [lines])

  function upsert(lid: string, role: Line['role'], text: string) {
    setLines(ls => ls.some(l => l.id === lid) ? ls.map(l => l.id === lid ? { ...l, text } : l) : [...ls, { id: lid, role, text }])
  }
  function onEvent(e: NancyEvent) {
    const st = stageFor(e.type); if (st) setStage(st)
    if (e.type === 'mic.lost') setErr('Microphone disconnected - plug your headset back in; it reconnects by itself.')
    if (e.type === 'mic.silent') setErr('Your microphone (' + (e.payload.label || 'microphone') + ') is sending no sound. For a Bluetooth headset: switch it off and on, or remove and pair it again in Windows Bluetooth settings, then check Windows Sound > Input.')
    if (e.type === 'mic.restored') setErr('')
    switch (e.type) {
      case 'session.ready': setPhase('listening'); break
      case 'transcript.partial': setPhase('hearing'); break
      case 'transcript.final': upsert(e.turn_id!, 'user', e.payload.text); setPhase('thinking'); break
      case 'assistant.thinking': setPhase('thinking'); break
      case 'assistant.response': upsert(e.turn_id!, 'assistant', e.payload.text); break
      case 'assistant.speaking': setPhase('speaking'); break
      case 'assistant.finished': case 'session.interrupted': setPhase('listening'); break
      case 'session.error': setPhase('error'); setErr(e.payload.message); break
    }
  }
  async function end() {
    link.current?.close()
    await api(`/sessions/${id}/end`, { method: 'POST' }).catch(() => {})
    nav('/voice')
  }
  const toggleMute = () => { const m = !muted; setMuted(m); link.current?.setMuted(m) }
  const active = phase === 'hearing' || phase === 'speaking'

  return (
    <div className="flex h-full">
      <HistoryPanel mode="voice" />
      <section className="flex flex-1 flex-col items-center justify-center px-6">
        <span className="flex items-center gap-2 rounded-full border border-accent-green/40 bg-accent-green/10 px-4 py-1.5 text-xs font-semibold text-accent-green">
          <span className="h-1.5 w-1.5 rounded-full bg-accent-green" />LIVE SESSION<span className="font-normal text-muted">· Nancy</span></span>
        <img src="/nancy-portrait.jpg" alt="Nancy" className={`mt-12 h-32 w-32 rounded-full object-cover ring-4 ring-accent ${active ? 'animate-pulse' : ''}`} />
        <h1 className="mt-6 text-2xl font-bold text-white">Nancy</h1>
        <p className="text-sm text-muted">AI assistant · English</p>
        <p role="status" aria-live="polite" className="mt-6 flex items-center gap-2 rounded-full border border-line bg-ink-850 px-5 py-2 text-sm text-white">
          <span className={`h-2 w-2 rounded-full ${phase === 'error' ? 'bg-accent-red' : 'bg-accent'}`} />{muted && phase === 'listening' ? 'Microphone muted' : LABEL[phase]}</p>
        <div aria-label="Microphone level" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(level * 100)} className="mt-4 flex h-8 items-center gap-1">
          {[0.5, 0.8, 1, 0.8, 0.5, 0.7, 0.9].map((k, i) => <span key={i} className="w-1.5 rounded-full bg-gradient-to-t from-accent to-accent-cyan transition-[height] duration-100"
            style={{ height: level > 0.06 ? `${Math.max(4, Math.min(32, level * 40 * k))}px` : '3px' }} />)}
        </div>
        {err && <p role="alert" className="mt-3 text-sm text-red-300">{err}</p>}
        {saveMsg && <p role="status" className="mt-3 text-sm text-accent-cyan">{saveMsg}</p>}
        <button onClick={phase === 'speaking' ? () => link.current?.interrupt() : toggleMute} aria-label={phase === 'speaking' ? 'Stop Nancy' : muted ? 'Unmute microphone' : 'Mute microphone'}
          className="mt-12 grid h-20 w-20 place-items-center rounded-full bg-gradient-to-br from-accent to-accent-cyan text-white shadow-glow">
          {phase === 'speaking' ? <Square size={26} /> : muted ? <MicOff size={30} /> : <Mic size={30} />}</button>
        <VoicePicker className="mt-6 w-64" onSwitch={v => link.current?.send('voice.set', { voice: v })} />
        <div className="mt-8 flex gap-4">
          <Dock icon={muted ? <MicOff size={18} /> : <Mic size={18} />} label={muted ? 'Unmute' : 'Mute'} onClick={toggleMute} pressed={muted} />
          <Dock icon={<Square size={16} />} label="Stop" onClick={() => link.current?.interrupt()} disabled={phase !== 'speaking' && phase !== 'thinking'} />
          <Dock icon={<Globe size={18} />} label="English" disabled title="Ask Nancy to speak Hindi to switch language" />
          <Dock icon={showT ? <PanelRightClose size={18} /> : <PanelRightOpen size={18} />} label={showT ? 'Hide' : 'Transcript'} onClick={() => setShowT(s => !s)} pressed={!showT} />
          <Dock icon={<Bookmark size={18} />} label={conv ? 'Save again' : 'Save'} onClick={save} disabled={!lines.length} />
          <Dock icon={<PhoneOff size={18} />} label="End" onClick={end} danger />
        </div>
      </section>
      {showT && (
        <aside aria-label="Live transcript" className="flex w-[340px] flex-col border-l border-line bg-ink-900">
          <div className="flex items-center justify-between border-b border-line px-5 py-4">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-white"><span className="h-2 w-2 rounded-full bg-accent-green" />LIVE TRANSCRIPT</h2>
            <span className="rounded-full border border-accent-green/40 px-2 text-[10px] font-semibold text-accent-green">LIVE</span></div>
          <div className="flex-1 space-y-4 overflow-y-auto p-4" aria-live="polite">
            {lines.length === 0 && <p className="text-sm text-muted">Say hello to start the conversation.</p>}
            {lines.map(l => l.role === 'user'
              ? <div key={l.id} data-line="user" className="flex justify-end gap-2"><p className="max-w-[80%] rounded-2xl bg-ink-800 px-4 py-3 text-sm text-white">{l.text}</p><span className="mt-1 self-start rounded-full bg-ink-700 px-2 py-1 text-[10px] font-semibold text-slate-200">You</span></div>
              : <div key={l.id} data-line="assistant" className="flex gap-2"><span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-accent-blue text-white"><Sparkles size={13} /></span>
                <div className="rounded-2xl border border-line bg-ink-850 px-4 py-3 text-sm text-slate-200"><div className="mb-1 text-xs text-[#b9a8ff]">Nancy</div>{l.text}</div></div>)}
            <ChatStatus stage={stage} />
            <div ref={endRef} />
          </div>
          <p className="border-t border-line px-5 py-3 text-center text-[11px] text-muted">Transcript is auto-generated and may contain errors. Not saved unless you choose Save.</p>
        </aside>)}
    </div>
  )
}

function Dock({ icon, label, onClick, disabled, pressed, danger, title }: { icon: React.ReactNode; label: string; onClick?: () => void; disabled?: boolean; pressed?: boolean; danger?: boolean; title?: string }) {
  return (
    <div className="flex flex-col items-center gap-1.5">
      <button onClick={onClick} disabled={disabled} aria-pressed={pressed} aria-label={label} title={title}
        className={`grid h-12 w-12 place-items-center rounded-xl border transition disabled:opacity-40 ${danger ? 'border-red-900 bg-red-950/60 text-red-400 hover:bg-red-900/60' : pressed ? 'border-accent bg-accent-soft text-white' : 'border-line bg-ink-800 text-slate-200 hover:bg-ink-700'}`}>{icon}</button>
      <span className="text-[11px] text-muted">{label}</span>
    </div>
  )
}

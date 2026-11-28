import { useEffect, useState } from 'react'
import { isPermissionError, listMicrophones, listSpeakers, pickMicrophone, savedSpeaker } from '../lib/voice'
import { VoicePicker } from '../components/VoicePicker'
import { Link, useNavigate } from 'react-router-dom'
import { api, ApiError } from '../lib/api'
import { Check, ChevronRight, Languages, Mic, Play, UserRound } from 'lucide-react'
import { ComingSoonBadge } from '../components/ComingSoon'

// UI-03. Reference: docs_web/Screenshot 2026-08-08 at 3.11.11 PM(1) (1).png
export default function VoiceSetup() {
  const [lang, setLang] = useState<'en' | 'hi'>('en')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const nav = useNavigate()
  const [mics, setMics] = useState<MediaDeviceInfo[]>([])
  const [mic, setMic] = useState('')
  const [blocked, setBlocked] = useState(false)
  const [speakers, setSpeakers] = useState<MediaDeviceInfo[]>([])
  const [speaker, setSpeaker] = useState(savedSpeaker())
  useEffect(() => {
    listMicrophones().then(async m => { setMics(m); setMic(await pickMicrophone()) }).catch(e => setBlocked(isPermissionError(e)))
      .finally(() => listSpeakers().then(setSpeakers).catch(() => {}))   // after the mic permission: speaker names visible
  }, [])
  const chooseMic = (id: string) => { setMic(id); try { localStorage.setItem('uavatar.mic', id) } catch { /* private mode */ } }
  const chooseSpeaker = (id: string) => { setSpeaker(id); try { localStorage.setItem('uavatar.speaker', id) } catch { /* private mode */ } }
  async function start() {
    setBusy(true); setErr('')
    try {
      const s = await api<{ id: string }>('/sessions', { method: 'POST', body: { mode: 'voice', avatar_id: 'nancy' } })
      nav(`/voice/session/${s.id}`)
    } catch (x) { setErr(x instanceof ApiError ? x.message : 'Could not start.') } finally { setBusy(false) }
  }
  return (
    <div className="flex min-h-full flex-col items-center justify-center px-6 py-12 text-center">
      <span className="grid h-14 w-14 place-items-center rounded-2xl bg-gradient-to-br from-teal-400 to-accent-cyan text-white"><Mic /></span>
      <h1 className="mt-5 text-3xl font-bold text-white">Start a Voice Session</h1>
      <p className="mt-2 text-muted">Choose your AI expert and language to begin</p>
      <h2 className="eyebrow mt-10 text-slate-300">Choose your AI expert</h2>
      <div className="mt-4 flex flex-wrap justify-center gap-4">
        <button aria-pressed="true" className="relative w-32 rounded-2xl border border-accent bg-accent-soft/40 px-3 py-4 shadow-glow">
          <img src="/nancy-portrait.jpg" alt="" className="mx-auto h-16 w-16 rounded-2xl object-cover" />
          <Check size={14} className="absolute right-8 top-14 rounded-full bg-accent p-0.5 text-white" />
          <div className="mt-2 font-semibold text-white">Nancy</div><div className="text-xs text-muted">Multi-topic</div>
        </button>
        {[1, 2, 3, 4].map(i => (
          <div key={i} className="w-32 rounded-2xl border border-line bg-ink-850 px-3 py-4 text-muted" aria-label="More experts coming soon">
            <span className="mx-auto grid h-16 w-16 place-items-center rounded-2xl bg-ink-800"><UserRound size={34} /></span>
            <div className="mt-2 whitespace-nowrap text-sm font-semibold text-slate-400">Coming soon</div><div className="text-xs text-muted">More experts</div>
          </div>))}
      </div>
      <h2 className="eyebrow mt-10 text-slate-300">Select language</h2>
      <div className="mt-3 flex gap-3" role="radiogroup" aria-label="Language">
        {(['en', 'hi'] as const).map(l => (
          <button key={l} role="radio" aria-checked={lang === l} onClick={() => setLang(l)}
            className={`rounded-full px-5 py-2 text-sm font-semibold ${lang === l ? 'bg-teal-500 text-white' : 'border border-line text-muted hover:text-white'}`}>
            {l === 'en' ? 'English' : 'Hindi'}</button>))}
      </div>
      <button onClick={start} disabled={busy} className="btn-cta mt-10 w-80"><Play size={16} />{busy ? 'Starting...' : 'Start Voice Chat with Nancy'}</button>
      {err && <p role="alert" className="mt-3 text-sm text-red-300">{err}</p>}
      {lang === 'hi' && <p className="mt-3 text-xs text-muted">Nancy starts in English; say "Hindi mein baat karo" to switch.</p>}
      <Link to="/builder/1" className="mt-4 inline-flex items-center gap-1.5 text-sm text-muted hover:text-white">
        <Languages size={14} />Custom topic &amp; avatar setup<ChevronRight size={14} /><ComingSoonBadge /></Link>
      {/* Device choices stay available (headset / external mic, never the webcam mic); collapsed like the design,
          opened by itself when the microphone is blocked or missing so the problem is never hidden. */}
      <details open={blocked || mics.length === 0 ? true : undefined} className="mt-8 w-80 text-left">
        <summary className="cursor-pointer text-center text-xs font-semibold uppercase tracking-widest text-slate-400 hover:text-white">Voice &amp; audio devices</summary>
        <h2 className="eyebrow mt-5 text-center text-slate-300">Nancy's voice</h2>
        <VoicePicker className="mt-3 w-80" />
        <h2 className="eyebrow mt-6 text-center text-slate-300">Microphone</h2>
        <select aria-label="Microphone" value={mic} onChange={e => chooseMic(e.target.value)} className="field mt-3 w-80">
          {mics.length === 0 && <option value="">{blocked ? 'Microphone access is blocked - allow it in the browser' : 'No headset or external microphone found'}</option>}
          {mics.map(m => <option key={m.deviceId} value={m.deviceId}>{m.label || 'Microphone'}</option>)}
        </select>
        <p className="mt-1 text-center text-[11px] text-muted">Webcam microphones are never used. Headsets are picked first.</p>
        <h2 className="eyebrow mt-6 text-center text-slate-300">Speaker</h2>
        <select aria-label="Speaker" value={speakers.some(s => s.deviceId === speaker) ? speaker : ''} onChange={e => chooseSpeaker(e.target.value)} className="field mt-3 w-80">
          <option value="">Automatic - headset if connected, otherwise speakers</option>
          {speakers.map(s => <option key={s.deviceId} value={s.deviceId}>{s.label}</option>)}
        </select>
        <p className="mt-1 text-center text-[11px] text-muted">Used for Nancy's voice in voice and video chat.</p>
      </details>
    </div>
  )
}

import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Bookmark, Globe, Maximize, Mic, MicOff, PanelRightClose, PanelRightOpen, PhoneOff, Video } from 'lucide-react'
import { api } from '../lib/api'
import { HistoryPanel } from '../components/Chrome'
import { findNancyMedia, keepAudible, type Media } from '../lib/nancyAudio'
import { VoicePicker } from '../components/VoicePicker'
import { ChatStatus, stageFor, type Stage } from '../components/ChatStatus'
import { CameraLink, listCameras } from '../lib/camera'
import { VoiceLink, micErrorMessage, type NancyEvent } from '../lib/voice'
import { NeuralVideo } from '../lib/neuralVideo'

// UI-02/04/05/07. Reference: docs_web/Screenshot 2026-08-08 at 9.35.09 AM(1) (1).png (panel shown),
// image(20261120-053302) (1).png (panel hidden). Video = this session's own Unreal instance via Pixel Streaming.
type Line = { id: string; role: 'user' | 'assistant'; text: string }

export default function VideoSession() {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const link = useRef<VoiceLink | null>(null)
  const stage = useRef<HTMLDivElement>(null)
  const [player, setPlayer] = useState('')
  const [status, setStatus] = useState('Starting live Nancy… (about a minute)')
  const [lines, setLines] = useState<Line[]>([])
  const [caption, setCaption] = useState('')
  const [muted, setMuted] = useState(false)
  const [panel, setPanel] = useState(true)
  const [conv, setConv] = useState<{ id: string; version: number } | null>(null)
  const [note, setNote] = useState('')
  const [needTap, setNeedTap] = useState(false)
  const [chatStage, setChatStage] = useState<Stage>('idle')
  const camVideo = useRef<HTMLVideoElement>(null)
  const cam = useRef<CameraLink | null>(null)
  const [camOn, setCamOn] = useState(false)
  const [cams, setCams] = useState<MediaDeviceInfo[]>([])
  const [camId, setCamId] = useState('')
  const nancyVideo = useRef<HTMLVideoElement>(null)       // UAV-NEURAL-001: neural engine (OpenTalking WebRTC)
  const neural = useRef<NeuralVideo | null>(null)
  const [isNeural, setIsNeural] = useState(false)
  const neuralReady = useRef<{ rtc: boolean; ws: boolean; mic: boolean; greeted: boolean } | null>(null)
  const neuralGreet = useRef<(() => void) | null>(null)
  useEffect(() => () => cam.current?.stop(), [])          // session page closed: camera off
  const id_ = id
  async function toggleCamera(id = camId) {
    if (camOn && id === camId) { cam.current?.stop(); setCamOn(false); return }
    try {
      cam.current?.stop(false)
      cam.current = new CameraLink(id_, camVideo.current!)
      await cam.current.start(id || undefined); setCamOn(true); setCamId(id)
      setCams(await listCameras())
    } catch (x) { setCamOn(false); setNote(x instanceof DOMException && x.name === 'NotAllowedError' ? 'Camera access is blocked - allow it in the browser.' : 'Camera could not start - close other apps using it.') }
  }

  useEffect(() => {
    let alive = true
    ;(async () => {
      for (let i = 0; i < 400 && alive; i++) {
        const s = await api<{ status: string }>(`/sessions/${id}`).catch(() => ({ status: 'gone' }))
        if (s.status === 'failed' || s.status === 'gone') { setStatus('Live video could not start. Try voice instead.'); return }
        if (s.status !== 'starting') break
        await new Promise(r => setTimeout(r, 750))
      }
      if (!alive) return
      const t = await api<{ engine?: string; offer_url?: string; signaling_url: string; player_url: string }>(`/sessions/${id}/stream`)
      if (t.engine === 'neural' && t.offer_url) {
        // Neural engine: Nancy's video connects AT ONCE (muted), in parallel with the microphone - a pending mic
        // permission prompt must not hide her. Her voice is unmuted only after the mic is open (UAV-039: a
        // Bluetooth headset must be in headset mode first). Then she greets once (session.greet).
        setIsNeural(true); setStatus('')
        const el = nancyVideo.current!
        el.muted = true
        const ready = { rtc: false, ws: false, mic: false, greeted: false }
        neuralReady.current = ready
        const greet = () => {
          if (ready.rtc && ready.ws && ready.mic && !ready.greeted) { ready.greeted = true; link.current?.send('session.greet', {}) }
        }
        neuralGreet.current = greet
        const nv = new NeuralVideo(t.offer_url, st => {
          if (st === 'reconnecting') setNote('Video connection unstable - reconnecting…')
          if (st === 'connected') { setNote(''); ready.rtc = true; greet() }
          if (st === 'failed' && alive) {
            setNote('Video connection lost - reconnecting. You can keep talking.')
            setTimeout(() => { if (alive) nv.connect(el).catch(() => setNote('Video unavailable - Nancy continues by voice.')) }, 2000)
          }
        })
        neural.current = nv
        const video = nv.connect(el).then(() => el.play().catch(() => {}))
          .catch(() => setNote('Video could not connect - Nancy continues by voice.'))
        const l = new VoiceLink(id, onEvent, () => {})
        link.current = l
        try { await l.start() } catch (x) { setNote(micErrorMessage(x)) }
        if (!alive) return
        await video
        const sink = (el as HTMLVideoElement & { setSinkId?: (id: string) => Promise<void> }).setSinkId
        if (sink && l.sinkId) await sink.call(el, l.sinkId).catch(() => {})
        el.muted = false
        await el.play().then(() => setNeedTap(false)).catch(() => setNeedTap(true))
        ready.mic = true; greet()
        return
      }
      const ss =`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}${t.signaling_url}`
      // UAV-039: microphone FIRST (the Bluetooth headset switches to headset mode), then the player MUTED; its audio
      // goes to the headset's hands-free output before it is unmuted. Before, the player played Nancy on the stereo
      // "Headphones" output first, the headset left headset mode and the mic ended at once ("Microphone disconnected").
      const l = new VoiceLink(id, onEvent, () => {})
      link.current = l
      try { await l.start() } catch (x) { setNote(micErrorMessage(x)) }
      if (!alive) return
      setPlayer(`${t.player_url}?ss=${encodeURIComponent(ss)}&AutoConnect=true&AutoPlayVideo=true&HoveringMouse=true&StartVideoMuted=true&HideUI=true`)
      setStatus('')
      // UAV-041: keep Nancy audible for the WHOLE call (the player may re-mute on reconnect); if the browser blocks
      // sound without a click, show "Tap to hear Nancy".
      // UAV-042: her voice is NOT in the <video>: the player plays it through its own hidden <audio> element (started
      // muted by StartVideoMuted). Route that element to the chosen output, then unmute + play it, for the whole call.
      const sinkSet = new WeakMap<Media, string>()
      while (alive) {
        const { video, audio } = findNancyMedia(playerFrame())
        if (video && video.videoWidth > 0) setNeedTap(await keepAudible([video, audio], l.sinkId, sinkSet))
        await new Promise(r => setTimeout(r, 500))
      }
    })()
    return () => { alive = false; link.current?.close(); neural.current?.close() }
  }, [id])

  const playerFrame = () => document.querySelector<HTMLIFrameElement>('iframe[title="Live Nancy video"]')
  async function tapToHear() {
    if (isNeural && nancyVideo.current) {
      await nancyVideo.current.play().then(() => setNeedTap(false)).catch(() => setNeedTap(true))
      return
    }
    const { video, audio } = findNancyMedia(playerFrame())
    setNeedTap(await keepAudible([video, audio], link.current?.sinkId || '', new WeakMap()))
  }

  function onEvent(e: NancyEvent) {
    const st = stageFor(e.type); if (st) setChatStage(st)
    if (e.type === 'session.ready' && neuralReady.current) { neuralReady.current.ws = true; neuralGreet.current?.() }
    if (e.type === 'mic.lost') setNote('Microphone disconnected - plug your headset back in; it reconnects by itself.')
    if (e.type === 'mic.silent') setNote('Your microphone (' + (e.payload.label || 'microphone') + ') is sending no sound. For a Bluetooth headset: switch it off and on, or remove and pair it again in Windows Bluetooth settings, then check Windows Sound > Input.')
    if (e.type === 'mic.restored') setNote('Microphone reconnected')
    if (e.type === 'session.notice') setNote(e.payload.message)
    const up = (role: Line['role'], text: string) => setLines(ls => ls.some(l => l.id === e.turn_id) ? ls.map(l => l.id === e.turn_id ? { ...l, text } : l) : [...ls, { id: e.turn_id!, role, text }])
    if (e.type === 'transcript.final') up('user', e.payload.text)
    if (e.type === 'assistant.response') { up('assistant', e.payload.text); setCaption(e.payload.text) }
    if (e.type === 'assistant.finished') setTimeout(() => setCaption(''), 4000)
  }
  async function save() {
    try {
      const r = conv ? await api<{ id: string; version: number }>(`/conversations/${conv.id}/save`, { method: 'POST', body: { avatar_session_id: id, expected_version: conv.version } })
        : await api<{ id: string; version: number }>('/conversations', { method: 'POST', body: { avatar_session_id: id } })
      setConv({ id: r.id, version: r.version }); setNote('Saved')
    } catch (x) { setNote(x instanceof Error ? x.message : 'Could not save') }
  }
  async function end() { link.current?.close(); neural.current?.close(); await api(`/sessions/${id}/end`, { method: 'POST' }).catch(() => {}); nav('/video') }
  const fullscreen = () => document.fullscreenElement ? document.exitFullscreen() : stage.current?.requestFullscreen()

  return (
    <div className="flex h-full">
      <HistoryPanel mode="video" />
      <div ref={stage} className="relative flex-1 bg-black">
        <video ref={nancyVideo} playsInline autoPlay aria-label="Live Nancy video"
          className={`h-full w-full object-contain ${isNeural ? '' : 'hidden'}`} />
        {isNeural ? null : player ? <iframe title="Live Nancy video" src={player} allow="autoplay; fullscreen" className="h-full w-full border-0" />
          : <div className="grid h-full place-items-center bg-cover bg-center" style={{ backgroundImage: 'url(/nancy-poster.jpg)' }}>
            <p role="status" className="rounded-full bg-black/60 px-5 py-2 text-white">{status}</p></div>}
        <span className="absolute left-5 top-5 flex items-center gap-2 rounded-full bg-black/60 px-3 py-1 text-xs font-semibold text-white"><span className="h-2 w-2 rounded-full bg-red-500" />LIVE</span>
        <span className="absolute left-1/2 top-5 -translate-x-1/2 rounded-full bg-black/60 px-4 py-1.5 text-sm font-semibold text-white">Nancy <span className="font-normal text-slate-300">· AI assistant</span></span>
        {caption && <p aria-live="polite" className="absolute inset-x-8 bottom-28 mx-auto max-w-3xl rounded-2xl bg-black/70 px-6 py-4 text-white">"{caption}"</p>}
        {needTap && <button onClick={tapToHear} className="btn-cta absolute left-1/2 top-1/2 z-10 -translate-x-1/2 -translate-y-1/2">Tap to hear Nancy</button>}
        {note && <p role="status" className="absolute right-5 top-5 rounded-full bg-black/60 px-4 py-1.5 text-sm text-accent-cyan">{note}</p>}
        <div className="absolute inset-x-0 bottom-5 flex justify-center gap-4">
          {[
            { i: muted ? <MicOff size={18} /> : <Mic size={18} />, l: muted ? 'Unmute' : 'Mute', f: () => { setMuted(!muted); link.current?.setMuted(!muted) } },
            { i: <Video size={18} />, l: camOn ? 'Camera off' : 'Camera', f: () => toggleCamera() },
            { i: <Globe size={18} />, l: 'Language', f: undefined, d: true },
            { i: panel ? <PanelRightClose size={18} /> : <PanelRightOpen size={18} />, l: panel ? 'Hide Panel' : 'Show Panel', f: () => setPanel(!panel) },
            { i: <Maximize size={18} />, l: 'Fullscreen', f: fullscreen },
            { i: <Bookmark size={18} />, l: conv ? 'Save again' : 'Save', f: save, d: !lines.length },
          ].map(b => (
            <div key={b.l} className="flex flex-col items-center gap-1">
              <button onClick={b.f} disabled={b.d} aria-label={b.l} className="grid h-12 w-12 place-items-center rounded-xl border border-white/20 bg-black/50 text-white hover:bg-black/70 disabled:opacity-40">{b.i}</button>
              <span className="text-[11px] text-slate-200">{b.l}</span></div>))}
          <div className="flex flex-col items-center gap-1">
            <button onClick={end} aria-label="End Session" className="grid h-12 w-12 place-items-center rounded-xl bg-red-600 text-white hover:bg-red-500"><PhoneOff size={18} /></button>
            <span className="text-[11px] text-red-300">End Session</span></div>
        </div>
      </div>
      {panel && (
        <aside aria-label="Live transcript" className="flex w-[330px] flex-col border-l border-line bg-ink-900">
          <div className="border-b border-line p-4"><div className="eyebrow mb-2">Your camera</div>
            <div className="relative h-32 overflow-hidden rounded-xl border border-line bg-black">
              <video ref={camVideo} muted playsInline aria-label="Your camera preview" className={`h-full w-full object-cover ${camOn ? '' : 'hidden'}`} />
              {!camOn && <button onClick={() => toggleCamera()} className="absolute inset-0 grid place-items-center text-xs text-muted hover:text-white">Turn on camera so Nancy can see you</button>}
              {camOn && <span className="absolute bottom-1 left-2 rounded-full bg-black/60 px-2 text-[10px] text-white">YOU</span>}
            </div>
            {camOn && cams.length > 1 && <select aria-label="Camera" value={camId} onChange={e => toggleCamera(e.target.value)} className="field mt-2 py-1.5 text-xs">
              {cams.map(c => <option key={c.deviceId} value={c.deviceId}>{c.label || 'Camera'}</option>)}</select>}</div>
          <div className="px-4 pt-4"><div className="eyebrow mb-2">Nancy's voice</div>
            <VoicePicker className="w-full" onSwitch={v => link.current?.send('voice.set', { voice: v })} /></div>
          <h2 className="flex items-center gap-2 px-4 pt-4 text-xs font-semibold tracking-widest text-muted"><span className="h-2 w-2 rounded-full bg-accent-green" />LIVE TRANSCRIPT</h2>
          <div className="flex-1 space-y-3 overflow-y-auto p-4" aria-live="polite">
            {!lines.length && <p className="text-sm text-muted">Speak to Nancy - your words and hers appear here.</p>}
            {lines.map(l => <p key={l.id} data-line={l.role} className={`max-w-[85%] rounded-2xl px-4 py-3 text-sm ${l.role === 'user' ? 'ml-auto bg-ink-800 text-white' : 'border border-accent/30 bg-accent-soft/40 text-slate-100'}`}>{l.text}</p>)}
            <ChatStatus stage={chatStage} />
          </div>
        </aside>)}
    </div>
  )
}

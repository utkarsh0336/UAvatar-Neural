import { api } from './api'
// Browser side of a voice session: microphone -> 16 kHz PCM16 over the WebSocket; Nancy's PCM chunks -> speakers.
// The browser's echo cancellation keeps Nancy's voice out of the microphone.
export type NancyEvent = { type: string; turn_id?: string; event_id: number; payload: Record<string, any> }

const WORKLET = `
class Down extends AudioWorkletProcessor {
  constructor() { super(); this.buf = []; this.ratio = sampleRate / 16000; this.acc = 0; this.n = 0; this.pos = 0 }
  process(inputs) {
    const ch = inputs[0][0]; if (!ch) return true
    if (this.ratio <= 1.0001) { for (let i = 0; i < ch.length; i++) this.buf.push(ch[i]) }   // context already at 16 kHz
    else for (let i = 0; i < ch.length; i++) {        // box low-pass while decimating: no aliasing hiss
      this.acc += ch[i]; this.n++; this.pos++
      if (this.pos >= this.ratio) { this.buf.push(this.acc / this.n); this.acc = 0; this.n = 0; this.pos -= this.ratio }
    }
    if (this.buf.length >= 1600) {
      const out = new Int16Array(this.buf.length)
      for (let i = 0; i < out.length; i++) out[i] = Math.max(-1, Math.min(1, this.buf[i])) * 32767
      this.port.postMessage(out.buffer, [out.buffer]); this.buf = []
    }
    return true
  }
}
registerProcessor('down16k', Down)`

export class VoiceLink {
  ws: WebSocket | null = null
  private ctx: AudioContext | null = null
  private stream: MediaStream | null = null
  private playAt = 0
  private playing: AudioBufferSourceNode[] = []
  muted = false
  level = 0
  private replyTurn = ''
  private lead = 0.3                                   // seconds buffered before a reply starts (adaptive, <= 0.6)
  underruns = 0
  playedChunks = 0
  sinkId = ''
  rms = 0
  frames = 0
  sentBytes = 0
  private lastFrameAt = 0
  private lastSoundAt = performance.now()
  private silentTold = false
  private watch: number | undefined
  heardAny = false
  private lost = false
  private closed = false
  private reopening = false
  private node: AudioWorkletNode | null = null
  private src: MediaStreamAudioSourceNode | null = null
  private out: DynamicsCompressorNode | null = null

  constructor(private sessionId: string, private onEvent: (e: NancyEvent) => void, private onClose: (code: number) => void) {}

  async start() {
    this.stream = await openMicrophone()
    if (this.closed) { releaseMicrophone(this.stream); return }   // page left while opening
    // 16 kHz context = the browser resamples (best quality). Firefox creates it but refuses to connect a 48 kHz mic
    // to it: then fall back to the device rate and the worklet's own low-pass decimation.
    // Play through the SAME headset's hands-free output. Opening its stereo "Headphones" output switches a Bluetooth
    // headset out of headset mode and the microphone track ends at once (root cause UAV-027). Calls (Meet) do this too.
    this.sinkId = await callOutputFor(this.stream)
    const sink = this.sinkId ? { sinkId: this.sinkId } : {}
    let src: MediaStreamAudioSourceNode
    try {
      this.ctx = new AudioContext({ sampleRate: 16000, ...sink } as AudioContextOptions)
      src = this.ctx.createMediaStreamSource(this.stream)
    } catch {
      await this.ctx?.close().catch(() => {})
      this.ctx = new AudioContext(sink as AudioContextOptions)
      src = this.ctx.createMediaStreamSource(this.stream)
    }
    await this.ctx.audioWorklet.addModule(URL.createObjectURL(new Blob([WORKLET], { type: 'application/javascript' })))
    const node = new AudioWorkletNode(this.ctx, 'down16k')
    this.node = node; this.src = src
    src.connect(node)
    this.keepRunning()
    if (!this.closed) (window as unknown as Record<string, unknown>).__uavatarMic = this   // diagnostics: the live link only
    // A working microphone always delivers some signal. No frames, or only exact digital zeros, for 4 s = the device
    // sends no audio (seen with a Bluetooth headset whose microphone link did not start): say so, don't fake "OK".
    this.lastSoundAt = performance.now()
    this.watch = window.setInterval(() => {
      if (this.closed || this.lost || this.muted || this.silentTold) return
      if (performance.now() - this.lastSoundAt > 4000) {
        this.silentTold = true
        this.onEvent({ type: 'mic.silent', event_id: 0, payload: { label: this.stream?.getAudioTracks()[0]?.label || '' } })
      }
    }, 1000)
    this.watchTrack()
    navigator.mediaDevices.addEventListener('devicechange', this.onDeviceChange)
    this.out = this.ctx.createDynamicsCompressor()      // even loudness between sentences, no clipping
    this.out.threshold.value = -20; this.out.ratio.value = 3; this.out.attack.value = 0.005; this.out.release.value = 0.2
    this.out.connect(this.ctx.destination)
    node.port.onmessage = m => {
      const pcm = new Int16Array(m.data); let e = 0
      for (let i = 0; i < pcm.length; i += 8) e += pcm[i] * pcm[i]
      this.rms = Math.sqrt(e / (pcm.length / 8)); this.frames++; this.lastFrameAt = performance.now()
      if (this.rms > 0) { this.lastSoundAt = this.lastFrameAt; this.silentTold = false; this.heardAny = true }
      this.level = Math.min(1, this.rms / 3000)                                 // 0..1 for the meter / waveform
      if (!this.muted && !this.lost && this.ws?.readyState === WebSocket.OPEN) { this.ws.send(m.data); this.sentBytes += pcm.byteLength }
    }
    // Public site (Vercel): the voice socket goes straight to the Nancy PC, authenticated by a single-use ticket sent
    // as the first message (cookies are not sent cross-site; nothing secret in the URL). Local: same origin + cookie.
    const cfg = await api<{ ws_base: string }>('/live/config').catch(() => ({ ws_base: '' }))
    const ticket = cfg.ws_base ? (await api<{ ticket: string }>(`/sessions/${this.sessionId}/ws-ticket`)).ticket : ''
    const base = cfg.ws_base || `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}`
    this.ws = new WebSocket(`${base}/api/v1/sessions/${this.sessionId}/events`)
    this.ws.onopen = () => {   // auth first (cross-site), then the mic type: Nancy keeps her echo guard unless it is a headset
      if (ticket) this.ws?.send(JSON.stringify({ type: 'auth', ticket }))
      this.sendMicInfo()
    }
    this.ws.onmessage = m => {
      const e = JSON.parse(m.data) as NancyEvent
      if (e.type === 'assistant.speaking') this.play(e.payload.pcm, e.payload.sr, e.turn_id || '')
      if (e.type === 'session.interrupted') this.stopPlayback()
      this.onEvent(e)
    }
    this.ws.onclose = c => this.onClose(c.code)
  }

  private play(b64: string, sr: number, turn = '') {
    if (!this.ctx || !b64) return
    const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0))
    const pcm = new Int16Array(bytes.buffer, 0, bytes.length >> 1)
    const buf = this.ctx.createBuffer(1, pcm.length, sr)
    const ch = buf.getChannelData(0)
    for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 32768
    const src = this.ctx.createBufferSource()
    src.buffer = buf; src.connect(this.out || this.ctx.destination)
    const now = this.ctx.currentTime
    const sameReply = turn === this.replyTurn
    this.replyTurn = turn
    if (this.playAt < now + 0.02) {                    // first chunk of a reply, or the queue ran dry (underrun)
      if (sameReply && this.playAt > 0) { this.underruns++; this.lead = Math.min(0.6, this.lead + 0.05) }   // adapt
      this.playAt = now + this.lead
    }
    src.start(this.playAt); this.playAt += buf.duration
    this.playedChunks++
    this.playing.push(src); src.onended = () => { this.playing = this.playing.filter(s => s !== src) }
  }

  get speaking() { return this.playing.length > 0 }

  stopPlayback() { this.playing.forEach(s => { try { s.stop() } catch { /* already ended */ } }); this.playing = []; this.playAt = 0 }

  send(type: string, payload: Record<string, unknown> = {}) { if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify({ type, payload })) }

  setMuted(m: boolean) { this.muted = m; this.send('mic.set', { enabled: !m }) }

  interrupt() { this.stopPlayback(); this.send('session.interrupt') }

  close() {
    this.closed = true
    window.clearInterval(this.watch)
    navigator.mediaDevices?.removeEventListener?.('devicechange', this.onDeviceChange)
    this.ws?.close(); releaseMicrophone(this.stream); this.ctx?.close().catch(() => {}); this.ws = null
  }

  private sendMicInfo() {
    const headset = /headset|headphone|bluetooth|hands-free|earbud|airpods/i.test(this.stream?.getAudioTracks()[0]?.label || '')
    this.send('mic.info', { headset })
  }

  private keepRunning() {
    const ctx = this.ctx
    if (!ctx) return
    ctx.resume().catch(() => {})
    ctx.onstatechange = () => { if (!this.closed && ctx.state !== 'running' && ctx.state !== 'closed') ctx.resume().catch(() => {}) }
  }

  /** Diagnostics: is audio really flowing? (also on window.__uavatarMic) */
  stats() {
    const t = this.stream?.getAudioTracks()[0]
    return { ctx: this.ctx?.state, track: t?.readyState, trackMuted: t?.muted, label: t?.label, frames: this.frames,
      rms: Math.round(this.rms), sentBytes: this.sentBytes, playedChunks: this.playedChunks, underruns: this.underruns, msSinceFrame: Math.round(performance.now() - this.lastFrameAt), lost: this.lost, muted: this.muted }
  }

  // The mic stopped (unplugged / Bluetooth dropped): say so, never switch to the webcam mic, and reconnect by itself
  // when a headset or external mic is available again - no page reload.
  private watchTrack() {
    this.stream?.getAudioTracks().forEach(t => {
      const lose = () => {
        if (this.lost || this.closed) return
        this.lost = true; this.onEvent({ type: 'mic.lost', event_id: 0, payload: {} }); this.onDeviceChange()
        // A Bluetooth headset that only switched modes fires no device change: keep retrying by itself (UAV-039)
        const retry = window.setInterval(() => { if (!this.lost || this.closed) window.clearInterval(retry); else this.onDeviceChange() }, 2000)
      }
      t.onended = lose
    })
  }

  private onDeviceChange = async () => {
    if (!this.lost || this.closed || this.reopening || !this.ctx || !this.node) return
    this.reopening = true
    let s: MediaStream | null = null
    try {
      s = await openMicrophone()                       // +1 hold on s
      if (this.closed) return
      const src = this.ctx.createMediaStreamSource(s)
      this.src?.disconnect(); src.connect(this.node); this.src = src
      this.keepRunning()
      const since = performance.now()
      for (let i = 0; i < 30 && !(this.lastSoundAt > since); i++) await new Promise(r => setTimeout(r, 100))
      if (!(this.lastSoundAt > since)) throw new Error('no sound from the reconnected microphone')
      const old = this.stream
      this.stream = s; s = null                        // kept: its hold now belongs to this.stream
      releaseMicrophone(old)                           // the old (or same, re-held) stream's previous hold
      this.lost = false; this.watchTrack()
      this.sendMicInfo()                               // the reconnected mic may be a different kind (UAV-032)
      this.onEvent({ type: 'mic.restored', event_id: 0, payload: { label: this.stream.getAudioTracks()[0]?.label || '' } })
    } catch { /* still no usable mic: wait for the next device change */ } finally {
      if (s) releaseMicrophone(s)                       // not kept (failed / page closed): drop this attempt's hold
      this.reopening = false
    }
  }
}

// Never the webcam's microphone: the owner talks through a headset or an external microphone.
const WEBCAM = /\bweb ?cam\b|\bc270\b|\bc920\b|\bcam(era)?\b/i   // whole words only
const PREFERRED = /headset|headphone|earphone|rockerz|usb|external|yeti|blue|rode|shure|fifine|boya/i
const CAPTURE = { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1, ...({ voiceIsolation: true } as object) }

export async function listMicrophones(): Promise<MediaDeviceInfo[]> {
  let devs = await navigator.mediaDevices.enumerateDevices()
  if (devs.some(d => d.kind === 'audioinput' && !d.label)) {
    // Labels appear only after permission. Ask through the Windows *communications* device (normally the headset),
    // never the default device - on this PC the default was the webcam mic, opened while the camera used it.
    const s = await navigator.mediaDevices.getUserMedia({ audio: { deviceId: 'communications', ...CAPTURE } })
    hold(s); releaseMicrophone(s)            // kept briefly: the real open right after reuses it (no Bluetooth flap)
    devs = await navigator.mediaDevices.enumerateDevices()
  }
  return devs.filter(d => d.kind === 'audioinput' && d.deviceId !== 'default' && d.deviceId !== 'communications' && !WEBCAM.test(d.label))
}
export async function pickMicrophone(): Promise<string> {
  // A blocked permission must not look like missing hardware: rethrow it so pages show the permission message.
  const mics = await listMicrophones().catch((e: unknown) => {
    if (isPermissionError(e)) throw e
    return [] as MediaDeviceInfo[]
  })
  let saved = ''
  try { saved = localStorage.getItem('uavatar.mic') || '' } catch { /* private mode */ }
  return (mics.find(m => m.deviceId === saved) || mics.find(m => PREFERRED.test(m.label)) || mics[0])?.deviceId || ''
}

export const isPermissionError = (x: unknown) => x instanceof DOMException && (x.name === 'NotAllowedError' || x.name === 'SecurityError')
/** The message for a microphone start-up failure: blocked permission, no headset, or anything else (busy device...). */
export function micErrorMessage(x: unknown): string {
  if (isPermissionError(x)) return 'Microphone access is blocked - allow it in the browser and reload.'
  if (x instanceof Error && x.message.startsWith('No headset')) return x.message
  const why = x instanceof Error && x.message ? ` (${x.message})` : ''
  return `Microphone could not start - close other apps using it and reload.${why}`
}

/** The single capture stream: the remembered / headset / external mic, opened once with call-style processing. */
// ONE capture of the headset for the whole page (UAV-027 root cause): stopping a Bluetooth capture switches the headset
// out of headset mode a moment later, which ENDED a capture opened right after it (permission check, a second start
// in development, reconnect). Streams are shared, and a release waits 1.5 s so a quick reopen just takes it over.
const holds = new Map<MediaStream, { refs: number; timer: number | undefined }>()
let current: MediaStream | null = null                 // the stream a new open may reuse
const deviceOf = (s: MediaStream) => s.getAudioTracks()[0]?.getSettings().deviceId || ''
const live = (s: MediaStream | null) => !!s && s.getAudioTracks().some(t => t.readyState === 'live')
function hold(s: MediaStream) {
  const h = holds.get(s) || { refs: 0, timer: undefined }
  window.clearTimeout(h.timer); h.refs++; holds.set(s, h); current = s
}
export function releaseMicrophone(s: MediaStream | null) {
  if (!s) return
  const h = holds.get(s)
  if (!h) { s.getTracks().forEach(t => t.stop()); return }
  h.refs = Math.max(0, h.refs - 1)
  if (h.refs === 0) h.timer = window.setTimeout(() => {
    if (h.refs === 0) { s.getTracks().forEach(t => t.stop()); holds.delete(s); if (current === s) current = null }
  }, 1500)
}

export async function openMicrophone(): Promise<MediaStream> {
  const id = await pickMicrophone()
  if (!id) throw new Error('No headset or external microphone found. Plug one in and try again.')
  if (current && live(current) && deviceOf(current) === id) { hold(current); return current }
  // A Bluetooth headset needs a moment to switch from its stereo (playback) mode to its headset (mic) mode, and
  // another app may just be releasing it: "Could not start audio source" (NotReadableError) is retried briefly.
  let s: MediaStream | null = null
  for (let attempt = 0; !s; attempt++) {
    try { s = await navigator.mediaDevices.getUserMedia({ audio: { deviceId: { exact: id }, ...CAPTURE } }) }
    catch (e) { if (!(e instanceof DOMException && e.name === 'NotReadableError') || attempt >= 7) throw e; await new Promise(r => setTimeout(r, 1000)) }
  }
  if (WEBCAM.test(s.getAudioTracks()[0]?.label || '')) { s.getTracks().forEach(t => t.stop()); throw new Error('No headset or external microphone found. Plug one in and try again.') }
  hold(s)
  return s
}

/** UAV-041: where Nancy is heard. The user's Speaker choice (Voice AI setup) wins. Automatic (no choice): the headset if
 *  one is connected, otherwise the Windows default output (speakers). A Bluetooth headset whose microphone is in use is
 *  always played on its hands-free output, never its stereo "Headphones" output, which would end the mic (UAV-027).
 *  '' = browser/Windows default. */
const HEADSET_OUT = /headset|headphone|earphone|earbud|hands-free|rockerz|airpods|buds/i
// The silent output the video workers' Unreal plays into (backend unreal_audio_device): choosing it = hearing nothing
const SILENT_OUT = /digital output|s\/?pdif/i
const tag = (label: string) => label.match(/\(([^)]+)\)/)?.[1] || ''   // text in the first brackets, '' if none
export async function listSpeakers(): Promise<MediaDeviceInfo[]> {
  const devs = await navigator.mediaDevices.enumerateDevices()
  return devs.filter(d => d.kind === 'audiooutput' && d.deviceId !== 'default' && d.deviceId !== 'communications' && d.label && !SILENT_OUT.test(d.label))
}
export function savedSpeaker(): string { try { return localStorage.getItem('uavatar.speaker') || '' } catch { return '' } }
export async function callOutputFor(stream: MediaStream): Promise<string> {
  try {
    const t = stream.getAudioTracks()[0]
    const devs = await navigator.mediaDevices.enumerateDevices()
    const outs = devs.filter(d => d.kind === 'audiooutput' && !['default', 'communications'].includes(d.deviceId))
    const micDev = devs.find(d => d.kind === 'audioinput' && d.deviceId === t?.getSettings().deviceId)
    const btMic = !!micDev && /bluetooth|headset|hands-free/i.test(micDev.label)
    // same physical device: same groupId, or the same non-empty name in brackets (names without brackets never match)
    const sameAsMic = (d: MediaDeviceInfo) => !!micDev && ((!!d.groupId && d.groupId === micDev.groupId) || (!!tag(d.label) && tag(d.label) === tag(micDev.label)))
    const handsFree = outs.find(d => sameAsMic(d) && /hands-free|headset/i.test(d.label) && !/headphones/i.test(d.label))
    const chosen = outs.find(d => d.deviceId === savedSpeaker() && !SILENT_OUT.test(d.label))
    if (chosen) return btMic && sameAsMic(chosen) && handsFree ? handsFree.deviceId : chosen.deviceId
    if (btMic && handsFree) return handsFree.deviceId          // automatic, Bluetooth headset in use: its hands-free output
    // automatic otherwise: a connected headset/headphones (its stereo output is fine when its mic is not in use), else speakers
    return outs.find(d => HEADSET_OUT.test(d.label) && !/hands-free/i.test(d.label))?.deviceId || ''
  } catch { return '' }
}

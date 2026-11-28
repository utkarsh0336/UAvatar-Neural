// UAV-NEURAL-001: receive-only WebRTC for a neural video call. Nancy's video AND voice arrive in one stream from the
// session's own OpenTalking/QuickTalk renderer (the same audio drives her lips). Signalling goes through the backend's
// owner-checked /sessions/{id}/neural/offer; the browser never sends media on this connection.
import { api } from './api'

export type NeuralState = 'connecting' | 'connected' | 'reconnecting' | 'failed' | 'closed'

export class NeuralVideo {
  private pc: RTCPeerConnection | null = null
  constructor(private offerUrl: string, private onState: (s: NeuralState) => void) {}

  async connect(el: HTMLVideoElement): Promise<void> {
    this.close()
    this.onState('connecting')
    const pc = new RTCPeerConnection()
    this.pc = pc
    pc.addTransceiver('video', { direction: 'recvonly' })
    pc.addTransceiver('audio', { direction: 'recvonly' })
    const stream = new MediaStream()
    pc.ontrack = ev => { stream.addTrack(ev.track); el.srcObject = stream }
    pc.onconnectionstatechange = () => {
      const s = pc.connectionState
      if (s === 'connected') this.onState('connected')
      else if (s === 'disconnected') this.onState('reconnecting')
      else if (s === 'failed') this.onState('failed')
    }
    await pc.setLocalDescription(await pc.createOffer())
    await iceGathered(pc)                      // the renderer does not take trickled candidates
    const local = pc.localDescription!
    // the backend proxy path is relative to /api/v1 (the api() helper adds it and the CSRF header)
    const ans = await api<{ sdp: string; type: RTCSdpType }>(this.offerUrl.replace(/^\/api\/v1/, ''),
      { method: 'POST', body: { sdp: local.sdp, type: local.type } })
    await pc.setRemoteDescription(ans)
  }

  close() {
    if (this.pc) { this.pc.close(); this.pc = null; this.onState('closed') }
  }
}

function iceGathered(pc: RTCPeerConnection, timeoutMs = 3000): Promise<void> {
  if (pc.iceGatheringState === 'complete') return Promise.resolve()
  return new Promise(resolve => {
    const t = setTimeout(resolve, timeoutMs)
    pc.addEventListener('icegatheringstatechange', () => {
      if (pc.iceGatheringState === 'complete') { clearTimeout(t); resolve() }
    })
  })
}

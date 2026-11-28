// UAV-017: the user's camera, independent of the microphone. Preview stays in the browser; a small JPEG goes to this
// session's Nancy worker about every 1.5 s (memory only there, never stored). Stops fully when off or session ends.
export async function listCameras(): Promise<MediaDeviceInfo[]> {
  return (await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === 'videoinput')
}

function csrf(): string {
  const m = document.cookie.match(/(?:^|; )uavatar_csrf=([^;]+)/)
  return m ? decodeURIComponent(m[1]) : ''
}

export class CameraLink {
  stream: MediaStream | null = null
  private timer: number | undefined
  private canvas = document.createElement('canvas')

  constructor(private sessionId: string, private video: HTMLVideoElement) {}

  async start(deviceId?: string) {
    this.stop(false)
    this.stream = await navigator.mediaDevices.getUserMedia({ video: { ...(deviceId ? { deviceId: { exact: deviceId } } : {}), width: 640, height: 480 }, audio: false })
    this.video.srcObject = this.stream
    await this.video.play().catch(() => {})
    this.canvas.width = 320; this.canvas.height = 240
    this.timer = window.setInterval(() => this.send(), 1500)
  }

  private send() {
    if (!this.stream || this.video.readyState < 2) return
    this.canvas.getContext('2d')?.drawImage(this.video, 0, 0, 320, 240)
    this.canvas.toBlob(b => {
      if (b) fetch(`/api/v1/sessions/${this.sessionId}/frame`, { method: 'POST', credentials: 'include', body: b,
        headers: { 'Content-Type': 'image/jpeg', 'X-CSRF-Token': csrf() } }).catch(() => {})
    }, 'image/jpeg', 0.7)
  }

  stop(tellServer = true) {
    window.clearInterval(this.timer); this.timer = undefined
    this.stream?.getTracks().forEach(t => t.stop()); this.stream = null
    this.video.srcObject = null
    if (tellServer) fetch(`/api/v1/sessions/${this.sessionId}/camera-off`, { method: 'POST', credentials: 'include',
      headers: { 'X-CSRF-Token': csrf() } }).catch(() => {})
  }
}

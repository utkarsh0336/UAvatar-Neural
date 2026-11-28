import { listMicrophones, pickMicrophone } from './voice'

const mic = (deviceId: string, label: string) => ({ deviceId, label, kind: 'audioinput' }) as MediaDeviceInfo
function devices(list: MediaDeviceInfo[]) {
  Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { enumerateDevices: async () => list, getUserMedia: async () => ({ getTracks: () => [] }) } })
}

describe('microphone choice', () => {
  it('never offers a webcam mic; whole-word match keeps names like Camden', async () => {
    devices([mic('default', 'Default'), mic('w', 'Microphone (Logi C270 HD WebCam)'), mic('c', 'HD Camera Mic'), mic('h', 'Headset (Rockerz 558)'), mic('k', 'Camden USB Mic')])
    expect((await listMicrophones()).map(m => m.deviceId)).toEqual(['h', 'k'])
    expect(await pickMicrophone()).toBe('h')
  })
  it('only a webcam mic -> no device chosen (session shows "No headset or external microphone found")', async () => {
    devices([mic('w', 'Microphone (Logi C270 HD WebCam)')])
    expect(await pickMicrophone()).toBe('')
  })
  it('blocked permission is reported as blocked, not as missing hardware', async () => {
    Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: {
      enumerateDevices: async () => [mic('x', '')], getUserMedia: async () => { throw new DOMException('denied', 'NotAllowedError') } } })
    await expect(pickMicrophone()).rejects.toMatchObject({ name: 'NotAllowedError' })
  })
  it('only a denied permission says blocked; a busy mic gets the general message', async () => {
    const { micErrorMessage } = await import('./voice')
    expect(micErrorMessage(new DOMException('x', 'NotAllowedError'))).toMatch(/blocked/)
    expect(micErrorMessage(new DOMException('busy', 'NotReadableError'))).toMatch(/could not start/)
    expect(micErrorMessage(new Error('No headset or external microphone found.'))).toMatch(/No headset/)
  })
  it('busy microphone (NotReadableError) is retried and then opens', async () => {
    let calls = 0
    const track = { label: 'Headset (Rockerz 558)', stop() {}, onended: null }
    Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: {
      enumerateDevices: async () => [mic('h', 'Headset (Rockerz 558)')],
      getUserMedia: async () => { if (++calls <= 2) throw new DOMException('busy', 'NotReadableError'); return { getAudioTracks: () => [track], getTracks: () => [track] } } } })
    const { openMicrophone } = await import('./voice')
    const s = await openMicrophone()
    expect(calls).toBe(3); expect(s.getAudioTracks()[0].label).toMatch(/Headset/)
  }, 10000)
  it('mic ended, then a device change -> reconnects and sends mic.restored', async () => {
    const track = { label: 'Headset (Rockerz 558)', stop() {}, onended: null as null | (() => void) }
    Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: {
      enumerateDevices: async () => [mic('h', 'Headset (Rockerz 558)')], addEventListener() {}, removeEventListener() {},
      getUserMedia: async () => ({ getAudioTracks: () => [track], getTracks: () => [track] }) } })
    const { VoiceLink } = await import('./voice')
    const events: string[] = []
    const link = new VoiceLink('s1', e => events.push(e.type), () => {}) as unknown as Record<string, unknown>
    link.ctx = { resume: async () => {}, createMediaStreamSource: () => ({ connect() { setTimeout(() => { link.lastSoundAt = performance.now() + 1 }, 50) }, disconnect() {} }) }
    link.node = {}; link.lost = true
    await (link.onDeviceChange as () => Promise<void>)()
    expect(events).toContain('mic.restored'); expect(link.lost).toBe(false)
  })
  it('after a reconnect the new mic type is sent (echo guard follows the device)', async () => {
    const track = { label: 'USB Microphone (Fifine)', readyState: 'live', getSettings: () => ({ deviceId: 'u' }), stop() {}, onended: null }
    Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: {
      enumerateDevices: async () => [mic('u', 'USB Microphone (Fifine)')], addEventListener() {}, removeEventListener() {},
      getUserMedia: async () => ({ getAudioTracks: () => [track], getTracks: () => [track] }) } })
    const { VoiceLink } = await import('./voice')
    const link = new VoiceLink('s1', () => {}, () => {}) as unknown as Record<string, unknown>
    const sent: string[] = []
    link.ws = { readyState: 1, send: (m: string) => sent.push(m) }
    link.ctx = { resume: async () => {}, createMediaStreamSource: () => ({ connect() { setTimeout(() => { link.lastSoundAt = performance.now() + 1 }, 50) }, disconnect() {} }) }
    link.node = {}; link.lost = true
    await (link.onDeviceChange as () => Promise<void>)()
    expect(sent.map(m => JSON.parse(m))).toContainEqual({ type: 'mic.info', payload: { headset: false } })
  })
  it('reconnect with no audio arriving is NOT reported as reconnected', async () => {
    const track = { label: 'Headset (Rockerz 558)', stop() {}, onended: null as null | (() => void) }
    Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: {
      enumerateDevices: async () => [mic('h', 'Headset (Rockerz 558)')], addEventListener() {}, removeEventListener() {},
      getUserMedia: async () => ({ getAudioTracks: () => [track], getTracks: () => [track] }) } })
    const { VoiceLink } = await import('./voice')
    const events: string[] = []
    const link = new VoiceLink('s1', e => events.push(e.type), () => {}) as unknown as Record<string, unknown>
    link.ctx = { resume: async () => {}, createMediaStreamSource: () => ({ connect() {}, disconnect() {} }) }
    link.node = {}; link.lost = true
    await (link.onDeviceChange as () => Promise<void>)()
    expect(events).not.toContain('mic.restored'); expect(link.lost).toBe(true)
  }, 10000)
  it('two failed reconnects, then leaving the page: the microphone is really stopped', async () => {
    let stops = 0
    const track = { label: 'Headset (Rockerz 558)', readyState: 'live', getSettings: () => ({ deviceId: 'h' }), stop() { stops++ }, onended: null }
    const stream = { getAudioTracks: () => [track], getTracks: () => [track] }
    Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: {
      enumerateDevices: async () => [mic('h', 'Headset (Rockerz 558)')], addEventListener() {}, removeEventListener() {},
      getUserMedia: async () => stream } })
    const { VoiceLink, openMicrophone } = await import('./voice')
    const link = new VoiceLink('s1', () => {}, () => {}) as unknown as Record<string, unknown>
    link.stream = await openMicrophone()                          // the session's own hold
    link.ctx = { resume: async () => {}, close: async () => {}, createMediaStreamSource: () => ({ connect() {}, disconnect() {} }) }
    link.node = {}; link.lost = true
    await (link.onDeviceChange as () => Promise<void>)()          // no sound -> fails
    await (link.onDeviceChange as () => Promise<void>)()          // fails again (same live stream re-held)
    ;(link.close as () => void)()
    await new Promise(r => setTimeout(r, 1700))
    expect(stops).toBeGreaterThan(0)
  }, 15000)
  it('playback buffer: run-dry inside a reply is counted and grows the lead; a new reply is not a run-dry', async () => {
    const { VoiceLink } = await import('./voice')
    const starts: number[] = []
    const ctx = { currentTime: 0, destination: {},
      createBuffer: (_c: number, n: number, sr: number) => ({ duration: n / sr, getChannelData: () => new Float32Array(n) }),
      createBufferSource: () => ({ buffer: null, connect() {}, start(t: number) { starts.push(t) }, onended: null }) }
    const link = new VoiceLink('s1', () => {}, () => {}) as unknown as Record<string, unknown>
    link.ctx = ctx
    const play = link.play as (b64: string, sr: number, turn: string) => void
    const chunk = btoa(String.fromCharCode(...new Uint8Array(32000)))        // 16000 samples = 1 s at 16 kHz
    play.call(link, chunk, 16000, 'a1')                                       // reply starts with 0.3 s lead
    play.call(link, chunk, 16000, 'a1')                                       // queued right after: gapless
    expect(starts).toEqual([0.3, 1.3]); expect(link.underruns).toBe(0)
    ctx.currentTime = 5                                                       // next chunk of the SAME reply is late
    play.call(link, chunk, 16000, 'a1')
    expect(link.underruns).toBe(1); expect(starts[2]).toBeCloseTo(5.35)       // lead grew 0.30 -> 0.35
    ctx.currentTime = 20                                                      // a NEW reply after a pause
    play.call(link, chunk, 16000, 'a2')
    expect(link.underruns).toBe(1); expect(starts[3]).toBeCloseTo(20.35)
  })
})

describe('speaker choice (UAV-041)', () => {
  const store = new Map<string, string>()
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: {
    getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => { store.set(k, v) }, removeItem: (k: string) => { store.delete(k) } } })
  const out = (deviceId: string, label: string, groupId = deviceId) => ({ deviceId, label, groupId, kind: 'audiooutput' }) as MediaDeviceInfo
  const inp = (deviceId: string, label: string, groupId = deviceId) => ({ deviceId, label, groupId, kind: 'audioinput' }) as MediaDeviceInfo
  const stream = (id: string) => ({ getAudioTracks: () => [{ getSettings: () => ({ deviceId: id }) }] }) as unknown as MediaStream
  const speakers = out('spk', 'Speakers (Realtek(R) Audio)')
  const btMic = inp('btm', 'Headset (Rockerz 558) (Bluetooth)', 'bt')
  const btStereo = out('bts', 'Headphones (Rockerz 558)', 'bt')
  const btHf = out('bth', 'Headset (Rockerz 558 Hands-Free)', 'bt')
  const pick = async (saved: string, list: MediaDeviceInfo[], mic: string) => {
    localStorage.setItem('uavatar.speaker', saved)
    devices(list)
    const { callOutputFor } = await import('./voice')
    return callOutputFor(stream(mic))
  }
  afterEach(() => localStorage.removeItem('uavatar.speaker'))
  it('automatic + Bluetooth headset connected: headset hands-free output (mic keeps working)', async () => {
    expect(await pick('', [speakers, btMic, btStereo, btHf], 'btm')).toBe('bth')
  })
  it('automatic + no headset: Windows default (speakers)', async () => {
    expect(await pick('', [speakers, inp('usb', 'USB Microphone')], 'usb')).toBe('')
  })
  it('automatic + wired headphones, other mic: the headphones', async () => {
    expect(await pick('', [speakers, out('wh', 'Headphones (USB Audio)'), inp('usb', 'USB Microphone')], 'usb')).toBe('wh')
  })
  it('user chose the speakers: speakers even with the headset connected', async () => {
    expect(await pick('spk', [speakers, btMic, btStereo, btHf], 'btm')).toBe('spk')
  })
  it('user chose the headset stereo output while its mic is in use: hands-free instead (never ends the mic)', async () => {
    expect(await pick('bts', [speakers, btMic, btStereo, btHf], 'btm')).toBe('bth')
  })
  it('the silent "Digital Output" is never offered, and a remembered one falls back to automatic', async () => {
    const dig = out('dig', 'Realtek Digital Output (Realtek(R) Audio)')
    devices([speakers, dig])
    const { listSpeakers } = await import('./voice')
    expect((await listSpeakers()).map(d => d.deviceId)).toEqual(['spk'])
    expect(await pick('dig', [speakers, dig, inp('usb', 'USB Microphone')], 'usb')).toBe('')
  })
  it('names without brackets are not treated as the same device as the mic', async () => {
    const m = inp('m1', 'Bluetooth Headset Mic', 'g1')
    const other = out('o1', 'Headset Output', 'g2')            // different device, no brackets, hands-free-like name
    expect(await pick('o1', [speakers, m, other], 'm1')).toBe('o1')   // chosen output kept, not remapped
  })
  it('a remembered speaker that is gone: automatic', async () => {
    expect(await pick('old', [speakers, inp('usb', 'USB Microphone')], 'usb')).toBe('')
  })
})

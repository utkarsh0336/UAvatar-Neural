import { _resetWarning, findNancyMedia, keepAudible, type Media } from './nancyAudio'

// UAV-042: a fake Pixel Streaming player - its hidden audio element starts muted + paused (StartVideoMuted), like Epic's.
function fakeMedia(opts: { blocked?: boolean; videoWidth?: number } = {}) {
  const m = { muted: true, paused: true, srcObject: {} as MediaStream, sink: '', videoWidth: opts.videoWidth ?? 0, plays: 0,
    setSinkId: async (id: string) => { m.sink = id },
    play: async () => { m.plays++; if (opts.blocked) throw new DOMException('no gesture', 'NotAllowedError'); m.paused = false } }
  return m
}
const asMedia = (m: unknown) => m as Media
function fakeFrame(video: unknown, internalAudio: unknown, domAudio: unknown = null) {
  return {
    contentDocument: { querySelector: (sel: string) => (sel === 'video' ? video : sel === 'audio' ? domAudio : null) },
    contentWindow: internalAudio === undefined ? {} : { pixelStreaming: { webRtcController: { streamController: { audioElement: internalAudio } } } },
  } as unknown as HTMLIFrameElement
}

describe('Nancy audible in video chat (UAV-042)', () => {
  beforeEach(() => _resetWarning())

  it("unmutes, plays and routes the player's hidden audio element to the chosen speaker", async () => {
    const video = fakeMedia({ videoWidth: 1280 }); const audio = fakeMedia()
    const { video: v, audio: a } = findNancyMedia(fakeFrame(video, audio))
    expect(a).toBe(audio)                                          // the old page only ever touched the <video>
    const needTap = await keepAudible([v, a], 'speakers-id', new WeakMap())
    expect(audio).toMatchObject({ muted: false, paused: false, sink: 'speakers-id' })
    expect(video).toMatchObject({ muted: false, paused: false, sink: 'speakers-id' })
    expect(needTap).toBe(false)
  })

  it('automatic output (empty sink id): plays on the default device, no re-routing', async () => {
    const audio = fakeMedia()
    await keepAudible([asMedia(audio)], '', new WeakMap())
    expect(audio).toMatchObject({ muted: false, paused: false, sink: '' })
  })

  it('routes each element once, not on every pass', async () => {
    const audio = fakeMedia(); let calls = 0; const set = audio.setSinkId
    audio.setSinkId = async (id: string) => { calls++; return set(id) }
    const seen = new WeakMap<Media, string>()
    for (let i = 0; i < 3; i++) await keepAudible([asMedia(audio)], 'spk', seen)
    expect(calls).toBe(1)
  })

  it('browser blocks sound: asks for a tap; one element playing while the other is blocked still asks (no flicker)', async () => {
    const ok = fakeMedia(); const blocked = fakeMedia({ blocked: true })
    expect(await keepAudible([asMedia(ok), asMedia(blocked)], '', new WeakMap())).toBe(true)
    expect(ok.paused).toBe(false)
  })

  it('player internals renamed: falls back to any <audio> in the player frame', async () => {
    const video = fakeMedia({ videoWidth: 1280 }); const domAudio = fakeMedia()
    expect(findNancyMedia(fakeFrame(video, undefined, domAudio)).audio).toBe(domAudio)
  })

  it('no audio element at all: warns once (never silently silent)', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const frame = fakeFrame(fakeMedia({ videoWidth: 1280 }), undefined, null)
    findNancyMedia(frame); findNancyMedia(frame)
    expect(warn).toHaveBeenCalledTimes(1)
    warn.mockRestore()
  })
})

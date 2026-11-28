// UAV-042: keep live Nancy audible in video chat.
// Her voice is NOT in the player's <video>: Epic's Pixel Streaming frontend plays it through its own hidden <audio>
// element, which StartVideoMuted leaves muted + paused. Pinned to the Pixel Streaming frontend shipped with UE 5.8
// (ps-infra SignallingWebServer/www/player.js, lib_pixelstreamingcommon_ue5_8_1). The internal path below is not a
// public interface, so any <audio> in the player frame is the fallback, and a warning is logged when neither exists.

export type Media = HTMLMediaElement & { setSinkId?: (id: string) => Promise<void> }
type PlayerWindow = { pixelStreaming?: { webRtcController?: { streamController?: { audioElement?: Media } } } }

let warned = false

export function findNancyMedia(frame: HTMLIFrameElement | null): { video: (Media & HTMLVideoElement) | null; audio: Media | null } {
  const doc = frame?.contentDocument
  const video = (doc?.querySelector("video") as (Media & HTMLVideoElement) | null) ?? null
  const internal = (frame?.contentWindow as unknown as PlayerWindow | null)?.pixelStreaming?.webRtcController?.streamController?.audioElement
  const audio = internal?.srcObject ? internal : ((doc?.querySelector('audio') as Media | null) ?? null)
  if (!audio && video && video.videoWidth > 0 && !warned) {
    warned = true
    console.warn("Nancy's voice: no audio element found in the Pixel Streaming player (player updated?) - she may be silent")
  }
  return { video, audio }
}

/** One pass: route every element to the chosen output, unmute and play it. Returns true when the browser still blocks
 *  sound after the pass (any element muted or paused) - only then is "Tap to hear Nancy" shown (no flicker). */
export async function keepAudible(media: (Media | null)[], sinkId: string, sinkSet: WeakMap<Media, string>): Promise<boolean> {
  const list = media.filter((m): m is Media => !!m)
  for (const m of list) {
    if (sinkId && m.setSinkId && sinkSet.get(m) !== sinkId) { await m.setSinkId(sinkId).catch(() => {}); sinkSet.set(m, sinkId) }
    if (m.muted || m.paused) { m.muted = false; await m.play().catch(() => {}) }
  }
  return list.some(m => m.muted || m.paused)
}

export const _resetWarning = () => { warned = false }   // tests only

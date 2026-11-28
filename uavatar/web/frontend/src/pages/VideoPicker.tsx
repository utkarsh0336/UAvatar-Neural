import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, ApiError } from '../lib/api'
import { ArrowRight, Play, Star, UserRound, Wand2 } from 'lucide-react'
import { ComingSoonBadge } from '../components/ComingSoon'

// UI-02 / UI-11. Reference: docs_web/Page-2(1) (1).png. Only Nancy is live in V1; other slots are Coming Soon.
export default function VideoPicker() {
  const nav = useNavigate()
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  async function start(mode: 'video' | 'voice') {
    setBusy(true); setErr('')
    try {
      const s = await api<{ id: string }>('/sessions', { method: 'POST', body: { mode, avatar_id: 'nancy' } })
      nav(mode === 'video' ? `/video/session/${s.id}` : `/voice/session/${s.id}`)
    } catch (x) {
      if (x instanceof ApiError && (x.problem as { fallback_available?: boolean }).fallback_available && confirm(`${x.message}

Talk to Nancy by voice instead?`)) return start('voice')
      setErr(x instanceof ApiError ? x.message : 'Could not start.')
    } finally { setBusy(false) }
  }
  return (
    <div className="mx-auto flex max-w-5xl flex-col items-center px-6 py-12">
      <span className="rounded-full border border-accent/40 bg-accent-soft/60 px-4 py-1 text-xs font-semibold text-[#b9a8ff]">VIDEO AVATAR</span>
      <h1 className="mt-4 text-3xl font-bold text-white">Choose Your AI Video Avatar</h1>
      <p className="mt-2 text-sm text-muted">Start a live video conversation with Nancy</p>
      <div className="mt-10 flex flex-wrap items-end justify-center gap-6">
        <PlaceholderCard />
        <article className="relative w-72 overflow-hidden rounded-3xl shadow-glow">
          <img src="/nancy-portrait.jpg" alt="Nancy" className="h-[420px] w-full object-cover" />
          <span className="absolute left-1/2 top-3 flex -translate-x-1/2 items-center gap-1 rounded-full bg-accent px-3 py-1 text-[11px] font-semibold text-white"><Star size={12} />FEATURED</span>
          <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/90 via-black/50 to-transparent p-5 text-center">
            <h2 className="text-lg font-semibold text-white">Nancy</h2>
            <p className="text-xs text-slate-300">Health &amp; company assistant</p>
            <button onClick={() => start('video')} disabled={busy}
              className="mt-3 inline-flex w-full items-center justify-center gap-2 rounded-full bg-accent py-2.5 text-sm font-semibold text-white disabled:opacity-60">
              <Play size={14} />{busy ? 'Starting...' : 'Start Chat'}</button>
            {err && <p role="alert" className="mt-2 text-[11px] text-red-300">{err}</p>}
          </div>
        </article>
        <PlaceholderCard />
      </div>
      <div className="my-6 flex w-full max-w-xl items-center gap-4 text-xs text-muted"><span className="h-px flex-1 bg-line" />or<span className="h-px flex-1 bg-line" /></div>
      <Link to="/builder/1" className="card flex w-full max-w-xl items-center gap-4 px-5 py-4 hover:border-accent/60">
        <span className="grid h-11 w-11 place-items-center rounded-xl bg-gradient-to-br from-accent to-accent-blue text-white"><Wand2 size={20} /></span>
        <span className="flex-1"><span className="flex items-center gap-2 font-semibold text-white">Create Your Custom Avatar<ComingSoonBadge /></span>
          <span className="block text-xs text-muted">Choose style, appearance, outfit, name &amp; expertise</span></span>
        <ArrowRight size={18} className="text-accent" />
      </Link>
    </div>
  )
}

function PlaceholderCard() {
  return (
    <div aria-label="More avatars coming soon" className="flex h-[340px] w-56 flex-col items-center justify-center gap-3 rounded-3xl border border-dashed border-line bg-ink-850 text-muted">
      <UserRound size={48} /><span className="text-sm">More avatars</span><ComingSoonBadge />
    </div>
  )
}

import { Link, Navigate, useNavigate, useParams } from 'react-router-dom'
import { ArrowLeft, ArrowRight, Check, Sparkles } from 'lucide-react'
import { ComingSoonBadge } from '../components/ComingSoon'

// UI-08..UI-12 Coming Soon: the six-step flow is navigable, every choice is visibly disabled.
// References: Page-1, room_haze_off_on, image(6), image(7), Screenshot 3.09.52, Screenshot 3.11.00 (docs_web/).
type Step = { title: string; sub: string; kind: 'cards' | 'swatches' | 'list' | 'name' | 'review'; options: string[] }
const STEPS: Step[] = [
  { title: 'Choose Avatar Style', sub: 'How should your AI avatar look?', kind: 'cards', options: ['Realistic', 'Animated', '3D Stylized'] },
  { title: 'Choose Gender', sub: 'Select the gender presentation for your avatar', kind: 'cards', options: ['Female', 'Male', 'Neutral'] },
  { title: 'Customize Appearance', sub: 'Pick skin tone, hair style & color', kind: 'swatches', options: ['Short', 'Medium', 'Long', 'Curly', 'Wavy', 'Bald'] },
  { title: 'Choose Outfit', sub: 'Select the clothing style', kind: 'list', options: ['Business Formal', 'Business Casual', 'Smart Professional', 'Tech & Creative', 'Academic / Educator'] },
  { title: 'Name & Expertise', sub: 'Give your avatar a name and choose what they teach', kind: 'name', options: ['Health & Wellness', 'Company Information', 'Product Training', 'Customer Support'] },
  { title: 'Voice & Final Review', sub: "Choose your avatar's voice tone, then confirm", kind: 'review', options: ['Deep', 'Neutral', 'Warm'] },
]
const SKIN = ['#fde1c4', '#f2c6a0', '#e2a37f', '#c98a50', '#9a5b2e', '#5b3418']
const HAIR = ['#1f1f1f', '#4a2c0f', '#8b4513', '#d4a640', '#efe1c4', '#c0392b', '#7d3c98', '#2e86c1']

export default function Builder() {
  const n = Number(useParams().step)
  const nav = useNavigate()
  if (!(n >= 1 && n <= 6)) return <Navigate to="/builder/1" replace />
  const s = STEPS[n - 1]
  const Option = ({ label, selected }: { label: string; selected?: boolean }) => (
    <button disabled aria-disabled="true" className={`rounded-2xl border px-5 py-4 text-left disabled:cursor-not-allowed ${selected ? 'border-accent bg-accent-soft/50 shadow-glow' : 'border-line bg-ink-850 opacity-60'}`}>
      {s.kind === 'cards' && (selected ? <img src="/nancy-poster.jpg" alt="" className="mb-3 h-28 w-full rounded-xl object-cover object-top" />
        : <span aria-hidden="true" className="mb-3 grid h-28 w-full place-items-center rounded-xl bg-ink-800 text-muted"><Sparkles size={22} /></span>)}
      <span className="flex items-center justify-between gap-3 font-semibold text-white">{label}{selected && <Check size={16} className="text-accent" />}</span>
    </button>)

  return (
    <div className="flex min-h-full flex-col">
      <header className="grid grid-cols-3 items-center border-b border-line px-8 py-5">
        <Link to={n > 1 ? `/builder/${n - 1}` : '/video'} className="flex items-center gap-2 text-muted hover:text-white"><ArrowLeft size={18} />Back</Link>
        <div className="text-center"><div className="flex items-center justify-center gap-2 font-semibold text-white">Avatar Builder<ComingSoonBadge /></div>
          <div className="text-xs text-muted">Step {n} of 6</div></div>
        <div className="flex justify-end gap-2" aria-hidden="true">
          {STEPS.map((_, i) => <span key={i} className={`h-2 rounded-full ${i + 1 === n ? 'w-7 bg-accent' : i + 1 < n ? 'w-2 bg-accent' : 'w-2 bg-ink-600'}`} />)}</div>
      </header>
      <div className="flex flex-1 flex-col lg:flex-row">
        <aside className="border-line p-6 lg:w-80 lg:border-r">
          <div className="eyebrow flex items-center gap-2"><span className="h-1.5 w-1.5 rounded-full bg-accent-green" />Live preview</div>
          <div className="relative mt-4 overflow-hidden rounded-2xl border border-accent/40">
            <img src="/nancy-portrait.jpg" alt="Preview: Nancy" className="h-80 w-full object-cover" />
            <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/80 p-4"><div className="font-semibold text-white">Nancy</div><div className="text-xs text-slate-300">Default avatar</div></div>
          </div>
          <dl className="mt-4 grid grid-cols-2 gap-2 text-[11px]">
            {[['Skin', <span key="s" className="h-3.5 w-3.5 rounded-full bg-[#f2c6a0]" />], ['Hair', <span key="h" className="h-3.5 w-3.5 rounded-full bg-[#1f1f1f]" />],
              ['Style', 'Realistic'], ['Outfit', 'Scrubs'], ['Gender', 'Female'], ['Voice', 'Neutral']].map(([k, v]) => (
              <div key={String(k)} className="flex items-center justify-between rounded-full border border-line bg-ink-850 px-3 py-1.5"><dt className="text-muted">{k}</dt><dd className="font-semibold text-white">{v}</dd></div>))}
          </dl>
        </aside>
        <section className="flex-1 p-8">
          <h1 className="text-2xl font-bold text-white">{s.title}</h1>
          <p className="mt-1 text-muted">{s.sub}</p>
          <p className="mt-3 rounded-lg border border-accent/30 bg-accent-soft/30 px-4 py-2 text-sm text-[#cfc4ff]">Avatar customization is coming soon. Nancy is the avatar available today.</p>
          <div className="mt-6">
            {s.kind === 'swatches' ? (
              <div className="space-y-6">
                <Row label="Skin tone">{SKIN.map((c, i) => <Swatch key={c} c={c} selected={i === 1} />)}</Row>
                <Row label="Hair style"><div className="flex flex-wrap gap-3">{s.options.map((o, i) => <Option key={o} label={o} selected={i === 1} />)}</div></Row>
                <Row label="Hair color">{HAIR.map((c, i) => <Swatch key={c} c={c} selected={i === 0} />)}</Row>
              </div>
            ) : s.kind === 'name' ? (
              <div className="space-y-6">
                <Row label="Avatar name"><input disabled placeholder="e.g. Alex, Jordan…" className="field max-w-md opacity-60" /></Row>
                <Row label="Area of expertise"><div className="flex flex-wrap gap-3">{s.options.map((o, i) => <Option key={o} label={o} selected={i === 0} />)}</div></Row>
              </div>
            ) : (
              <div className={s.kind === 'list' ? 'grid gap-3' : 'grid gap-4 sm:grid-cols-3'}>{s.options.map((o, i) => <Option key={o} label={o} selected={i === (s.kind === 'review' ? 1 : 0)} />)}</div>
            )}
            {s.kind === 'review' && (
              <dl className="card mt-6 grid grid-cols-2 gap-y-3 p-6 text-sm">
                {[['Name', 'Nancy'], ['Style', 'Realistic'], ['Gender', 'Female'], ['Outfit', 'Default'], ['Voice', 'Neutral']].map(([k, v]) => (
                  <div key={k} className="contents"><dt className="text-muted">{k}</dt><dd className="text-right font-semibold text-white">{v}</dd></div>))}
              </dl>)}
          </div>
          <div className="mt-10 flex items-center justify-between border-t border-line pt-6">
            <button onClick={() => nav(n > 1 ? `/builder/${n - 1}` : '/video')} className="btn-ghost"><ArrowLeft size={16} />Back</button>
            {n < 6
              ? <button onClick={() => nav(`/builder/${n + 1}`)} className="btn-cta">Continue<ArrowRight size={16} /></button>
              : <button disabled className="btn-cta" title="Coming soon"><Sparkles size={16} />Create Avatar &amp; Start Session</button>}
          </div>
        </section>
      </div>
    </div>
  )
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return <div><div className="eyebrow mb-3">{label}</div><div className="flex flex-wrap gap-3">{children}</div></div>
}
function Swatch({ c, selected }: { c: string; selected?: boolean }) {
  return <span role="img" aria-label={`colour ${c}${selected ? ' (selected)' : ''}`} className={`h-11 w-11 rounded-full ${selected ? 'ring-2 ring-accent ring-offset-2 ring-offset-ink-900' : 'opacity-60'}`} style={{ background: c }} />
}

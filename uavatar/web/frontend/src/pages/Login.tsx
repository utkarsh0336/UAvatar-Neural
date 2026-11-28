import { useState, type FormEvent } from 'react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { ArrowRight, Eye, EyeOff, Mic, ShieldCheck, Video, Zap } from 'lucide-react'
import { Brand } from '../components/Brand'
import { api, ApiError } from '../lib/api'
import { useAuth } from '../lib/auth'
import { ResendForm } from './AuthPages'

const OIDC_ERRORS: Record<string, string> = {
  google_not_configured: 'Google sign-in is not set up yet. Use email for now.',
  microsoft_not_configured: 'Microsoft sign-in is not set up yet. Use email for now.',
  account_exists: 'An account with this email already exists. Sign in the way you signed up.',
  email_unavailable: 'Your provider did not share a verified email. Use email sign-in instead.',
  sign_in_failed: 'Sign-in did not complete. Please try again.',
}

// UI-01. Reference: docs_web/image(4) (1).png. The form calls the real API (implemented in UAV-004).
export default function Login() {
  const [show, setShow] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [unverified, setUnverified] = useState(false)
  const [q] = useSearchParams()
  const nav = useNavigate()
  const { user, refresh } = useAuth()
  const next = (q.get('next') || '/dashboard').startsWith('/') ? (q.get('next') || '/dashboard') : '/dashboard'
  if (user) return <Navigate to={next} replace />

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    setBusy(true); setError(''); setUnverified(false)
    try {
      await api('/auth/login', { method: 'POST', body: { email: f.get('email'), password: f.get('password'), remember: f.get('remember') === 'on' } })
      await refresh(); nav(next, { replace: true })
    } catch (x) {
      setError(x instanceof ApiError ? x.message : 'Sign-in failed.')
      setUnverified(x instanceof ApiError && x.problem.code === 'ACCOUNT_UNVERIFIED')
    } finally { setBusy(false) }
  }
  const oidcError = OIDC_ERRORS[q.get('error') || '']

  return (
    <div className="grid min-h-full lg:grid-cols-[1.9fr_1fr]">
      <section className="relative hidden flex-col bg-[radial-gradient(ellipse_at_40%_30%,#14245a_0%,#0b1124_55%,#070b18_100%)] px-14 py-14 lg:flex">
        <Brand />
        <div className="mx-auto mt-12 flex max-w-xl flex-1 flex-col items-center text-center">
          <div className="relative w-72 overflow-hidden rounded-3xl border border-line shadow-2xl">
            <img src="/nancy-portrait.jpg" alt="Nancy, the UAvatar AI assistant" className="h-96 w-full object-cover" />
            <span className="absolute left-4 top-4 flex items-center gap-1.5 rounded-full bg-black/50 px-3 py-1 text-[11px] font-semibold text-accent-green">
              <span className="h-1.5 w-1.5 rounded-full bg-accent-green" />LIVE AI</span>
            <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/80 to-transparent p-5 text-left">
              <div className="eyebrow text-slate-300">AI assistant</div>
              <p className="mt-1 text-white">"Hello, I am Nancy. How can I help you today?"</p>
            </div>
          </div>
          <h2 className="mt-10 text-4xl font-bold leading-tight text-white">Talk face to face with<br />
            <span className="bg-cta bg-clip-text text-transparent">your AI avatar</span></h2>
          <p className="mt-4 text-muted">Speak naturally with Nancy by video or voice, with live captions and conversations you choose to save.</p>
        </div>
        <div className="mt-10 grid grid-cols-2 gap-4">
          {[{ i: Video, t: 'Live video avatar', s: 'Real-time Nancy' }, { i: Mic, t: 'Voice conversations', s: 'Talk naturally' }].map(({ i: I, t, s }) => (
            <div key={t} className="card flex items-center gap-4 px-5 py-4">
              <span className="grid h-9 w-9 place-items-center rounded-full bg-ink-700 text-accent-cyan"><I size={16} /></span>
              <div><div className="font-semibold text-white">{t}</div><div className="text-xs text-muted">{s}</div></div>
            </div>))}
        </div>
      </section>

      <section className="flex items-center justify-center bg-[#f7f8fc] px-6 py-12 text-slate-900">
        <div className="w-full max-w-md">
          <div className="lg:hidden"><Brand /></div>
          <span className="mt-6 inline-flex items-center gap-2 rounded-full border border-indigo-200 bg-indigo-50 px-4 py-1.5 text-xs font-semibold tracking-wide text-indigo-600">
            <ShieldCheck size={14} />SECURE SIGN IN</span>
          <h1 className="mt-5 text-4xl font-bold">Welcome back</h1>
          <p className="mt-2 text-slate-500">Sign in to your UAvatar account</p>

          <div className="mt-8 space-y-3">
            <a href="/api/v1/auth/google/start" className="flex w-full items-center justify-center gap-3 rounded-xl border border-slate-200 bg-white py-3.5 font-semibold shadow-sm hover:bg-slate-50">
              <GoogleIcon />Continue with Google</a>
            <a href="/api/v1/auth/microsoft/start" className="flex w-full items-center justify-center gap-3 rounded-xl border border-slate-200 bg-white py-3.5 font-semibold shadow-sm hover:bg-slate-50">
              <MicrosoftIcon />Continue with Microsoft</a>
          </div>
          <div className="my-7 flex items-center gap-4 text-sm text-slate-400"><span className="h-px flex-1 bg-slate-200" />or sign in with email<span className="h-px flex-1 bg-slate-200" /></div>

          <form onSubmit={submit} noValidate className="space-y-5">
            <div>
              <label htmlFor="email" className="mb-2 block font-semibold">Email</label>
              <input id="email" name="email" type="email" autoComplete="email" required
                className="w-full rounded-xl border border-slate-200 bg-slate-50 px-5 py-3.5 focus:border-indigo-400" />
            </div>
            <div>
              <div className="mb-2 flex justify-between"><label htmlFor="password" className="font-semibold">Password</label>
                <Link to="/forgot-password" className="text-sm font-semibold text-indigo-600 hover:underline">Forgot password?</Link></div>
              <div className="relative">
                <input id="password" name="password" type={show ? 'text' : 'password'} autoComplete="current-password" required
                  className="w-full rounded-xl border border-slate-200 bg-slate-50 px-5 py-3.5 pr-12 focus:border-indigo-400" />
                <button type="button" onClick={() => setShow(s => !s)} aria-label={show ? 'Hide password' : 'Show password'}
                  className="absolute right-4 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600">{show ? <EyeOff size={18} /> : <Eye size={18} />}</button>
              </div>
            </div>
            <label className="flex items-center gap-3 font-medium text-slate-600">
              <input type="checkbox" name="remember" defaultChecked className="h-5 w-5 accent-indigo-600" />Keep me signed in for 30 days</label>
            {(error || oidcError) && <p role="alert" className="rounded-lg bg-red-50 px-4 py-2 text-sm text-red-700">{error || oidcError}</p>}
            <button type="submit" disabled={busy}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 py-4 font-semibold text-white shadow-lg hover:brightness-110 disabled:opacity-60">
              <Zap size={18} />{busy ? 'Signing in…' : 'Sign in to UAvatar'}<ArrowRight size={18} /></button>
          </form>
          {unverified && <div className="mt-5"><ResendForm note="Need a new confirmation link?" /></div>}
          <p className="mt-8 text-center text-sm text-slate-500">New here? <Link to="/register" className="font-semibold text-indigo-600 hover:underline">Create an account</Link></p>
        </div>
      </section>
    </div>
  )
}

function GoogleIcon() {
  return (<svg width="20" height="20" viewBox="0 0 48 48" aria-hidden="true"><path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.3 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z" /><path fill="#FF3D00" d="m6.3 14.7 6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" /><path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.3 0-9.7-3.3-11.3-8l-6.5 5C9.5 39.6 16.2 44 24 44z" /><path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z" /></svg>)
}
function MicrosoftIcon() {
  return (<svg width="20" height="20" viewBox="0 0 21 21" aria-hidden="true"><path fill="#f25022" d="M1 1h9v9H1z" /><path fill="#7fba00" d="M11 1h9v9h-9z" /><path fill="#00a4ef" d="M1 11h9v9H1z" /><path fill="#ffb900" d="M11 11h9v9h-9z" /></svg>)
}

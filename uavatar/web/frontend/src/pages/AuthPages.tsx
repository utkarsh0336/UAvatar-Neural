import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ArrowRight, CheckCircle2, Mail } from 'lucide-react'
import { Brand } from '../components/Brand'
import { api, ApiError, fieldError } from '../lib/api'

// Register / verify / forgot / reset. No reference screens exist; they reuse the login card (design-system derived).
function Card({ title, subtitle, children }: { title: string; subtitle?: string; children: ReactNode }) {
  return (
    <div className="flex min-h-full items-center justify-center bg-[#f7f8fc] px-6 py-12 text-slate-900">
      <div className="w-full max-w-md">
        <div className="rounded-full bg-ink-900 p-3 pr-5 inline-flex"><Brand /></div>
        <h1 className="mt-8 text-3xl font-bold">{title}</h1>
        {subtitle && <p className="mt-2 text-slate-500">{subtitle}</p>}
        <div className="mt-8">{children}</div>
      </div>
    </div>
  )
}

const input = 'w-full rounded-xl border border-slate-200 bg-slate-50 px-5 py-3.5 focus:border-indigo-400'
const primary = 'flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 py-4 font-semibold text-white shadow-lg hover:brightness-110 disabled:opacity-60'

function Field({ id, label, type = 'text', auto, err }: { id: string; label: string; type?: string; auto?: string; err?: string }) {
  return (
    <div>
      <label htmlFor={id} className="mb-2 block font-semibold">{label}</label>
      <input id={id} name={id} type={type} autoComplete={auto} required aria-invalid={!!err} aria-describedby={err ? `${id}-err` : undefined} className={input} />
      {err && <p id={`${id}-err`} className="mt-1 text-sm text-red-600">{err}</p>}
    </div>
  )
}

function Done({ icon = <CheckCircle2 className="text-emerald-500" size={40} />, text, link }: { icon?: ReactNode; text: string; link?: ReactNode }) {
  return <div role="status" className="rounded-2xl border border-slate-200 bg-white p-6 text-center">{icon}<p className="mt-3 text-slate-600">{text}</p>{link}</div>
}

export function Register() {
  const [err, setErr] = useState<unknown>(null)
  const [done, setDone] = useState(false)
  const [busy, setBusy] = useState(false)
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); const f = new FormData(e.currentTarget); setBusy(true); setErr(null)
    try {
      await api('/auth/register', { method: 'POST', body: { display_name: f.get('display_name'), email: f.get('email'), password: f.get('password') } })
      setDone(true)
    } catch (x) { setErr(x) } finally { setBusy(false) }
  }
  if (done) return <Card title="Check your email"><Done icon={<Mail className="mx-auto text-indigo-500" size={40} />} text="We sent a confirmation link. Open it to activate your account, then sign in."
    link={<Link to="/login" className="mt-4 inline-block font-semibold text-indigo-600">Back to sign in</Link>} /></Card>
  return (
    <Card title="Create your account" subtitle="Talk to Nancy by live video or voice">
      <form onSubmit={submit} noValidate className="space-y-5">
        <Field id="display_name" label="Your name" auto="name" err={fieldError(err, 'display_name')} />
        <Field id="email" label="Email" type="email" auto="email" err={fieldError(err, 'email')} />
        <Field id="password" label="Password (10+ characters, letters and numbers)" type="password" auto="new-password" err={fieldError(err, 'password')} />
        {err instanceof ApiError && !err.problem.field_errors && <p role="alert" className="rounded-lg bg-red-50 px-4 py-2 text-sm text-red-700">{err.message}</p>}
        <button disabled={busy} className={primary}>{busy ? 'Creating…' : 'Create account'}<ArrowRight size={18} /></button>
      </form>
      <p className="mt-6 text-center text-sm text-slate-500">Already have an account? <Link to="/login" className="font-semibold text-indigo-600">Sign in</Link></p>
    </Card>
  )
}

export function VerifyEmail() {
  const [q] = useSearchParams()
  const [state, setState] = useState<'working' | 'ok' | 'bad'>('working')
  const once = useRef(false)
  useEffect(() => {
    if (once.current) return; once.current = true
    api('/auth/verify-email', { method: 'POST', body: { token: q.get('token') || '' } }).then(() => setState('ok'), () => setState('bad'))
  }, [q])
  return (
    <Card title="Confirm email">
      {state === 'working' && <p role="status" className="text-slate-500">Confirming…</p>}
      {state === 'ok' && <Done text="Your email is confirmed." link={<Link to="/login" className="mt-4 inline-block font-semibold text-indigo-600">Sign in</Link>} />}
      {state === 'bad' && <ResendForm note="This link is invalid or has expired. Enter your email to get a new one." />}
    </Card>
  )
}

export function ResendForm({ note }: { note: string }) {
  const [sent, setSent] = useState(false)
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); const f = new FormData(e.currentTarget)
    await api('/auth/resend-verification', { method: 'POST', body: { email: f.get('email') } }).catch(() => {}); setSent(true)
  }
  if (sent) return <Done text="If that account needs confirming, a new link is on its way." />
  return (
    <form onSubmit={submit} className="space-y-4"><p className="text-slate-600">{note}</p>
      <Field id="email" label="Email" type="email" auto="email" /><button className={primary}>Send new link</button></form>
  )
}

export function ForgotPassword() {
  const [sent, setSent] = useState(false)
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); const f = new FormData(e.currentTarget)
    await api('/auth/forgot-password', { method: 'POST', body: { email: f.get('email') } }).catch(() => {}); setSent(true)
  }
  return (
    <Card title="Forgot password" subtitle="We'll email you a link to set a new password">
      {sent ? <Done icon={<Mail className="mx-auto text-indigo-500" size={40} />} text="If an account exists for that email, a reset link is on its way. It works for 30 minutes."
        link={<Link to="/login" className="mt-4 inline-block font-semibold text-indigo-600">Back to sign in</Link>} />
        : <form onSubmit={submit} noValidate className="space-y-5"><Field id="email" label="Email" type="email" auto="email" /><button className={primary}>Send reset link</button></form>}
    </Card>
  )
}

export function ResetPassword() {
  const [q] = useSearchParams()
  const [err, setErr] = useState<unknown>(null)
  const [done, setDone] = useState(false)
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); const f = new FormData(e.currentTarget); setErr(null)
    try { await api('/auth/reset-password', { method: 'POST', body: { token: q.get('token') || '', new_password: f.get('new_password') } }); setDone(true) }
    catch (x) { setErr(x) }
  }
  return (
    <Card title="Set a new password" subtitle="You will be signed out everywhere else">
      {done ? <Done text="Password changed." link={<Link to="/login" className="mt-4 inline-block font-semibold text-indigo-600">Sign in</Link>} />
        : <form onSubmit={submit} noValidate className="space-y-5">
          <Field id="new_password" label="New password" type="password" auto="new-password" err={fieldError(err, 'new_password')} />
          {err instanceof ApiError && !err.problem.field_errors && <p role="alert" className="rounded-lg bg-red-50 px-4 py-2 text-sm text-red-700">{err.message} <Link to="/forgot-password" className="underline">Request a new link</Link></p>}
          <button className={primary}>Change password</button></form>}
    </Card>
  )
}

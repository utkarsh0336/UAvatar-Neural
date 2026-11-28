import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Award, Bell, BookOpen, Clock3, LogOut, MessageSquare, Pencil, Shield, Sparkles, SlidersHorizontal } from 'lucide-react'
import { ComingSoonBadge } from '../components/ComingSoon'
import { TopBar } from '../components/Chrome'
import { api, ApiError } from '../lib/api'
import { useAuth } from '../lib/auth'

type Prefs = { language: 'en' | 'hi'; captions_enabled: boolean; reduced_motion: boolean }

const profileMetrics = [
  { label: 'Courses Completed', icon: BookOpen, color: 'text-indigo-600' },
  { label: 'Learning Hours', icon: Clock3, color: 'text-emerald-700' },
  { label: 'AI Conversations', icon: MessageSquare, color: 'text-cyan-700' },
  { label: 'Certificates', icon: Award, color: 'text-amber-700' },
]

const notificationPreferences = ['Email notifications', 'Push notifications', 'Training notifications', 'Assessment notifications', 'Knowledge notifications']

// Pill toggle like the reference (LP-img): still a real checkbox with role="switch" (keyboard + screen readers).
function Switch({ label, checked, disabled, onChange }: { label: string; checked: boolean; disabled?: boolean; onChange?: (v: boolean) => void }) {
  return (
    <span className="relative inline-flex h-5 w-9 shrink-0 items-center">
      <input type="checkbox" role="switch" aria-label={label} checked={checked} disabled={disabled}
        onChange={e => onChange?.(e.target.checked)} className="peer absolute inset-0 z-10 m-0 cursor-pointer opacity-0 disabled:cursor-not-allowed" />
      <span aria-hidden="true" className="h-5 w-9 rounded-full bg-slate-200 transition-colors peer-checked:bg-indigo-600 peer-disabled:opacity-60 peer-focus-visible:ring-2 peer-focus-visible:ring-indigo-400" />
      <span aria-hidden="true" className="absolute left-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform peer-checked:translate-x-4" />
    </span>
  )
}

/** Saved conversations of this user (real data for the "AI Conversations" stat); bounded to 10 pages. */
async function countConversations(): Promise<string> {
  let n = 0, cursor: string | null = null
  for (let page = 0; page < 10; page++) {
    const r: { items: unknown[]; next_cursor: string | null } = await api(`/conversations?limit=100${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`)
    n += r.items.length
    if (!r.next_cursor) return n.toLocaleString()
    cursor = r.next_cursor
  }
  return `${n.toLocaleString()}+`
}

export default function Profile() {
  const { user, refresh, logout } = useAuth()
  const nav = useNavigate()
  const [prefs, setPrefs] = useState<Prefs | null>(null)
  const [editing, setEditing] = useState(false)
  const [msg, setMsg] = useState('')
  const [convCount, setConvCount] = useState<string | null>(null)
  useEffect(() => { api<Prefs>('/users/me/preferences').then(setPrefs).catch(() => setMsg('Could not load preferences.')) }, [])
  useEffect(() => { countConversations().then(setConvCount).catch(() => setConvCount(null)) }, [])
  if (!user) return null

  async function saveName(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    try { await api('/users/me', { method: 'PATCH', body: { display_name: new FormData(e.currentTarget).get('display_name') } }); await refresh(); setEditing(false); setMsg('Saved.') }
    catch (x) { setMsg(x instanceof ApiError ? x.message : 'Could not save.') }
  }
  async function setPref(patch: Partial<Prefs>) {
    try { setPrefs(await api<Prefs>('/users/me/preferences', { method: 'PATCH', body: patch })); setMsg('Saved.') }
    catch (x) { setMsg(x instanceof ApiError ? x.message : 'Could not save.') }
  }

  return (
    <div className="min-h-full bg-[#f5f7fa] text-slate-900">
      <TopBar title="Profile" />
      <div className="p-4 sm:p-6">
      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white">
        <div className="h-24 bg-gradient-to-br from-[#253665] via-indigo-600 to-cyan-600 sm:h-28" />
        <div className="flex flex-wrap items-end justify-between gap-4 px-5 pb-5">
          <div className="-mt-10">
            <span aria-hidden="true" className="grid h-16 w-16 place-items-center rounded-2xl border-4 border-white bg-gradient-to-br from-accent-blue to-accent-cyan text-2xl font-bold text-white">{user.display_name[0]?.toUpperCase()}</span>
            <h2 className="mt-3 text-2xl font-bold">{user.display_name}</h2>
            <p className="text-sm text-slate-500">{user.email}</p>
          </div>
          <button onClick={() => setEditing(true)} className="flex items-center gap-2 rounded-full border border-slate-200 px-4 py-2 text-sm hover:bg-slate-50"><Pencil size={14} />Edit Profile</button>
        </div>
        <dl aria-label="Profile activity" className="grid grid-cols-2 gap-3 px-5 pb-5 sm:grid-cols-4">
          {profileMetrics.map(({ label, icon: Icon, color }) => (
            <div key={label} className="flex flex-col items-center rounded-xl border border-slate-200 bg-slate-50 p-3 text-center">
              <Icon size={18} className={color} aria-hidden="true" />
              <dt className="order-last text-xs text-slate-600">{label}</dt>
              {label === 'AI Conversations' && convCount !== null
                ? <dd className="mt-1 text-lg font-bold">{convCount}</dd>
                : <dd className="mt-1 font-semibold" aria-label="Unavailable">—</dd>}
            </div>
          ))}
        </dl>
      </div>
      {msg && <p role="status" className="mt-4 text-sm text-slate-700">{msg}</p>}
      <div className="mt-5 grid gap-5 lg:grid-cols-2">
        <section className="rounded-2xl border border-slate-200 bg-white p-5">
          <h2 className="font-semibold">Personal Information</h2>
          <form onSubmit={saveName} className="mt-4 space-y-4">
            <div><label htmlFor="display_name" className="mb-1 block text-sm text-slate-500">Full Name</label>
              <input id="display_name" name="display_name" defaultValue={user.display_name} readOnly={!editing} maxLength={80}
                className="w-full rounded-full bg-slate-100 px-4 py-2.5 read-only:text-slate-700" /></div>
            <div><span className="mb-1 block text-sm text-slate-500">Email</span><p className="rounded-full bg-slate-100 px-4 py-2.5 text-slate-700">{user.email}</p></div>
            <dl className="space-y-4">{['Department', 'Role / Designation', 'Manager'].map(label => (
              <div key={label}><dt className="mb-1 text-sm text-slate-500">{label}</dt><dd className="rounded-full bg-slate-100 px-4 py-2.5 text-slate-700" aria-label="Unavailable">—</dd></div>
            ))}</dl>
            <div><label htmlFor="language" className="mb-1 block text-sm text-slate-500">Preferred Language</label>
              <select id="language" value={prefs?.language || 'en'} disabled={!prefs} onChange={e => setPref({ language: e.target.value as Prefs['language'] })}
                className="w-full rounded-full bg-slate-100 px-4 py-2.5"><option value="en">English</option><option value="hi">Hindi</option></select></div>
            {editing && <div className="flex gap-3"><button className="rounded-full bg-indigo-600 px-5 py-2 text-sm font-semibold text-white">Save</button>
              <button type="button" onClick={() => setEditing(false)} className="rounded-full border px-5 py-2 text-sm">Cancel</button></div>}
          </form>
        </section>
        <div className="space-y-5">
          <section className="rounded-2xl border border-slate-200 bg-white p-5">
            <h2 className="flex items-center gap-2 font-semibold"><Sparkles size={16} className="text-indigo-500" />Default AI Avatar</h2>
            <div className="mt-3 grid gap-2 text-sm xl:grid-cols-2">
              <span className="rounded-full border border-indigo-300 bg-indigo-50 px-4 py-2 text-indigo-700">Nancy (Health &amp; Company)</span>
              <span className="flex items-center justify-between rounded-full bg-slate-100 px-4 py-2 text-slate-400">More avatars<ComingSoonBadge className="!text-[9px]" /></span>
            </div>
          </section>
          <section className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="flex items-center gap-2 font-semibold"><Bell size={16} className="text-indigo-600" aria-hidden="true" />Notification Preferences</h2>
              <span className="text-xs font-medium text-slate-600">Coming soon</span>
            </div>
            <ul className="mt-3 space-y-2 text-sm text-slate-600">{notificationPreferences.map(label => (
              <li key={label} className="flex items-center justify-between gap-3">{label}<Switch label={label} checked={false} disabled /></li>
            ))}</ul>
          </section>
          <section className="rounded-2xl border border-slate-200 bg-white p-5">
            <h2 className="flex items-center gap-2 font-semibold"><SlidersHorizontal size={16} className="text-indigo-500" />Conversation Preferences</h2>
            {[['captions_enabled', 'Show live captions'], ['reduced_motion', 'Reduce motion']].map(([k, label]) => (
              <div key={k} className="mt-4 flex items-center justify-between text-sm">{label}
                <Switch label={label} disabled={!prefs} checked={!!prefs?.[k as 'captions_enabled' | 'reduced_motion']}
                  onChange={v => setPref({ [k]: v })} /></div>))}
          </section>
          <section className="rounded-2xl border border-slate-200 bg-white p-5">
            <h2 className="flex items-center gap-2 font-semibold"><Shield size={16} className="text-indigo-500" />Security</h2>
            <ul className="mt-4 space-y-2 text-sm font-semibold">
              <li><Link to="/forgot-password" className="block rounded-full border border-slate-200 px-4 py-2 hover:bg-slate-50">Change Password</Link></li>
              <li className="flex items-center justify-between rounded-full border border-slate-200 px-4 py-2">Two-Factor Authentication<ComingSoonBadge /></li>
              <li className="flex items-center justify-between rounded-full border border-slate-200 px-4 py-2">Active Sessions<ComingSoonBadge /></li>
            </ul>
            <button onClick={async () => { await logout(); nav('/login') }} className="mt-4 flex w-full items-center justify-center gap-2 rounded-full border border-red-200 py-2 text-sm text-red-600 hover:bg-red-50"><LogOut size={14} />Sign Out</button>
          </section>
        </div>
      </div>
    </div>
    </div>
  )
}

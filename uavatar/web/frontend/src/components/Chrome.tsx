import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Bell, ChevronDown, Clock, Plus, Search, Sparkles } from 'lucide-react'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'

// Top bar of the light account pages (references image(10), Screenshot 3.10.20, LP-img). Search = saved conversations.
export function TopBar({ title }: { title: string }) {
  const { user } = useAuth()
  const nav = useNavigate()
  return (
    <div className="flex items-center gap-4 border-b border-slate-200 bg-white px-6 py-3 text-slate-900">
      <h1 className="shrink-0 whitespace-nowrap text-lg font-semibold">{title}</h1>
      <form role="search" onSubmit={e => { e.preventDefault(); nav('/conversations') }} className="relative mx-auto min-w-0 flex-1 max-w-md">
        <Search size={15} className="absolute left-4 top-1/2 -translate-y-1/2 text-slate-400" />
        <input aria-label="Search saved conversations" placeholder="Search saved conversations…" className="w-full rounded-full border border-slate-200 bg-slate-50 py-2 pl-10 pr-4 text-sm" />
      </form>
      <Link to="/video" className="flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full bg-gradient-to-r from-accent-blue to-indigo-600 px-4 py-1.5 text-sm font-semibold text-white"><Sparkles size={14} />Ask AI</Link>
      <Link to="/notifications" aria-label="Notifications" className="shrink-0 text-slate-500 hover:text-slate-800"><Bell size={18} /></Link>
      <Link to="/profile" aria-label="Profile" className="flex shrink-0 items-center gap-1 text-slate-400 hover:text-slate-700">
        <span className="grid h-8 w-8 place-items-center rounded-full bg-gradient-to-br from-accent-blue to-accent-cyan text-sm font-semibold text-white">{user?.display_name[0]?.toUpperCase()}</span>
        <ChevronDown size={14} /></Link>
    </div>
  )
}

// Saved-conversation panel beside live sessions (references 9.35.09 AM, image(8)).
export function HistoryPanel({ mode }: { mode: 'video' | 'voice' }) {
  const [items, setItems] = useState<{ id: string; title: string; updated_at: string }[]>([])
  const [q, setQ] = useState('')
  useEffect(() => { api<{ items: typeof items }>('/conversations?limit=20').then(r => setItems(r.items)).catch(() => {}) }, [])
  const shown = items.filter(i => i.title.toLowerCase().includes(q.toLowerCase()))
  return (
    <aside aria-label="Saved conversations" className="hidden w-[270px] shrink-0 flex-col border-r border-line bg-ink-900 xl:flex">
      <div className="p-4"><Link to={`/${mode}`} className="btn-cta w-full py-2.5 text-sm"><Plus size={16} />New {mode === 'video' ? 'Video' : 'Voice'} Chat</Link>
        <label className="relative mt-3 block"><span className="sr-only">Search history</span><Search size={14} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" />
          <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search history…" className="field rounded-full py-2 pl-9 text-sm" /></label></div>
      <div className="eyebrow px-5 pb-2">Recent</div>
      <ul className="flex-1 overflow-y-auto px-3">
        {!shown.length && <li className="px-2 text-xs text-muted">No saved conversations yet.</li>}
        {shown.map(c => <li key={c.id}><Link to={`/conversations/${c.id}`} className="flex gap-2 rounded-lg px-2 py-2 hover:bg-white/5">
          <Clock size={14} className="mt-0.5 shrink-0 text-muted" /><span className="min-w-0"><span className="block truncate text-sm text-white">{c.title}</span>
            <span className="text-[11px] text-muted">Nancy · {new Date(c.updated_at).toLocaleDateString()}</span></span></Link></li>)}
      </ul>
    </aside>
  )
}

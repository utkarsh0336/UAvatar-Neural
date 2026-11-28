import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ArrowLeft, Clock, Pencil, Play, Search, Sparkles, Trash2 } from 'lucide-react'
import { PageHeader } from '../components/ComingSoon'
import { api, ApiError } from '../lib/api'

// UI-06: owner-only list, read, rename, permanent delete, resume (real API).
export type Conv = { id: string; title: string; version: number; updated_at: string }
type Msg = { id: string; role: 'user' | 'assistant'; content: string }

export const when = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })

export function useResume() {
  const nav = useNavigate()
  return async (cid: string, onErr: (m: string) => void) => {
    try {
      const s = await api<{ id: string }>(`/conversations/${cid}/resume`, { method: 'POST', body: { mode: 'voice' } })
      nav(`/voice/session/${s.id}`)
    } catch (x) { onErr(x instanceof ApiError ? x.message : 'Could not resume') }
  }
}

export default function Conversations() {
  const [items, setItems] = useState<Conv[] | null>(null)
  const [next, setNext] = useState<string | null>(null)
  const [q, setQ] = useState('')
  const [msg, setMsg] = useState('')
  const [editing, setEditing] = useState<string | null>(null)
  const resume = useResume()
  const load = async (cursor?: string) => {
    const r = await api<{ items: Conv[]; next_cursor: string | null }>(`/conversations?limit=20${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`)
    setItems(prev => cursor ? [...(prev || []), ...r.items] : r.items); setNext(r.next_cursor)
  }
  useEffect(() => { load().catch(() => setMsg('Could not load conversations.')) }, [])

  async function rename(c: Conv, title: string) {
    try {
      const r = await fetch(`/api/v1/conversations/${c.id}`, { method: 'PATCH', credentials: 'include',
        headers: { 'Content-Type': 'application/json', 'If-Match': String(c.version), 'X-CSRF-Token': decodeURIComponent(document.cookie.match(/uavatar_csrf=([^;]+)/)?.[1] || '') },
        body: JSON.stringify({ title }) })
      const j = await r.json()
      if (!r.ok) throw new Error(j.detail)
      setItems(it => it!.map(x => x.id === c.id ? { ...x, title: j.title, version: j.version } : x)); setEditing(null)
    } catch (x) { setMsg(x instanceof Error ? x.message : 'Could not rename') }
  }
  async function remove(c: Conv) {
    if (!confirm(`Permanently delete "${c.title}"? This cannot be undone.`)) return
    try { await api(`/conversations/${c.id}`, { method: 'DELETE' }); setItems(it => it!.filter(x => x.id !== c.id)) }
    catch (x) { setMsg(x instanceof ApiError ? x.message : 'Could not delete') }
  }
  const shown = (items || []).filter(c => c.title.toLowerCase().includes(q.toLowerCase()))

  return (
    <div>
      <PageHeader title="Saved Conversations" subtitle="Only conversations you choose to save appear here" />
      <div className="p-8">
        <label className="relative block max-w-md"><span className="sr-only">Search saved conversations</span>
          <Search size={16} className="absolute left-4 top-1/2 -translate-y-1/2 text-muted" />
          <input className="field pl-11" placeholder="Search…" value={q} onChange={e => setQ(e.target.value)} /></label>
        {msg && <p role="alert" className="mt-4 text-sm text-red-300">{msg}</p>}
        {items === null ? <p className="mt-6 text-muted">Loading…</p> : shown.length === 0
          ? <p className="card mt-6 p-6 text-sm text-muted">{items.length ? 'No matches.' : 'No saved conversations yet. Press Save during a conversation to keep it.'}</p>
          : <ul className="mt-6 space-y-3">{shown.map(c => (
            <li key={c.id} className="card flex flex-wrap items-center gap-4 px-5 py-4">
              <Clock size={16} className="text-muted" />
              <div className="min-w-0 flex-1">
                {editing === c.id
                  ? <form onSubmit={e => { e.preventDefault(); rename(c, String(new FormData(e.currentTarget).get('t'))) }} className="flex gap-2">
                    <input name="t" defaultValue={c.title} maxLength={120} autoFocus aria-label="New title" className="field py-2" />
                    <button className="btn-ghost py-2">Save</button></form>
                  : <Link to={`/conversations/${c.id}`} className="block truncate font-medium text-white hover:underline">{c.title}</Link>}
                <div className="text-xs text-muted">Nancy · {when(c.updated_at)}</div>
              </div>
              <button onClick={() => resume(c.id, setMsg)} className="btn-ghost py-2"><Play size={14} />Resume</button>
              <button onClick={() => setEditing(c.id)} aria-label={`Rename ${c.title}`} className="rounded-lg p-2 text-muted hover:text-white"><Pencil size={16} /></button>
              <button onClick={() => remove(c)} aria-label={`Delete ${c.title}`} className="rounded-lg p-2 text-muted hover:text-red-400"><Trash2 size={16} /></button>
            </li>))}</ul>}
        {next && <button onClick={() => load(next)} className="btn-ghost mt-4">Load more</button>}
      </div>
    </div>
  )
}

export function ConversationView() {
  const { id = '' } = useParams()
  const [c, setC] = useState<{ title: string; updated_at: string; messages: Msg[] } | null>(null)
  const [msg, setMsg] = useState('')
  const resume = useResume()
  useEffect(() => { api<typeof c>(`/conversations/${id}`).then(setC).catch(() => setMsg('Conversation not found.')) }, [id])
  return (
    <div>
      <PageHeader title={c?.title || 'Conversation'} subtitle={c ? `Saved ${when(c.updated_at)}` : ''}>
        <div className="flex gap-3"><Link to="/conversations" className="btn-ghost"><ArrowLeft size={16} />Back</Link>
          {c && <button onClick={() => resume(id, setMsg)} className="btn-cta"><Play size={16} />Resume with Nancy</button>}</div>
      </PageHeader>
      {msg && <p role="alert" className="p-8 text-red-300">{msg}</p>}
      <div className="mx-auto max-w-3xl space-y-4 p-8">{c?.messages.map(m => m.role === 'user'
        ? <div key={m.id} className="flex justify-end"><p className="max-w-[75%] rounded-2xl bg-ink-800 px-4 py-3 text-sm text-white">{m.content}</p></div>
        : <div key={m.id} className="flex gap-2"><span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-accent-blue text-white"><Sparkles size={13} /></span>
          <p className="max-w-[75%] rounded-2xl border border-line bg-ink-850 px-4 py-3 text-sm text-slate-200">{m.content}</p></div>)}</div>
    </div>
  )
}

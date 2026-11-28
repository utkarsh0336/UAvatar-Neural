import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { api } from '../lib/api'
import { when, type Conv } from './Conversations'
import { Link } from 'react-router-dom'
import { Bell, BookOpen, Check, ChevronDown, ChevronRight, CircleHelp, Headphones, MessageSquare, Mic, Search, Shield, Ticket, UserRound, Video, Zap } from 'lucide-react'
import { PageHeader } from '../components/ComingSoon'
import { TopBar } from '../components/Chrome'

// Screens whose data arrives in later phases. Each shows real empty states, never sample/fake data.

export function Dashboard() {
  return (
    <div>
      <PageHeader title="Dashboard" subtitle="Talk to Nancy by live video or voice" />
      <div className="grid gap-6 p-8 md:grid-cols-2">
        <Link to="/video" className="card flex items-center gap-5 p-6 hover:border-accent/60">
          <span className="grid h-12 w-12 place-items-center rounded-xl bg-accent-soft text-[#b9a8ff]"><Video /></span>
          <span><span className="block text-lg font-semibold text-white">Live video with Nancy</span><span className="text-sm text-muted">Face-to-face conversation</span></span></Link>
        <Link to="/voice" className="card flex items-center gap-5 p-6 hover:border-accent/60">
          <span className="grid h-12 w-12 place-items-center rounded-xl bg-teal-500/15 text-teal-300"><Mic /></span>
          <span><span className="block text-lg font-semibold text-white">Voice conversation</span><span className="text-sm text-muted">Talk and listen</span></span></Link>
      </div>
      <section className="px-8 pb-8"><h2 className="mb-3 font-semibold text-white">Recent saved conversations</h2>
        <Recent /></section>
    </div>
  )
}

const notificationFilters = [
  { label: 'All', empty: 'No notifications yet.' },
  { label: 'Unread', empty: 'You’re all caught up.' },
  { label: 'Training', empty: 'No training notifications yet.' },
  { label: 'Assessments', empty: 'No assessment notifications yet.' },
  { label: 'Knowledge', empty: 'No knowledge notifications yet.' },
  { label: 'System', empty: 'No system notifications yet.' },
]

export function Notifications() {
  const [activeIndex, setActiveIndex] = useState(0)
  const tabButtons = useRef<(HTMLButtonElement | null)[]>([])

  function handleTabKey(event: KeyboardEvent<HTMLDivElement>) {
    const lastIndex = notificationFilters.length - 1
    let nextIndex: number
    switch (event.key) {
      case 'ArrowLeft': nextIndex = activeIndex === 0 ? lastIndex : activeIndex - 1; break
      case 'ArrowRight': nextIndex = activeIndex === lastIndex ? 0 : activeIndex + 1; break
      case 'Home': nextIndex = 0; break
      case 'End': nextIndex = lastIndex; break
      default: return
    }
    event.preventDefault()
    setActiveIndex(nextIndex)
    tabButtons.current[nextIndex]?.focus()
  }

  return (
    <div className="min-h-full bg-[#f5f7fa] text-slate-900">
      <TopBar title="Notifications" />
      <div className="px-4 pb-8 pt-6 sm:px-8 sm:pt-8">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h2 className="text-2xl font-bold text-slate-900">Notifications</h2>
            <p className="mt-1 text-sm text-slate-600">You have <strong className="font-semibold text-indigo-700">0 unread</strong> notifications</p>
          </div>
          <button type="button" disabled className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white px-4 py-2 text-sm text-slate-500 disabled:cursor-not-allowed">
            <Check size={15} aria-hidden="true" />Mark All Read
          </button>
        </div>
        <div className="mt-5 flex gap-2 overflow-x-auto border-b border-slate-200 sm:gap-4" role="tablist" aria-label="Notification filters" onKeyDown={handleTabKey}>
          {notificationFilters.map(({ label }, index) => (
            <button key={label} type="button" role="tab" id={`notification-tab-${index}`} aria-controls="notification-panel"
              aria-selected={index === activeIndex} tabIndex={index === activeIndex ? 0 : -1}
              ref={button => { tabButtons.current[index] = button }} onClick={() => setActiveIndex(index)}
              className={`shrink-0 border-b-2 px-3 py-3 text-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-indigo-600 ${index === activeIndex ? 'border-indigo-600 font-semibold text-indigo-700' : 'border-transparent text-slate-600 hover:text-indigo-700'}`}>
              {label}
            </button>
          ))}
        </div>
        <div id="notification-panel" role="tabpanel" aria-labelledby={`notification-tab-${activeIndex}`} tabIndex={0}
          className="mt-5 flex min-h-40 flex-col items-center justify-center gap-3 rounded-2xl border border-slate-200 bg-white p-6 text-center focus-visible:outline focus-visible:outline-2 focus-visible:outline-indigo-600">
          <span className="grid h-11 w-11 place-items-center rounded-xl bg-indigo-50 text-indigo-600"><Bell size={22} aria-hidden="true" /></span>
          <p className="text-sm font-medium text-slate-700">{notificationFilters[activeIndex].empty}</p>
        </div>
      </div>
    </div>
  )
}

const helpCategories = [
  { label: 'Getting Started', icon: Zap, colors: 'bg-amber-50 text-amber-700' },
  { label: 'Text Chat', icon: MessageSquare, colors: 'bg-indigo-50 text-indigo-700' },
  { label: 'Voice AI', icon: Mic, colors: 'bg-emerald-50 text-emerald-700' },
  { label: 'Video Avatar', icon: Video, colors: 'bg-pink-50 text-pink-700' },
  { label: 'Admin & Settings', icon: Shield, colors: 'bg-violet-50 text-violet-700' },
  { label: 'Account', icon: UserRound, colors: 'bg-cyan-50 text-cyan-700' },
]

const helpArticles = [
  { category: 0, question: 'How do I start talking to Nancy?', answer: 'Open New Chat for live video or Voice AI for a voice conversation, then press Start.' },
  { category: 0, question: 'Can I switch avatars mid-session?', answer: 'Nancy is the available avatar. End the current session before starting a new one.' },
  { category: 0, question: 'Which languages does Nancy speak?', answer: 'Nancy supports English and Hindi. You can choose a language when starting a voice session.' },
  { category: 0, question: 'Are my conversations saved?', answer: 'Only when you press Save. Unsaved conversations are discarded when the session ends. You can rename or permanently delete saved conversations.' },
  { category: 1, question: 'Where can I read my conversation?', answer: 'Use the live transcript during a session or open Saved Conversations to read a conversation you saved.' },
  { category: 2, question: 'How do I start a voice session?', answer: 'Open Voice AI, choose your language, then press Start. Allow microphone access when your browser asks.' },
  { category: 3, question: 'Why do I sometimes get voice only?', answer: 'Live video needs a free graphics slot on the Nancy computer. When it is busy you can still talk to Nancy by voice.' },
  { category: 4, question: 'Where do I change captions or motion settings?', answer: 'Open Profile and use the Conversation Preferences controls.' },
  { category: 5, question: 'How do I change my display name?', answer: 'Open Profile, select Edit Profile, then save your new name.' },
]

const supportChannels = [
  { label: 'Live Chat', icon: Headphones },
  { label: 'Raise a Ticket', icon: Ticket },
  { label: 'Book a Call', icon: Video },
]

export function Help() {
  const [category, setCategory] = useState(0)
  const [query, setQuery] = useState('')
  const [open, setOpen] = useState<string | null>(helpArticles[0].question)
  const articleList = useRef<HTMLElement>(null)
  const searchTerm = query.trim().toLowerCase()
  const articles = helpArticles.filter(article => searchTerm
    ? `${article.question} ${article.answer}`.toLowerCase().includes(searchTerm)
    : category === article.category)

  function showArticle(article: (typeof helpArticles)[number]) {
    setQuery('')
    setCategory(article.category)
    setOpen(article.question)
    articleList.current?.scrollIntoView({ block: 'nearest' })
  }

  return (
    <div className="min-h-full bg-[#f5f7fa] text-slate-900">
      <TopBar title="Help Center" />
      <section className="bg-[linear-gradient(135deg,#121932,#201b4d_55%,#112343)] px-4 py-12 text-center sm:px-8 sm:py-14">
        <span className="inline-flex items-center gap-2 rounded-full bg-indigo-400/15 px-4 py-1.5 text-[11px] font-semibold text-indigo-200"><CircleHelp size={13} aria-hidden="true" />HELP CENTER</span>
        <h2 className="mt-4 text-3xl font-bold text-white sm:text-4xl">How can we help you?</h2>
        <p className="mt-2 text-sm text-slate-300">Search FAQs and guides for UAvatar.</p>
        <label className="mx-auto mt-6 flex max-w-xl items-center gap-3 rounded-xl border border-white/20 bg-white/10 px-4 text-slate-200 focus-within:ring-2 focus-within:ring-indigo-300">
          <Search size={17} aria-hidden="true" />
          <input type="search" aria-label="Search help articles" placeholder="Search for articles, FAQs, guides..." value={query} onChange={event => setQuery(event.target.value)} className="min-w-0 flex-1 bg-transparent py-3 text-sm text-white outline-none placeholder:text-slate-300" />
        </label>
      </section>
      <div className="mx-auto max-w-7xl space-y-8 p-4 sm:p-8">
        <section>
          <h3 className="mb-3 font-bold">Browse by Category</h3>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {helpCategories.map(({ label, icon: Icon, colors }, index) => (
              <button key={label} type="button" aria-pressed={!searchTerm && category === index} onClick={() => { setQuery(''); setCategory(index); setOpen(null) }}
                className={`flex items-center gap-3 rounded-xl border p-3 text-left text-sm font-semibold hover:border-indigo-300 ${!searchTerm && category === index ? 'border-amber-200 bg-amber-50/70' : 'border-slate-200 bg-white'}`}>
                <span className={`grid h-9 w-9 shrink-0 place-items-center rounded-xl ${colors}`}><Icon size={17} aria-hidden="true" /></span>
                <span>{label}</span><ChevronRight size={15} className="ml-auto shrink-0 text-slate-500" aria-hidden="true" />
              </button>
            ))}
          </div>
        </section>
        <div className="grid gap-6 lg:grid-cols-[3fr_2fr]">
          <section ref={articleList}>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-bold">{searchTerm ? 'Search Results' : `${helpCategories[category].label} — FAQs`}</h3>
              <span className="rounded-full border border-slate-200 px-2.5 py-1 text-xs text-slate-600">{articles.length} {articles.length === 1 ? 'question' : 'questions'}</span>
            </div>
            {articles.length === 0 && <p className="rounded-xl border border-slate-200 bg-white p-4 text-sm text-slate-600">No matching articles.</p>}
            <div className="space-y-2">{articles.map(({ question, answer }) => (
              <details key={question} open={open === question} className="rounded-xl border border-slate-200 bg-white open:border-indigo-400">
                <summary onClick={event => { event.preventDefault(); setOpen(open === question ? null : question) }} role="button" aria-expanded={open === question} className="flex cursor-pointer list-none items-center gap-3 p-4 text-sm font-semibold">
                  <CircleHelp size={17} className="shrink-0 text-indigo-600" aria-hidden="true" />{question}<ChevronDown size={15} className="ml-auto shrink-0 text-slate-500" aria-hidden="true" />
                </summary>
                <p className="px-4 pb-4 text-sm leading-relaxed text-slate-600">{answer}</p>
              </details>
            ))}</div>
          </section>
          <aside><h3 className="mb-3 font-bold">Popular Articles</h3>
            <div className="space-y-2">{helpArticles.slice(4).map(article => (
              <button key={article.question} type="button" aria-label={`Open article: ${article.question}`} onClick={() => showArticle(article)} className="flex w-full items-center gap-3 rounded-xl border border-slate-200 bg-white p-3 text-left text-sm font-medium hover:border-indigo-300">
                <BookOpen size={16} className="shrink-0 text-indigo-600" aria-hidden="true" />{article.question}<ChevronRight size={15} className="ml-auto shrink-0 text-slate-500" aria-hidden="true" />
              </button>
            ))}</div>
          </aside>
        </div>
        <section><h3 className="mb-3 font-bold">Still need help?</h3>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {supportChannels.map(({ label, icon: Icon }) => (
              <div key={label} className="rounded-xl border border-slate-200 bg-white p-4"><Icon size={18} className="mb-3 text-indigo-600" aria-hidden="true" /><p className="text-sm font-semibold">{label}</p><p className="mt-1 text-xs text-slate-600">Coming soon</p></div>
            ))}
            <button type="button" onClick={() => showArticle(helpArticles[0])} className="rounded-xl border border-slate-200 bg-white p-4 text-left hover:border-indigo-300"><BookOpen size={18} className="mb-3 text-indigo-600" aria-hidden="true" /><span className="block text-sm font-semibold">Documentation</span><span className="mt-1 block text-xs text-indigo-700">Browse guides</span></button>
          </div>
        </section>
      </div>
    </div>
  )
}

export function NotFound() {
  return <div className="p-16 text-center"><h1 className="text-2xl font-bold text-white">Page not found</h1><Link to="/dashboard" className="btn-ghost mt-6">Go to dashboard</Link></div>
}

function Recent() {
  const [items, setItems] = useState<Conv[] | null>(null)
  useEffect(() => { api<{ items: Conv[] }>('/conversations?limit=5').then(r => setItems(r.items)).catch(() => setItems([])) }, [])
  if (items === null) return <p className="text-sm text-muted">Loading…</p>
  if (!items.length) return <p className="card p-6 text-sm text-muted">No saved conversations yet. Conversations are saved only when you choose Save.</p>
  return <ul className="card divide-y divide-line">{items.map(c => <li key={c.id}><Link to={`/conversations/${c.id}`} className="flex justify-between px-5 py-3 hover:bg-white/5"><span className="truncate text-white">{c.title}</span><span className="text-xs text-muted">{when(c.updated_at)}</span></Link></li>)}</ul>
}

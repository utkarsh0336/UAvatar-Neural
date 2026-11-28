import { Bell, Bookmark, CircleHelp, LayoutGrid, Mic, User, Video, type LucideIcon } from 'lucide-react'

export type NavItem = { to: string; label: string; icon: LucideIcon }
export const NAV: { section: string; items: NavItem[] }[] = [
  { section: 'AI Avatar Hub', items: [
    { to: '/video', label: 'New Chat', icon: Video },
    { to: '/voice', label: 'Voice AI', icon: Mic },
    { to: '/conversations', label: 'Saved Conversations', icon: Bookmark },
  ] },
  { section: 'Main', items: [{ to: '/dashboard', label: 'Dashboard', icon: LayoutGrid }] },
  { section: 'Account', items: [
    { to: '/notifications', label: 'Notifications', icon: Bell },
    { to: '/help', label: 'Help Center', icon: CircleHelp },
    { to: '/profile', label: 'Profile', icon: User },
  ] },
]

import { useState } from 'react'
import { Outlet } from 'react-router-dom'
import { Sidebar } from './Sidebar'
import { useAuth } from '../lib/auth'

const KEY = 'uavatar.navCollapsed'
function readCollapsed() { try { return localStorage.getItem(KEY) === '1' } catch { return false } }

export function AppShell() {
  const [collapsed, setCollapsed] = useState(readCollapsed)
  const toggle = () => setCollapsed(c => { try { localStorage.setItem(KEY, c ? '0' : '1') } catch { /* private mode */ } return !c })
  const { user } = useAuth()
  return (
    <div className="flex h-full bg-ink-900">
      <Sidebar collapsed={collapsed} onToggle={toggle} userName={user?.display_name || ''} userSub={user?.email || ''} />
      <main id="main" className="min-w-0 flex-1 overflow-y-auto"><Outlet /></main>
    </div>
  )
}

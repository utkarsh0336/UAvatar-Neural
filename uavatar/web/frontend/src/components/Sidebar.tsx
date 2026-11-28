import { NavLink } from 'react-router-dom'
import { ChevronRight, PanelLeftOpen, Settings, X } from 'lucide-react'
import { Brand, BrandMark } from './Brand'
import { NAV } from './nav'

type Props = { collapsed: boolean; onToggle: () => void; userName: string; userSub: string }

export function Sidebar({ collapsed, onToggle, userName, userSub }: Props) {
  const initial = (userName.trim()[0] || '?').toUpperCase()
  return (
    <aside aria-label="Main navigation"
      className={`flex h-full shrink-0 flex-col border-r border-line bg-sidebar transition-[width] ${collapsed ? 'w-[64px]' : 'w-[300px]'}`}>
      <div className={`flex items-center border-b border-line py-6 ${collapsed ? 'justify-center px-2' : 'justify-between px-6'}`}>
        {collapsed ? (
          <button onClick={onToggle} aria-label="Expand navigation" className="rounded-full"><BrandMark size={36} /></button>
        ) : (
          <>
            <Brand />
            <button onClick={onToggle} aria-label="Collapse navigation" className="rounded p-1 text-muted hover:text-white"><X size={18} /></button>
          </>
        )}
      </div>
      <nav className="flex-1 overflow-y-auto py-4">
        {NAV.map(group => (
          <div key={group.section} className="mb-2">
            {!collapsed && <div className="eyebrow px-7 pb-2 pt-3">{group.section}</div>}
            <ul className={collapsed ? 'space-y-2 px-2' : 'space-y-1 px-3'}>
              {group.items.map(({ to, label, icon: Icon }) => (
                <li key={to}>
                  <NavLink to={to} aria-label={collapsed ? label : undefined} title={collapsed ? label : undefined}
                    className={({ isActive }) => `group flex items-center rounded-full transition ${collapsed ? 'justify-center p-2.5' : 'gap-3 px-4 py-2.5'} ${isActive
                      ? 'bg-gradient-to-r from-[#1e3a8a]/70 to-[#1e3a8a]/30 text-white ring-1 ring-accent-blue/50'
                      : 'text-slate-300 hover:bg-white/5 hover:text-white'}`}>
                    {({ isActive }) => (<>
                      <Icon size={18} className={isActive ? 'text-accent-cyan' : 'text-muted group-hover:text-slate-200'} />
                      {!collapsed && <span className={`flex-1 text-[15px] ${isActive ? 'font-semibold' : ''}`}>{label}</span>}
                      {!collapsed && isActive && <ChevronRight size={16} className="text-accent-blue" />}
                    </>)}
                  </NavLink>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </nav>
      <div className={`flex items-center border-t border-line py-5 ${collapsed ? 'justify-center' : 'gap-3 px-6'}`}>
        <span aria-hidden="true" className="grid h-10 w-10 place-items-center rounded-full bg-gradient-to-br from-accent-blue to-accent-cyan font-semibold text-white">{initial}</span>
        {!collapsed && (<>
          <div className="min-w-0 flex-1">
            <div className="truncate font-semibold text-white">{userName}</div>
            <div className="truncate text-xs text-muted">{userSub}</div>
          </div>
          <NavLink to="/profile" aria-label="Settings" className="text-muted hover:text-white"><Settings size={16} /></NavLink>
        </>)}
        {collapsed && <span className="sr-only">{userName}</span>}
      </div>
      {collapsed && <button onClick={onToggle} className="sr-only focus:not-sr-only" aria-label="Expand navigation"><PanelLeftOpen /></button>}
    </aside>
  )
}

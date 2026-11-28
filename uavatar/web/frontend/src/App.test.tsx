import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import App from './App'

// Signed-in user for shell tests; the API is mocked (backend auth is tested against PostgreSQL in pytest).
beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url.endsWith('/auth/me')) return new Response(JSON.stringify({ id: '1', email: 'ann@example.com', display_name: 'Ann', email_verified: true }), { status: 200 })
    if (url.endsWith('/preferences')) return new Response(JSON.stringify({ language: 'en', captions_enabled: true, reduced_motion: false }), { status: 200 })
    return new Response('{}', { status: 404 })
  }))
})
afterEach(() => vi.unstubAllGlobals())

const at = (path: string) => render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>)

describe('UAvatar shell', () => {
  it('shows UAvatar branding, the real user and every mapped nav item', async () => {
    at('/dashboard')
    expect(await screen.findByText('ann@example.com')).toBeInTheDocument()
    expect(screen.getByText('UAvatar')).toBeInTheDocument()
    for (const n of ['New Chat', 'Voice AI', 'Saved Conversations', 'Dashboard', 'Notifications', 'Help Center', 'Profile'])
      expect(screen.getByRole('link', { name: new RegExp(n) })).toBeInTheDocument()
  })

  it('collapses navigation to an icon rail with accessible names', async () => {
    at('/dashboard')
    await screen.findByText('ann@example.com')
    fireEvent.click(screen.getByRole('button', { name: 'Collapse navigation' }))
    expect(screen.getByRole('link', { name: 'Voice AI' })).toBeInTheDocument()
    expect(screen.queryByText('AI Avatar Hub')).not.toBeInTheDocument()
  })

  it('login has labelled fields and both identity providers', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 401 })))
    at('/login')
    await screen.findByLabelText('Email')
    expect(screen.getByLabelText('Email')).toHaveAttribute('type', 'email')
    expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'password')
    expect(screen.getByRole('link', { name: /Continue with Google/ })).toHaveAttribute('href', '/api/v1/auth/google/start')
    expect(screen.getByRole('link', { name: /Continue with Microsoft/ })).toHaveAttribute('href', '/api/v1/auth/microsoft/start')
  })

  it('builder walks six steps with choices disabled and final create disabled', async () => {
    at('/builder/1')
    await screen.findByText('Step 1 of 6')
    expect(screen.getByText('Step 1 of 6')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Realistic/ })).toBeDisabled()
    for (let i = 2; i <= 6; i++) { fireEvent.click(screen.getByRole('button', { name: /Continue/ })); expect(screen.getByText(`Step ${i} of 6`)).toBeInTheDocument() }
    expect(screen.getByRole('button', { name: /Create Avatar/ })).toBeDisabled()
  })

  it('out-of-range builder step returns to step 1', async () => {
    at('/builder/9')
    expect(await screen.findByText('Step 1 of 6')).toBeInTheDocument()
  })

  it('shows the Notifications reference filters with an honest empty state', async () => {
    at('/notifications')
    const heading = await screen.findByRole('heading', { name: 'Notifications', level: 2 })
    expect(heading).toHaveClass('text-slate-900')
    expect(screen.getByRole('button', { name: 'Mark All Read' })).toBeDisabled()
    expect(screen.getByText('No notifications yet.')).toBeInTheDocument()
    expect(screen.getAllByRole('tab').map(tab => tab.textContent)).toEqual([
      'All', 'Unread', 'Training', 'Assessments', 'Knowledge', 'System',
    ])
    const unread = screen.getByRole('tab', { name: 'Unread' })
    fireEvent.click(unread)
    expect(unread).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tabpanel', { name: 'Unread' })).toHaveTextContent('You’re all caught up.')
    fireEvent.keyDown(unread, { key: 'ArrowRight' })
    expect(screen.getByRole('tab', { name: 'Training' })).toHaveFocus()
    expect(screen.getByRole('tabpanel', { name: 'Training' })).toHaveTextContent('No training notifications yet.')
  })

  it('never shows reference sample people or stats', async () => {
    for (const p of ['/dashboard', '/video', '/voice', '/help', '/profile']) {
      const { unmount } = at(p)
      await screen.findAllByText('ann@example.com')
      for (const s of ['Rahul Sharma', 'Priya', 'Marcus', '500K+', 'streak']) expect(screen.queryByText(new RegExp(s))).not.toBeInTheDocument()
      unmount()
    }
  })

  it('filters Help Center articles without leaving the page', async () => {
    at('/help')
    const search = await screen.findByRole('searchbox', { name: 'Search help articles' })
    fireEvent.change(search, { target: { value: 'microphone' } })
    expect(screen.getByRole('button', { name: 'How do I start a voice session?' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Are my conversations saved?' })).not.toBeInTheDocument()
    fireEvent.change(search, { target: { value: 'unmatched test phrase' } })
    expect(screen.getByText('No matching articles.')).toBeInTheDocument()
  })

  it('keeps real profile data and does not invent activity figures', async () => {
    at('/profile')
    expect(await screen.findByRole('heading', { name: 'Ann' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Notification Preferences' })).toBeInTheDocument()
    expect(screen.getByText('Learning Hours')).toBeInTheDocument()
    expect(screen.getByRole('switch', { name: 'Show live captions' })).toBeChecked()
    fireEvent.click(screen.getByRole('button', { name: 'Edit Profile' }))
    expect(screen.getByLabelText('Full Name')).not.toHaveAttribute('readonly')
  })

  it('signed-out users are sent to login', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 401 })))
    at('/conversations')
    expect(await screen.findByRole('heading', { name: 'Welcome back' })).toBeInTheDocument()
  })
})

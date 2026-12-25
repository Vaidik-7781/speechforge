import { LogOut, Search } from 'lucide-react'
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { get, post, whenSignedOut } from './api'
import { Failure, Mark, Menu, Spinner, Toasts } from './components/ui'
import { applyTheme } from './lib'
import AuthPage from './pages/AuthPage'
import LibraryPage from './pages/LibraryPage'
import RecordingPage from './pages/RecordingPage'
import SearchPage from './pages/SearchPage'
import SettingsPage from './pages/SettingsPage'
import VoicesPage from './pages/VoicesPage'

const Ctx = createContext(null)
export const useApp = () => useContext(Ctx)

export default function App() {
  const [user, setUser] = useState(undefined)
  const [config, setConfig] = useState(null)
  const [down, setDown] = useState('')

  const load = useCallback(async () => {
    setDown('')
    try {
      setConfig(await get('/config'))
      setUser(await get('/auth/me').catch((e) => { if (e.status === 401) return null; throw e }))
    } catch (e) { setDown(e.message) }
  }, [])
  useEffect(() => { whenSignedOut(() => setUser(null)); load() }, [load])
  useEffect(() => { if (user) applyTheme(user.settings.theme) }, [user])
  useEffect(() => {
    const mq = matchMedia('(prefers-color-scheme: dark)')
    const f = () => { try { applyTheme(localStorage.getItem('theme') || 'system') } catch { applyTheme('system') } }
    mq.addEventListener('change', f)
    return () => mq.removeEventListener('change', f)
  }, [])

  if (down) return <div className="mx-auto max-w-[520px] px-5 pt-32"><Failure onRetry={load}>{down}</Failure></div>
  if (user === undefined || !config) return <div className="grid min-h-dvh place-items-center text-ink-3"><Spinner size={26} /></div>
  return (
    <Toasts>
      <Ctx.Provider value={{ user, setUser, config }}>
        {user ? <Shell /> : <AuthPage />}
      </Ctx.Provider>
    </Toasts>
  )
}

function Shell() {
  const { user, setUser } = useApp()
  const { pathname } = useLocation()
  useEffect(() => { window.scrollTo(0, 0) }, [pathname])
  const nav = ({ isActive }) => `border-b-2 py-[17px] text-[14px] font-[580] ${isActive ? 'border-ink text-ink' : 'border-transparent text-ink-3 hover:text-ink'}`
  return (
    <>
      <a href="#main" className="btn btn-main absolute top-2 left-2 z-50 -translate-y-20 focus:translate-y-0">Skip to content</a>
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex max-w-[1240px] flex-wrap items-center gap-x-6 px-4 sm:px-6">
          <Link to="/" className="flex items-center gap-2.5 text-[17px] font-[720] tracking-[-0.02em]"><Mark size={24} />SpeechForge</Link>
          <nav className="order-3 flex w-full gap-5 sm:order-none sm:ml-4 sm:w-auto" aria-label="Main">
            <NavLink to="/" end className={nav}>Recordings</NavLink>
            <NavLink to="/voices" className={nav}>Voices</NavLink>
            <NavLink to="/settings" className={nav}>Settings</NavLink>
          </nav>
          <div className="ml-auto flex items-center gap-2 py-2">
            <SearchBox />
            <Menu className="btn btn-bare btn-icon !rounded-full !bg-ink !text-on-ink" label="Account" button={<span className="text-[14px] font-[650]">{user.name.trim()[0]?.toUpperCase()}</span>}>
              {() => (
                <>
                  <div className="px-2.5 py-2"><p className="truncate font-[620]">{user.name}</p><p className="hint truncate">{user.email}</p></div>
                  <button type="button" className="menu-item" onClick={async () => { await post('/auth/logout').catch(() => {}); setUser(null) }}><LogOut size={15} />Sign out</button>
                </>
              )}
            </Menu>
          </div>
        </div>
      </header>
      <main id="main" className="mx-auto max-w-[1240px] px-4 pt-7 pb-24 sm:px-6">
        <Routes>
          <Route path="/" element={<LibraryPage />} />
          <Route path="/r/:id" element={<RecordingPage />} />
          <Route path="/voices" element={<VoicesPage />} />
          <Route path="/search" element={<SearchPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </>
  )
}

function SearchBox() {
  const go = useNavigate()
  const { pathname } = useLocation()
  const [params] = useSearchParams()
  const [q, setQ] = useState('')
  const ref = useRef(null)
  useEffect(() => { setQ(pathname === '/search' ? params.get('q') || '' : '') }, [pathname, params])
  useEffect(() => {
    const key = (e) => {
      if (e.key === '/' && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName)) { e.preventDefault(); ref.current.focus() }
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [])
  return (
    <form role="search" className="relative" onSubmit={(e) => { e.preventDefault(); if (q.trim()) go(`/search?q=${encodeURIComponent(q.trim())}`) }}>
      <Search size={15} className="absolute top-1/2 left-3 -translate-y-1/2 text-ink-3" aria-hidden="true" />
      <input ref={ref} className="field w-[150px] !min-h-[34px] !py-1 pl-8 text-[14px] sm:w-[250px]" placeholder="Search everything said" aria-label="Search everything said" value={q} onChange={(e) => setQ(e.target.value)} />
    </form>
  )
}

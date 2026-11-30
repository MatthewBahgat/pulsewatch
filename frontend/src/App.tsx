import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { apiFetch, setAccessToken, startLocalSession } from './api'
import type { AuthenticatedUser } from './api'
import {
  Activity,
  AlertCircle,
  ArrowDownRight,
  ArrowUpRight,
  Bell,
  Check,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  Clock3,
  Command,
  Gauge,
  Globe2,
  LayoutDashboard,
  LifeBuoy,
  LineChart,
  Link2,
  Pause,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  Search,
  Settings2,
  ShieldCheck,
  Sparkles,
  Trash2,
  Zap,
} from 'lucide-react'

type ApiState = 'checking' | 'healthy' | 'unavailable'
type Website = {
  id: string
  name: string
  url: string
  normalized_host: string
  is_active: boolean
  created_at: string
  uptime_enabled: boolean
  uptime_interval_seconds: number
  expected_status_codes: number[]
  expected_content: string | null
  failure_threshold: number
  recovery_threshold: number
  current_status: string
  last_checked_at: string | null
  last_status_code: number | null
  last_response_time_ms: number | null
  consecutive_failures: number
  performance_enabled: boolean
  performance_interval_seconds: number
  mobile_enabled: boolean
  desktop_enabled: boolean
  performance_categories: string[]
}
type DashboardSummary = {
  website_count: number
  open_incident_count: number
  uptime_30d_percentage: number | null
  average_response_time_ms: number | null
  last_updated_at: string | null
}
type UptimeDay = {
  date: string
  check_count: number
  uptime_percentage: number
  average_response_time_ms: number | null
}
type Incident = {
  id: string
  website_id: string
  incident_type: string
  severity: string
  status: 'open' | 'resolved'
  started_at: string
  resolved_at: string | null
  summary: string
  last_error_type: string | null
}
type Alert = {
  id: string
  incident_id: string | null
  channel: string
  payload: { website_name?: string; transition?: string; incident_type?: string } | null
  created_at: string
  read_at: string | null
}
type PerformanceTest = {
  id: string; url: string; device_profile: string; categories: string[]; status: string;
  created_at: string; completed_at: string | null; error_message: string | null;
  metrics: Record<string, number | null> | null
}
type PerformanceHistoryRow = {
  id: string; url: string; device_profile: 'mobile' | 'desktop'; categories: string[];
  status: string; trigger: string; created_at: string; completed_at: string | null;
  performance_score: number | null; fcp_ms: number | null; lcp_ms: number | null;
  cls: number | null; tbt_ms: number | null; speed_index_ms: number | null;
  lighthouse_version: string | null
}
type UptimeCheck = {
  id: number; checked_at: string; is_up: boolean; status_code: number | null;
  response_time_ms: number | null; error_type: string | null
}

function App() {
  const [apiState, setApiState] = useState<ApiState>('checking')
  const [section, setSection] = useState('Overview')
  const [query, setQuery] = useState('')
  const [noticeOpen, setNoticeOpen] = useState(false)
  const [websites, setWebsites] = useState<Website[]>([])
  const [websitesError, setWebsitesError] = useState('')
  const [summary, setSummary] = useState<DashboardSummary | null>(null)
  const [uptimeHistory, setUptimeHistory] = useState<UptimeDay[]>([])
  const [incidents, setIncidents] = useState<Incident[]>([])
  const [alerts, setAlerts] = useState<Alert[]>([])
  const [websiteModalOpen, setWebsiteModalOpen] = useState(false)
  const [editingWebsite, setEditingWebsite] = useState<Website | null>(null)
  const [selectedWebsite, setSelectedWebsite] = useState<Website | null>(null)
  const [successMessage, setSuccessMessage] = useState('')
  const [tests, setTests] = useState<PerformanceTest[]>([])
  const [testsError, setTestsError] = useState('')
  const [defaultInterval, setDefaultInterval] = useState(() => Number(window.localStorage.getItem('pulsewatch.defaultInterval')) || 300)
  const [authReady, setAuthReady] = useState(false)
  const [authUser, setAuthUser] = useState<AuthenticatedUser | null>(null)
  const [authError, setAuthError] = useState('')

  const saveDefaultInterval = (seconds: number) => {
    setDefaultInterval(seconds)
    window.localStorage.setItem('pulsewatch.defaultInterval', String(seconds))
  }

  const loadWebsites = async () => {
    try {
      const response = await apiFetch('/api/v1/websites', { cache: 'no-store' })
      const body = (await response.json()) as Website[] | { detail?: string }
      if (!response.ok) throw new Error('detail' in body ? body.detail : 'Unable to load websites')
      setWebsites(body as Website[])
      setWebsitesError('')
    } catch (error) {
      setWebsitesError(error instanceof Error ? error.message : 'Unable to load websites')
    }
  }

  const loadDashboardData = async () => {
    try {
      const [overviewResponse, historyResponse, incidentsResponse, alertsResponse] = await Promise.all([
        apiFetch('/api/v1/dashboard/overview', { cache: 'no-store' }),
        apiFetch('/api/v1/dashboard/history?days=30', { cache: 'no-store' }),
        apiFetch('/api/v1/incidents?state=all', { cache: 'no-store' }),
        apiFetch('/api/v1/alerts?limit=6', { cache: 'no-store' }),
      ])
      if (overviewResponse.ok) setSummary((await overviewResponse.json()) as DashboardSummary)
      if (historyResponse.ok) setUptimeHistory((await historyResponse.json()) as UptimeDay[])
      if (incidentsResponse.ok) setIncidents((await incidentsResponse.json()) as Incident[])
      if (alertsResponse.ok) setAlerts((await alertsResponse.json()) as Alert[])
    } catch {
      // Keep last successful values; the status panel reports dependency failures.
    }
  }

  const loadTests = async () => {
    try {
      const response = await apiFetch('/api/v1/tests', { cache: 'no-store' })
      const body = (await response.json()) as PerformanceTest[] | { detail?: string }
      if (!response.ok) throw new Error('detail' in body ? body.detail : 'Unable to load tests')
      setTests(body as PerformanceTest[])
      setTestsError('')
    } catch (error) { setTestsError(error instanceof Error ? error.message : 'Unable to load tests') }
  }

  const markAlertRead = async (alert: Alert) => {
    const response = await apiFetch(`/api/v1/alerts/${alert.id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ is_read: true }),
    })
    if (response.ok) setAlerts((current) => current.map((item) => item.id === alert.id ? { ...item, read_at: new Date().toISOString() } : item))
  }

  const updateWebsite = async (site: Website, update: { is_active?: boolean }) => {
    try {
      const response = await apiFetch(`/api/v1/websites/${site.id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(update),
      })
      const body = (await response.json()) as Website | { detail?: string }
      if (!response.ok) throw new Error('detail' in body ? body.detail : 'Could not update this website')
      setWebsites((current) => current.map((item) => item.id === site.id ? body as Website : item))
      void loadDashboardData()
      setSuccessMessage(update.is_active === false ? `${site.name} monitoring paused.` : `${site.name} monitoring resumed.`)
    } catch (error) {
      setSuccessMessage(error instanceof Error ? error.message : 'Could not update this website')
    }
  }

  const checkWebsiteNow = async (site: Website) => {
    try {
      const response = await apiFetch(`/api/v1/websites/${site.id}/check`, { method: 'POST' })
      const body = (await response.json()) as { task_id?: string; detail?: string }
      if (!response.ok) throw new Error(body.detail ?? 'Could not queue a check')
      setSuccessMessage(`A check for ${site.name} was queued.`)
      window.setTimeout(() => {
        void loadWebsites()
        void loadDashboardData()
      }, 1500)
    } catch (error) {
      setSuccessMessage(error instanceof Error ? error.message : 'Could not queue a check')
    }
  }

  const deleteWebsite = async (site: Website) => {
    if (!window.confirm(`Remove ${site.name} from monitoring? Its check history will be retained.`)) return
    try {
      const response = await apiFetch(`/api/v1/websites/${site.id}`, { method: 'DELETE' })
      if (!response.ok) {
        const body = (await response.json()) as { detail?: string }
        throw new Error(body.detail ?? 'Could not remove this website')
      }
      setWebsites((current) => current.filter((item) => item.id !== site.id))
      void loadDashboardData()
      setSuccessMessage(`${site.name} was removed from monitoring.`)
    } catch (error) {
      setSuccessMessage(error instanceof Error ? error.message : 'Could not remove this website')
    }
  }

  useEffect(() => {
    let cancelled = false
    const checkHealth = async () => {
      try {
        const response = await fetch('/health/ready', { cache: 'no-store' })
        if (!response.ok) throw new Error('API is not ready')
        const health = (await response.json()) as { checks?: Record<string, string> }
        if (!cancelled) {
          setApiState(
            health.checks?.database === 'ok' && health.checks?.redis === 'ok' && health.checks?.uptime_worker === 'ok' && health.checks?.performance_worker === 'ok' && health.checks?.notification_worker === 'ok'
              ? 'healthy'
              : 'unavailable',
          )
        }
      } catch {
        if (!cancelled) setApiState('unavailable')
      }
    }
    void checkHealth()
    const timer = window.setInterval(checkHealth, 30_000)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [])

  useEffect(() => {
    let active = true
    const restore = async () => {
      try {
        const session = await startLocalSession()
        if (!active) return
        setAuthUser(session.user)
        setAuthError('')
      } catch (error) {
        if (!active) return
        setAuthError(error instanceof Error ? error.message : 'Could not open the local workspace')
      } finally {
        if (active) setAuthReady(true)
      }
    }
    const expired = () => {
      setAccessToken(null)
      setWebsites([])
      setTests([])
      setIncidents([])
      setAlerts([])
      setSummary(null)
      void startLocalSession().then((session) => {
        setAuthUser(session.user)
        setAuthError('')
      }).catch((error: unknown) => {
        setAuthError(error instanceof Error ? error.message : 'Could not restore the local workspace')
      })
    }
    window.addEventListener('pulsewatch-auth-expired', expired)
    void restore()
    return () => {
      active = false
      window.removeEventListener('pulsewatch-auth-expired', expired)
    }
  }, [])

  useEffect(() => {
    if (!authUser || section !== 'Quick tests') return
    void loadTests()
    const timer = window.setInterval(() => void loadTests(), 5000)
    return () => window.clearInterval(timer)
  }, [section, authUser])

  useEffect(() => {
    if (!authUser) return
    void loadWebsites()
    void loadDashboardData()
    void loadTests()
    const timer = window.setInterval(() => {
      void loadWebsites()
      void loadDashboardData()
      void loadTests()
    }, 30_000)
    return () => window.clearInterval(timer)
  }, [authUser])

  const navItems = [
    { label: 'Overview', icon: LayoutDashboard },
    { label: 'Websites', icon: Globe2, badge: String(websites.length) },
    { label: 'Quick tests', icon: Zap },
    { label: 'Incidents', icon: AlertCircle },
  ]
  const matchingWebsites = websites.filter((site) => `${site.name} ${site.url}`.toLowerCase().includes(query.toLowerCase()))
  const latestPerformance = tests.find((test) => test.status === 'completed' && typeof test.metrics?.performance_score === 'number')

  if (!authReady) return <div className="auth-loading"><span className="brand-mark"><Activity size={19} /></span><strong>Connecting to PulseWatch…</strong></div>
  if (!authUser) return <main className="auth-loading"><span className="brand-mark"><Activity size={19} /></span><div><strong>Local workspace unavailable</strong><p>{authError}</p><button className="button button-secondary" onClick={() => window.location.reload()}>Retry connection</button></div></main>

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="#overview" aria-label="PulseWatch home">
          <span className="brand-mark"><Activity size={19} strokeWidth={2.7} /></span>
          <span className="brand-name">pulse<span>watch</span></span>
        </a>

          <div className="workspace-switcher">
          <span className="workspace-avatar">P</span>
          <span className="workspace-copy"><strong>Personal workspace</strong><small>Free plan</small></span>
          <ChevronDown size={15} className="muted-icon" />
          </div>

        <div className="nav-group">
          <p className="nav-caption">WORKSPACE</p>
          <nav aria-label="Main navigation">
            {navItems.map(({ label, icon: Icon, badge }) => (
              <button
                key={label}
                className={`nav-item ${section === label ? 'active' : ''}`}
                onClick={() => setSection(label)}
              >
                <Icon size={17} strokeWidth={1.9} />
                <span>{label}</span>
                {badge && <span className="nav-count">{badge}</span>}
              </button>
            ))}
          </nav>
        </div>

        <div className="sidebar-spacer" />
        <div className="sidebar-bottom">
          <div className="plan-card">
            <div className="plan-icon"><Sparkles size={15} /></div>
            <strong>Get the full picture</strong>
            <p>Set up your first monitor to start tracking website health.</p>
          <button className="plan-link" onClick={() => setSection('Websites')}>Explore monitors <ChevronRight size={14} /></button>
          </div>
          <button className="nav-item secondary-nav" onClick={() => setSection('Settings')}><Settings2 size={17} /> <span>Settings</span></button>
          <button className="nav-item secondary-nav" onClick={() => setSection('Help')}><LifeBuoy size={17} /> <span>Help & support</span></button>
          <div className="user-profile">
            <div className="user-avatar">PW</div>
            <div className="user-copy"><strong>Local workspace</strong><small>No sign-in required</small></div>
            <button className="icon-button user-menu" aria-label="Account settings" onClick={() => setSection('Settings')}><ChevronDown size={16} /></button>
          </div>
        </div>
      </aside>

      <main className="main-content" id="overview">
        <header className="topbar">
          <div className="breadcrumbs"><span>Workspace</span><ChevronRight size={14} /><strong>{section}</strong></div>
          <div className="topbar-actions">
            <label className="search-box">
              <Search size={16} />
              <input aria-label="Search websites" placeholder="Search anything..." value={query} onChange={(event) => setQuery(event.target.value)} />
              <kbd><Command size={11} /> K</kbd>
            </label>
            <div className="notification-wrap">
              <button className="icon-button notification-button" aria-label="Notifications" onClick={() => setNoticeOpen(!noticeOpen)}><Bell size={18} />{alerts.some((alert) => !alert.read_at) && <i />}</button>
              {noticeOpen && <div className="notification-popover"><div className="popover-heading"><strong>Notifications</strong><span className="new-pill">{alerts.filter((alert) => !alert.read_at).length} new</span></div>{alerts.length ? <div className="alert-list">{alerts.map((alert) => { const regression = alert.payload?.incident_type === 'performance_regression'; const transitionText = alert.payload?.transition === 'resolved' ? (regression ? 'performance recovered' : 'recovered') : (regression ? 'performance regressed' : 'is down'); return <button className={`alert-item ${alert.read_at ? 'read' : ''}`} key={alert.id} onClick={() => void markAlertRead(alert)}><span className={`alert-indicator ${alert.payload?.transition === 'resolved' ? 'resolved' : ''}`}><AlertCircle size={14} /></span><span><strong>{alert.payload?.website_name ?? 'Website incident'} {transitionText}</strong><small>{new Date(alert.created_at).toLocaleString()}</small></span></button>})}</div> : <div className="popover-empty"><Bell size={19} /><strong>All caught up</strong><span>Alerts will show here when an incident is opened or resolved.</span></div>}</div>}
            </div>
            <button className="help-button" aria-label="Help" onClick={() => setSection('Help')}><CircleHelp size={18} /></button>
          </div>
        </header>

        <div className="page-wrap">
          <div className="welcome-row">
            <div>
              <div className="eyebrow"><span className="eyebrow-dot" /> YOUR MONITORING OVERVIEW</div>
              <h1>{section === 'Overview' ? 'Good morning' : section === 'Websites' ? 'Website monitoring' : section}</h1>
              <p className="welcome-subtitle">Here’s what’s happening with your websites today.</p>
            </div>
            <div className="welcome-actions">
              <button className="button button-secondary" onClick={() => setSection('Quick tests')}><Zap size={16} /> Quick test</button>
              <button className="button button-primary" onClick={() => setWebsiteModalOpen(true)}><Plus size={17} /> Add website</button>
            </div>
          </div>
          {successMessage && <div className="success-banner"><Check size={15} /><span>{successMessage}</span><button aria-label="Dismiss message" onClick={() => setSuccessMessage('')}>×</button></div>}

          {section === 'Overview' ? <>
          <section className="metrics-grid" aria-label="Monitoring summary">
            <MetricCard icon={<Globe2 size={17} />} iconClass="icon-blue" label="Monitored websites" value={String(summary?.website_count ?? 0)} detail={(summary?.website_count ?? 0) ? 'In your workspace' : 'Add your first website'} detailIcon={<ArrowUpRight size={13} />} />
            <MetricCard icon={<ShieldCheck size={17} />} iconClass="icon-green" label="Uptime · last 30 days" value={summary?.uptime_30d_percentage == null ? '—' : `${summary.uptime_30d_percentage.toFixed(2)}%`} detail={summary?.average_response_time_ms ? `${summary.average_response_time_ms} ms avg. response` : 'No checks recorded yet'} />
            <MetricCard icon={<Gauge size={17} />} iconClass="icon-purple" label="Latest performance score" value={latestPerformance ? String(latestPerformance.metrics?.performance_score) : '—'} detail={latestPerformance ? `${latestPerformance.device_profile} · Lighthouse lab data` : 'Run a Lighthouse test'} />
            <MetricCard icon={<AlertCircle size={17} />} iconClass="icon-amber" label="Active incidents" value={String(summary?.open_incident_count ?? 0)} detail={(summary?.open_incident_count ?? 0) ? 'Needs attention' : 'You’re all clear'} detailIcon={<Check size={13} />} />
          </section>

          <section className="content-grid">
            <div className="panel health-panel">
              <div className="panel-heading">
                <div><h2>Website health</h2><p>Uptime across all monitored websites</p></div>
                <button className="select-button">Last 30 days <ChevronDown size={14} /></button>
              </div>
              {uptimeHistory.length ? <UptimeChart points={uptimeHistory} /> : <div className="chart-empty">
                <div className="chart-gridlines"><span /><span /><span /><span /></div>
                <div className="chart-illustration">
                  <div className="chart-icon-orbit orbit-one" /><div className="chart-icon-orbit orbit-two" />
                  <div className="chart-center-icon"><Activity size={24} /></div>
                  <div className="chart-spark spark-a"><ArrowUpRight size={14} /></div>
                  <div className="chart-spark spark-b"><Clock3 size={14} /></div>
                </div>
                <strong>Your uptime story starts here</strong>
                <p>Add a website to see response times and uptime trends.</p>
                <button className="text-button" onClick={() => setWebsiteModalOpen(true)}>Set up your first monitor <ArrowUpRight size={14} /></button>
              </div>}
              {!uptimeHistory.length && <div className="chart-axis"><span>30 days ago</span><span>Today</span></div>}
            </div>

            <div className="panel status-panel">
              <div className="panel-heading compact-heading"><div><h2>System status</h2><p>PulseWatch services</p></div><span className={`status-pulse ${apiState}`} /></div>
              <div className="system-status-banner">
                <span className={`status-check ${apiState}`}>{apiState === 'healthy' ? <Check size={16} /> : <Activity size={16} />}</span>
                <div><strong>{apiState === 'healthy' ? 'All systems operational' : apiState === 'checking' ? 'Checking services…' : 'Some services unavailable'}</strong><small>{apiState === 'healthy' ? 'API, database, Redis and workers are connected' : apiState === 'checking' ? 'Connecting to the PulseWatch API' : 'Check that the API and its dependencies are running'}</small></div>
              </div>
              <div className="service-list">
                <ServiceRow name="API service" state={apiState} />
                <ServiceRow name="Database" state={apiState} />
                <ServiceRow name="Redis service" state={apiState} />
                <ServiceRow name="Uptime worker" state={apiState} />
                <ServiceRow name="Performance worker" state={apiState} />
                <ServiceRow name="Notification worker" state={apiState} />
              </div>
              <div className="status-footer"><span><span className="tiny-dot" /> Auto-refreshes every 30 sec</span><a href="http://localhost:8000/health/ready" target="_blank" rel="noreferrer">Details <ArrowUpRight size={12} /></a></div>
            </div>
          </section>

          <section className="content-grid lower-grid">
            <div className="panel websites-panel">
              <div className="panel-heading">
                <div><h2>Your websites <span className="count-badge">{websites.length}</span></h2><p>Keep an eye on your most important sites</p></div>
                <button className="link-button" onClick={() => setSection('Websites')}>View all <ArrowUpRight size={14} /></button>
              </div>
              <div className="table-head"><span>WEBSITE</span><span>STATUS</span><span>RESPONSE</span><span>LAST CHECK</span><span>INTERVAL</span></div>
              {websitesError ? <div className="table-empty error-text">{websitesError}</div> : matchingWebsites.length ? matchingWebsites.slice(0, 3).map((site) => <WebsiteRow key={site.id} site={site} compact />) : websites.length ? <div className="table-empty">No websites match “{query}”</div> : <div className="website-empty-row">
                <div className="empty-site-icon"><Link2 size={19} /></div>
                <div className="empty-site-copy"><strong>{query ? `No websites match “${query}”` : 'No websites monitored yet'}</strong><span>Uptime and performance details will appear here.</span></div>
                <button className="button button-small" onClick={() => setWebsiteModalOpen(true)}><Plus size={15} /> Add website</button>
              </div>}
            </div>

            <div className="panel tests-panel">
              <div className="panel-heading"><div><h2>Recent tests</h2><p>Your latest Lighthouse reports</p></div><button className="icon-button subtle" aria-label="Recent test options"><ArrowDownRight size={16} /></button></div>
              {tests.length ? <div className="performance-test-list compact-test-list">{tests.slice(0, 2).map((test) => <article className="performance-test-item" key={test.id}><div className="performance-test-title"><strong>{test.url}</strong><span className={`test-status ${test.status}`}>{test.status}</span></div><p>{test.status === 'completed' && test.metrics?.performance_score != null ? `Performance score ${test.metrics.performance_score}/100 · ` : ''}{new Date(test.created_at).toLocaleString()}</p></article>)}<button className="link-button" onClick={() => setSection('Quick tests')}>View all tests <ArrowUpRight size={13} /></button></div> : <div className="tests-empty">
                <div className="tests-empty-icon"><Gauge size={21} /></div>
                <strong>No tests run yet</strong>
                <span>Get a performance snapshot of any public website.</span>
                <button className="button button-secondary button-small" onClick={() => setSection('Quick tests')}><Zap size={14} /> Run a quick test</button>
              </div>}
            </div>
          </section>

          <footer className="page-footer"><span>© 2026 PulseWatch</span><span className="footer-links"><a href="#docs">Documentation</a><a href="#status">Status</a><span className="footer-online"><span /> {apiState === 'healthy' ? 'Operational' : 'Connecting'}</span></span></footer>
          </> : section === 'Websites' ? <WebsitesPage websites={matchingWebsites} total={websites.length} error={websitesError} query={query} onAdd={() => { setEditingWebsite(null); setWebsiteModalOpen(true) }} onEdit={(site) => { setEditingWebsite(site); setWebsiteModalOpen(true) }} onDetails={setSelectedWebsite} onToggle={(site) => void updateWebsite(site, { is_active: !site.is_active })} onCheck={(site) => void checkWebsiteNow(site)} onDelete={(site) => void deleteWebsite(site)} /> : section === 'Incidents' ? <IncidentsPage incidents={incidents} /> : section === 'Quick tests' ? <QuickTestsPage tests={tests} error={testsError} onCreated={(test) => setTests((current) => [test, ...current.filter((item) => item.id !== test.id)])} /> : section === 'Settings' ? <SettingsPage defaultInterval={defaultInterval} onIntervalChange={saveDefaultInterval} websiteCount={websites.length} apiState={apiState} /> : section === 'Help' ? <HelpPage onNavigate={setSection} /> : <section className="section-placeholder"><div className="placeholder-mark"><Activity size={23} /></div><p className="eyebrow">PULSEWATCH WORKSPACE</p><h2>{section} is coming next</h2><p className="placeholder-copy">This dashboard area is ready for the monitoring workflow. Its API and saved data are still being built, so nothing here is simulated.</p><button className="button button-secondary" onClick={() => setSection('Overview')}><LayoutDashboard size={15} /> Back to overview</button></section>}
        </div>
      </main>
      {websiteModalOpen && <WebsiteModal initialSite={editingWebsite ?? undefined} defaultIntervalSeconds={defaultInterval} onClose={() => { setWebsiteModalOpen(false); setEditingWebsite(null) }} onSaved={(site) => {
        const editing = Boolean(editingWebsite)
        setWebsites((current) => editing ? current.map((item) => item.id === site.id ? site : item) : [site, ...current.filter((item) => item.id !== site.id)])
        void loadDashboardData()
        setWebsiteModalOpen(false)
        setEditingWebsite(null)
        setSection('Websites')
        setSuccessMessage(editing ? 'Website settings updated.' : 'Website saved. Checks are scheduled at your chosen interval.')
      }} />}
      {selectedWebsite && <WebsiteDetailModal website={selectedWebsite} onClose={() => setSelectedWebsite(null)} />}
    </div>
  )
}

function SettingsPage({ defaultInterval, onIntervalChange, websiteCount, apiState }: { defaultInterval: number; onIntervalChange: (seconds: number) => void; websiteCount: number; apiState: ApiState }) {
  const options = [[60, 'Every minute'], [300, 'Every 5 minutes'], [600, 'Every 10 minutes'], [900, 'Every 15 minutes'], [3600, 'Every hour']]
  return <section className="panel settings-page">
    <div className="panel-heading"><div><h2>Workspace settings</h2><p>Set defaults for new monitors and review this local workspace.</p></div><Settings2 size={18} /></div>
    <div className="settings-row"><div><strong>Default check interval</strong><span>Applied when you add a website. Existing monitors keep their own interval.</span></div><select className="form-input settings-select" aria-label="Default check interval" value={defaultInterval} onChange={(event) => onIntervalChange(Number(event.target.value))}>{options.map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></div>
    <div className="settings-row"><div><strong>Local workspace</strong><span>This dashboard opens directly without an account or sign-in.</span></div><span className="settings-value">Local</span></div>
    <NotificationPreferencesSettings />
    <div className="settings-row"><div><strong>Monitored websites</strong><span>Saved website monitors in this workspace.</span></div><span className="settings-value">{websiteCount}</span></div>
    <div className="settings-row"><div><strong>API status</strong><span>Database, Redis, uptime, performance and notification workers.</span></div><span className={`test-status ${apiState === 'healthy' ? 'completed' : apiState === 'checking' ? 'pending' : 'failed'}`}>{apiState}</span></div>
    <p className="form-note"><ShieldCheck size={15} /> The default interval is saved in this browser. Website settings and monitoring history are stored by the API.</p>
  </section>
}

function NotificationPreferencesSettings() {
  const [preferences, setPreferences] = useState<{ in_app_enabled: boolean; email_enabled: boolean } | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)

  useEffect(() => {
    let active = true
    void apiFetch('/api/v1/me/notification-preferences', { cache: 'no-store' }).then(async (response) => {
      const body = await response.json() as { in_app_enabled: boolean; email_enabled: boolean; detail?: string }
      if (!response.ok) throw new Error(body.detail ?? 'Could not load notification preferences')
      if (active) setPreferences(body)
    }).catch((issue: unknown) => {
      if (active) setError(issue instanceof Error ? issue.message : 'Could not load notification preferences')
    }).finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [])

  const save = async (key: 'in_app_enabled' | 'email_enabled', value: boolean) => {
    if (!preferences) return
    const next = { ...preferences, [key]: value }
    setSaving(true); setError(''); setSaved(false)
    try {
      const response = await apiFetch('/api/v1/me/notification-preferences', {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(next),
      })
      const body = await response.json() as typeof next & { detail?: string }
      if (!response.ok) throw new Error(body.detail ?? 'Could not save notification preferences')
      setPreferences(body); setSaved(true)
    } catch (issue) {
      setError(issue instanceof Error ? issue.message : 'Could not save notification preferences')
    } finally { setSaving(false) }
  }

  return <div className="notification-settings">
    <div className="settings-row notification-settings-heading"><div><strong>Incident notifications</strong><span>Choose which channels receive outage and performance regression updates.</span></div>{saved && <span className="settings-saved" role="status">Saved</span>}</div>
    {loading ? <p className="settings-inline-state" role="status">Loading notification preferences…</p> : preferences && <>
      <label className="preference-row"><span><strong>In-app alerts</strong><small>Show transitions in the dashboard notification list.</small></span><input type="checkbox" checked={preferences.in_app_enabled} disabled={saving} onChange={(event) => void save('in_app_enabled', event.target.checked)} /></label>
      <label className="preference-row"><span><strong>Email alerts</strong><small>Deliver incident transitions to the email on your account.</small></span><input type="checkbox" checked={preferences.email_enabled} disabled={saving} onChange={(event) => void save('email_enabled', event.target.checked)} /></label>
      <p className="settings-inline-state">Development email is captured in Mailpit at <a href="http://localhost:8025" target="_blank" rel="noreferrer">localhost:8025</a>.</p>
    </>}
    {error && <div className="inline-error" role="alert">{error}</div>}
  </div>
}

function HelpPage({ onNavigate }: { onNavigate: (section: string) => void }) {
  return <section className="help-page">
    <div className="panel help-hero"><div className="placeholder-mark"><LifeBuoy size={22} /></div><p className="eyebrow">PULSEWATCH HELP</p><h2>Get your monitoring started</h2><p className="placeholder-copy">PulseWatch checks public websites on a schedule and runs on-demand Lighthouse audits for lab performance data.</p></div>
    <div className="content-grid help-cards">
      <article className="panel help-card"><span className="empty-site-icon"><Globe2 size={19} /></span><h3>Add a website</h3><p>Save a public URL, choose its check interval, and optionally set expected status codes or page text.</p><button className="link-button" onClick={() => onNavigate('Websites')}>Manage websites <ArrowUpRight size={13} /></button></article>
      <article className="panel help-card"><span className="tests-empty-icon"><Zap size={18} /></span><h3>Run a Lighthouse test</h3><p>Choose a public page, device profile, and audit categories. Results include scores, lab metrics, and a full report.</p><button className="link-button" onClick={() => onNavigate('Quick tests')}>Open Quick Tests <ArrowUpRight size={13} /></button></article>
      <article className="panel help-card"><span className="incident-mark resolved"><Bell size={17} /></span><h3>Review incidents and alerts</h3><p>Repeated uptime failures open an incident. Recovery checks resolve it and add an in-app alert.</p><button className="link-button" onClick={() => onNavigate('Incidents')}>View incidents <ArrowUpRight size={13} /></button></article>
    </div>
  </section>
}

function QuickTestsPage({ tests, error, onCreated }: { tests: PerformanceTest[]; error: string; onCreated: (test: PerformanceTest) => void }) {
  const [url, setUrl] = useState('')
  const [profile, setProfile] = useState('mobile')
  const [categories, setCategories] = useState<string[]>(['performance', 'accessibility', 'best-practices', 'seo'])
  const [busy, setBusy] = useState(false)
  const [formError, setFormError] = useState('')
  const [report, setReport] = useState<{ id: string; data: unknown } | null>(null)
  const toggle = (category: string) => setCategories((values) => values.includes(category) ? values.filter((value) => value !== category) : [...values, category])
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setBusy(true); setFormError('')
    try {
      const response = await apiFetch('/api/v1/tests', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url, device_profile: profile, categories }) })
      const body = await response.json() as { id?: string; detail?: string }
      if (!response.ok) throw new Error(body.detail ?? 'Could not start Lighthouse test')
      const created: PerformanceTest = { id: body.id!, url, device_profile: profile, categories, status: 'pending', created_at: new Date().toISOString(), completed_at: null, error_message: null, metrics: null }
      onCreated(created); setUrl('')
    } catch (error) { setFormError(error instanceof Error ? error.message : 'Could not start Lighthouse test') }
    finally { setBusy(false) }
  }
  const showReport = async (test: PerformanceTest) => {
    if (test.status !== 'completed') return
    const response = await apiFetch(`/api/v1/tests/${test.id}/report`)
    if (response.ok) setReport({ id: test.id, data: await response.json() })
    else setFormError('The full Lighthouse report is unavailable.')
  }
  return <div className="quick-tests-layout">
    <section className="panel quick-test-form-panel"><div className="panel-heading"><div><h2>Run a Lighthouse test</h2><p>Measure the lab performance of a publicly reachable page.</p></div><span className="tests-empty-icon"><Zap size={18} /></span></div>
      <form className="quick-test-form" onSubmit={(event) => void submit(event)}>
        <label className="form-label" htmlFor="test-url">Page URL</label><input id="test-url" className="form-input" type="url" required maxLength={2048} placeholder="https://example.com" value={url} onChange={(event) => setUrl(event.target.value)} />
        <label className="form-label" htmlFor="test-profile">Device profile</label><select id="test-profile" className="form-input" value={profile} onChange={(event) => setProfile(event.target.value)}><option value="mobile">Mobile</option><option value="desktop">Desktop</option></select>
        <span className="form-label">Audit categories</span><div className="category-options">{[['performance', 'Performance'], ['accessibility', 'Accessibility'], ['best-practices', 'Best practices'], ['seo', 'SEO']].map(([value, label]) => <label key={value}><input type="checkbox" checked={categories.includes(value)} onChange={() => toggle(value)} />{label}</label>)}</div>
        <div className="form-note"><ShieldCheck size={15} /> Targets must resolve to public IP addresses. Browser requests pass through an SSRF-filtering egress proxy.</div>
        {formError && <div className="inline-error" role="alert">{formError}</div>}{error && <div className="inline-error" role="status">{error}</div>}
        <div className="modal-actions"><button className="button button-primary" disabled={busy || categories.length === 0}><Zap size={15} />{busy ? 'Queueing…' : 'Start test'}</button></div>
      </form>
    </section>
    <section className="panel performance-history"><div className="panel-heading"><div><h2>Recent tests</h2><p>Test status refreshes every 5 seconds.</p></div><span className="count-badge">{tests.length}</span></div>
      {tests.length ? <div className="performance-test-list">{tests.map((test) => <article className="performance-test-item" key={test.id}><div className="performance-test-title"><strong>{test.url}</strong><span className={`test-status ${test.status}`}>{test.status}</span></div><p>{test.device_profile} · {test.categories.join(', ')} · {new Date(test.created_at).toLocaleString()}</p>{test.status === 'completed' && test.metrics && <div className="test-score-row">{[['Performance', 'performance_score'], ['Accessibility', 'accessibility_score'], ['Best practices', 'best_practices_score'], ['SEO', 'seo_score']].filter(([, key]) => test.metrics?.[key] != null).map(([label, key]) => <span key={key}><strong>{test.metrics?.[key]}</strong><small>{label}</small></span>)}</div>}{test.status === 'failed' && <p className="error-text">{test.error_message}</p>}{test.status === 'completed' && <button className="link-button" onClick={() => void showReport(test)}>View full Lighthouse report <ArrowUpRight size={13} /></button>}</article>)}</div> : <div className="tests-empty"><div className="tests-empty-icon"><Gauge size={20} /></div><strong>No tests run yet</strong><span>Start a test to see its persisted status and Lighthouse metrics here.</span></div>}
    </section>
    {report && <div className="modal-backdrop" role="presentation" onClick={() => setReport(null)}><section className="report-modal" role="dialog" aria-modal="true" aria-label="Lighthouse report" onClick={(event) => event.stopPropagation()}><button className="modal-close" aria-label="Close report" onClick={() => setReport(null)}>×</button><div className="panel-heading"><div><h2>Lighthouse report</h2><p>Full report artifact (lab data)</p></div></div><pre className="report-json">{JSON.stringify(report.data, null, 2)}</pre></section></div>}
  </div>
}

function MetricCard({ icon, iconClass, label, value, detail, detailIcon }: { icon: React.ReactNode; iconClass: string; label: string; value: string; detail: string; detailIcon?: React.ReactNode }) {
  return <article className="metric-card"><div className="metric-top"><span className={`metric-icon ${iconClass}`}>{icon}</span></div><div className="metric-value">{value}</div><div className="metric-label">{label}</div><div className="metric-detail">{detailIcon && <span>{detailIcon}</span>}{detail}</div></article>
}

function ServiceRow({ name, state }: { name: string; state: ApiState }) {
  const text = state === 'healthy' ? 'Operational' : state === 'checking' ? 'Checking' : 'Unavailable'
  return <div className="service-row"><span className="service-name"><i className={`service-dot ${state}`} />{name}</span><span className={`service-state ${state}`}>{text}</span></div>
}

function WebsiteRow({ site, compact = false, onEdit, onToggle, onCheck, onDelete, onDetails }: { site: Website; compact?: boolean; onEdit?: () => void; onToggle?: () => void; onCheck?: () => void; onDelete?: () => void; onDetails?: () => void }) {
  const checked = site.last_checked_at ? new Date(site.last_checked_at).toLocaleString() : 'Not checked yet'
  const status = !site.is_active ? 'Paused' : site.current_status === 'up' ? 'Operational' : site.current_status === 'down' ? 'Down' : 'Waiting for first check'
  return <div className={`website-data-row ${compact ? 'compact' : ''}`}>
    <span className="website-cell"><span className="site-favicon"><Globe2 size={15} /></span><span><strong>{site.name}</strong><small>{site.normalized_host}</small></span></span>
    <span className={`website-status ${site.current_status}`}><i />{status}{site.current_status === 'down' && site.consecutive_failures > 0 ? ` · ${site.consecutive_failures} failures` : ''}</span>
    <span className="website-muted">{site.last_response_time_ms === null ? '—' : `${site.last_response_time_ms} ms`}</span>
    <span className="website-muted">{checked}</span>
    <span className="website-muted">{Math.round(site.uptime_interval_seconds / 60)} min</span>
    {!compact && <span className="website-row-actions"><button aria-label={`${site.name} history`} title="View website history" onClick={onDetails}><LineChart size={14} /></button><button aria-label={`Edit ${site.name}`} title="Edit settings" onClick={onEdit}><Pencil size={14} /></button><button aria-label={`Check ${site.name} now`} title="Check now" onClick={onCheck} disabled={!site.is_active}><RefreshCw size={14} /></button><button aria-label={site.is_active ? `Pause ${site.name}` : `Resume ${site.name}`} title={site.is_active ? 'Pause monitoring' : 'Resume monitoring'} onClick={onToggle}>{site.is_active ? <Pause size={14} /> : <Play size={14} />}</button><button aria-label={`Remove ${site.name}`} title="Remove website" onClick={onDelete}><Trash2 size={14} /></button></span>}
  </div>
}

function WebsitesPage({ websites, total, error, query, onAdd, onEdit, onDetails, onToggle, onCheck, onDelete }: { websites: Website[]; total: number; error: string; query: string; onAdd: () => void; onEdit: (site: Website) => void; onDetails: (site: Website) => void; onToggle: (site: Website) => void; onCheck: (site: Website) => void; onDelete: (site: Website) => void }) {
  return <section className="panel full-websites-panel">
    <div className="panel-heading"><div><h2>Your websites <span className="count-badge">{total}</span></h2><p>Add URLs and configure how often they should be checked.</p></div><button className="button button-primary" onClick={onAdd}><Plus size={15} /> Add website</button></div>
    {error && <div className="inline-error">{error}</div>}
    {websites.length ? <><div className="table-head full-table-head"><span>WEBSITE</span><span>STATUS</span><span>RESPONSE</span><span>LAST CHECK</span><span>INTERVAL</span><span /></div>{websites.map((site) => <WebsiteRow key={site.id} site={site} onEdit={() => onEdit(site)} onDetails={() => onDetails(site)} onToggle={() => onToggle(site)} onCheck={() => onCheck(site)} onDelete={() => onDelete(site)} />)}<div className="monitoring-note"><Clock3 size={14} /> Checks run automatically at the saved interval. Open history for performance trends or use row actions to manage monitoring.</div></> : <div className="websites-empty-state"><div className="empty-site-icon"><Globe2 size={20} /></div><strong>{query && total ? `No websites match “${query}”` : 'No websites added yet'}</strong><span>{total ? 'Try another search.' : 'Save a public URL to configure its uptime monitoring interval.'}</span>{!total && <button className="button button-primary" onClick={onAdd}><Plus size={15} /> Add your first website</button>}</div>}
  </section>
}

const performanceMetrics = [
  { key: 'performance_score', label: 'Performance score', unit: '/100' },
  { key: 'fcp_ms', label: 'First Contentful Paint', unit: 'ms' },
  { key: 'lcp_ms', label: 'Largest Contentful Paint', unit: 'ms' },
  { key: 'cls', label: 'Cumulative Layout Shift', unit: '' },
  { key: 'tbt_ms', label: 'Total Blocking Time', unit: 'ms' },
  { key: 'speed_index_ms', label: 'Speed Index', unit: 'ms' },
] as const

function WebsiteDetailModal({ website, onClose }: { website: Website; onClose: () => void }) {
  const [profile, setProfile] = useState<'mobile' | 'desktop'>(website.mobile_enabled ? 'mobile' : 'desktop')
  const [metricKey, setMetricKey] = useState<(typeof performanceMetrics)[number]['key']>('performance_score')
  const [performanceRows, setPerformanceRows] = useState<PerformanceHistoryRow[]>([])
  const [uptimeRows, setUptimeRows] = useState<UptimeCheck[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [lastFetchedAt, setLastFetchedAt] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    setLoading(true)
    setError('')
    setPerformanceRows([])
    setUptimeRows([])
    void Promise.all([
      apiFetch(`/api/v1/websites/${website.id}/performance-history?profile=${profile}&limit=100`, { cache: 'no-store' }),
      apiFetch(`/api/v1/websites/${website.id}/history?limit=100`, { cache: 'no-store' }),
    ]).then(async ([performanceResponse, uptimeResponse]) => {
      const performanceBody = await performanceResponse.json() as PerformanceHistoryRow[] | { detail?: string }
      const uptimeBody = await uptimeResponse.json() as UptimeCheck[] | { detail?: string }
      if (!performanceResponse.ok) throw new Error('detail' in performanceBody ? performanceBody.detail : 'Could not load Lighthouse history')
      if (!uptimeResponse.ok) throw new Error('detail' in uptimeBody ? uptimeBody.detail : 'Could not load uptime history')
      if (active) {
        setPerformanceRows(performanceBody as PerformanceHistoryRow[])
        setUptimeRows(uptimeBody as UptimeCheck[])
        setLastFetchedAt(new Date().toISOString())
      }
    }).catch((issue: unknown) => {
      if (active) setError(issue instanceof Error ? issue.message : 'Could not load website history')
    }).finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [website.id, profile])

  const metric = performanceMetrics.find((item) => item.key === metricKey) ?? performanceMetrics[0]
  const chartRuns = performanceRows.filter((run) => run.status === 'completed' && typeof run[metric.key] === 'number').reverse()
  const chartUptime = uptimeRows.filter((run) => run.response_time_ms != null).reverse()

  return <div className="modal-backdrop detail-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
    <section className="website-detail-modal" role="dialog" aria-modal="true" aria-labelledby="website-detail-title">
      <button className="modal-close" aria-label="Close website history" onClick={onClose}>×</button>
      <div className="panel-heading detail-heading"><div><span className="eyebrow">WEBSITE HISTORY</span><h2 id="website-detail-title">{website.name}</h2><p>{website.url}</p></div><span className={`website-status ${website.current_status}`}><i />{website.current_status === 'up' ? 'Operational' : website.current_status === 'down' ? 'Down' : 'Waiting for first check'}</span></div>
      <div className="detail-config-grid">
        <div><span>UPTIME CHECKS</span><strong>{website.uptime_enabled ? `Every ${Math.round(website.uptime_interval_seconds / 60)} min` : 'Paused'}</strong></div>
        <div><span>PERFORMANCE AUDITS</span><strong>{website.performance_enabled ? `Every ${Math.round(website.performance_interval_seconds / 3600)} hours` : 'Disabled'}</strong></div>
        <div><span>DEVICE PROFILES</span><strong>{[website.mobile_enabled && 'Mobile', website.desktop_enabled && 'Desktop'].filter(Boolean).join(' · ') || 'None'}</strong></div>
        <div><span>LAST UPTIME CHECK</span><strong>{website.last_checked_at ? new Date(website.last_checked_at).toLocaleString() : 'No check yet'}</strong></div>
      </div>
      {error && <div className="inline-error" role="alert">{error}</div>}
      <section className="detail-chart-section">
        <div className="panel-heading detail-chart-heading"><div><h3>Lighthouse history <span className="lab-badge">LAB DATA</span></h3><p>Only completed audits with the selected profile are charted.</p></div><div className="detail-controls">
          {website.mobile_enabled && website.desktop_enabled && <label className="sr-only" htmlFor="history-profile">Device profile</label>}
          {website.mobile_enabled && website.desktop_enabled && <select id="history-profile" className="form-input compact-select" value={profile} onChange={(event) => setProfile(event.target.value as 'mobile' | 'desktop')}><option value="mobile">Mobile</option><option value="desktop">Desktop</option></select>}
          <label className="sr-only" htmlFor="history-metric">Metric</label><select id="history-metric" className="form-input compact-select" value={metricKey} onChange={(event) => setMetricKey(event.target.value as typeof metricKey)}>{performanceMetrics.map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}</select>
        </div></div>
        {loading ? <div className="detail-empty" role="status">Loading website history…</div> : chartRuns.length ? <HistoryLineChart points={chartRuns.map((run) => ({ date: run.completed_at ?? run.created_at, value: run[metric.key] as number }))} unit={metric.unit} label={`${metric.label} over time`} /> : <div className="detail-empty"><Gauge size={20} /><strong>No {profile} Lighthouse history yet</strong><span>{website.performance_enabled ? 'The first scheduled run will appear after the next audit completes.' : 'Enable scheduled audits in website settings, or run a Quick test for this URL.'}</span></div>}
      </section>
      <section className="detail-chart-section uptime-detail-section">
        <div className="panel-heading detail-chart-heading"><div><h3>Uptime response history</h3><p>Response duration in milliseconds · last 100 checks</p></div></div>
        {loading ? <div className="detail-empty" role="status">Loading uptime history…</div> : chartUptime.length ? <HistoryLineChart points={chartUptime.map((run) => ({ date: run.checked_at, value: run.response_time_ms as number, note: run.is_up ? `HTTP ${run.status_code ?? 'success'}` : `${run.error_type ?? 'Failed check'}` }))} unit="ms" label="Uptime response time in milliseconds" /> : <div className="detail-empty"><Clock3 size={19} /><strong>No uptime history yet</strong><span>Completed scheduled checks will appear here.</span></div>}
      </section>
      <div className="detail-footer"><span>{lastFetchedAt ? `Data last fetched ${new Date(lastFetchedAt).toLocaleTimeString()}` : 'History has not loaded yet'}</span><button className="button button-secondary button-small" onClick={onClose}>Close</button></div>
    </section>
  </div>
}

function HistoryLineChart({ points, unit, label }: { points: { date: string; value: number; note?: string }[]; unit: string; label: string }) {
  const width = 780
  const height = 190
  const values = points.map((point) => point.value)
  const min = Math.min(...values)
  const max = Math.max(...values)
  const range = Math.max(1, max - min)
  const coords = points.map((point, index) => ({
    ...point,
    x: points.length === 1 ? width / 2 : 16 + (index / (points.length - 1)) * (width - 32),
    y: height - 16 - ((point.value - min) / range) * (height - 32),
  }))
  const path = coords.map((point, index) => `${index ? 'L' : 'M'} ${point.x} ${point.y}`).join(' ')
  return <div className="history-chart-wrap"><div className="history-chart-summary"><span>{min === max ? `${min}${unit}` : `${min.toFixed(unit ? 0 : 2)}${unit} – ${max.toFixed(unit ? 0 : 2)}${unit}`}</span><span>{points.length} data points</span></div><svg className="history-chart-svg" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" role="img" aria-label={label}>{[0, 1, 2, 3].map((line) => <line key={line} x1="0" x2={width} y1={(height / 3) * line} y2={(height / 3) * line} className="chart-rule" />)}{points.length > 1 && <path d={path} className="history-line" />}{coords.map((point, index) => <circle key={`${point.date}-${index}`} cx={point.x} cy={point.y} r="4" className="history-point"><title>{`${new Date(point.date).toLocaleString()}: ${point.value}${unit}${point.note ? ` · ${point.note}` : ''}`}</title></circle>)}</svg><div className="history-chart-axis"><span>{new Date(points[0].date).toLocaleString()}</span><span>{new Date(points[points.length - 1].date).toLocaleString()}</span></div></div>
}

function UptimeChart({ points }: { points: UptimeDay[] }) {
  const width = 760
  const height = 155
  const minValue = Math.min(90, ...points.map((point) => point.uptime_percentage))
  const maxValue = Math.max(100, ...points.map((point) => point.uptime_percentage))
  const span = Math.max(1, maxValue - minValue)
  const coords = points.map((point, index) => ({
    x: points.length === 1 ? width / 2 : (index / (points.length - 1)) * width,
    y: height - ((point.uptime_percentage - minValue) / span) * height,
    value: point.uptime_percentage,
  }))
  const path = coords.map((point, index) => `${index ? 'L' : 'M'} ${point.x} ${point.y}`).join(' ')
  return <div className="uptime-chart-wrap">
    <div className="chart-legend"><span><i />Daily uptime</span><strong>Percent of successful checks</strong></div>
    <div className="uptime-chart-body"><div className="chart-y-labels"><span>100%</span><span>95%</span><span>90%</span></div><svg className="uptime-chart-svg" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" role="img" aria-label="Daily uptime percentage over the last 30 days">
      {[0, 1, 2].map((line) => <line key={line} x1="0" x2={width} y1={(height / 2) * line} y2={(height / 2) * line} className="chart-rule" />)}
      {coords.length > 1 && <path d={path} className="uptime-line" />}
      {coords.map((point, index) => <circle key={points[index].date} cx={point.x} cy={point.y} r="3.5" className="uptime-point"><title>{`${formatDay(points[index].date)}: ${point.value}% uptime`}</title></circle>)}
    </svg></div>
    <div className="chart-axis"><span>{formatDay(points[0].date)}</span><span>Today · {points[points.length - 1]?.check_count} checks</span></div>
  </div>
}

function formatDay(value: string) {
  return new Date(`${value}T12:00:00`).toLocaleDateString()
}

function IncidentsPage({ incidents }: { incidents: Incident[] }) {
  const openCount = incidents.filter((incident) => incident.status === 'open').length
  return <section className="panel incidents-panel">
    <div className="panel-heading"><div><h2>Incident history <span className="count-badge">{openCount} open</span></h2><p>Repeated uptime failures and sustained same-profile performance regressions are tracked here.</p></div></div>
    {incidents.length ? <div className="incident-list">{incidents.map((incident) => <article className="incident-item" key={incident.id}>
      <div className={`incident-mark ${incident.status}`}><AlertCircle size={17} /></div>
      <div className="incident-copy"><strong>{incident.summary}</strong><span>{new Date(incident.started_at).toLocaleString()} · {incident.incident_type === 'performance_regression' ? 'Lighthouse lab performance' : incident.last_error_type ?? 'HTTP check'}</span></div>
      <span className={`incident-state ${incident.status}`}>{incident.status === 'open' ? 'Ongoing' : 'Resolved'}</span>
    </article>)}</div> : <div className="incident-empty"><div className="empty-site-icon"><ShieldCheck size={20} /></div><strong>No incidents recorded</strong><span>When repeated failures or recoveries occur, their timeline will appear here.</span></div>}
  </section>
}

function WebsiteModal({ initialSite, defaultIntervalSeconds, onClose, onSaved }: { initialSite?: Website; defaultIntervalSeconds: number; onClose: () => void; onSaved: (site: Website) => void }) {
  const [url, setUrl] = useState(initialSite?.url ?? '')
  const [name, setName] = useState(initialSite?.name ?? '')
  const [interval, setInterval] = useState(String(initialSite?.uptime_interval_seconds ?? defaultIntervalSeconds))
  const [statusCodes, setStatusCodes] = useState(initialSite?.expected_status_codes.join(', ') ?? '200')
  const [expectedContent, setExpectedContent] = useState(initialSite?.expected_content ?? '')
  const [performanceEnabled, setPerformanceEnabled] = useState(initialSite?.performance_enabled ?? false)
  const [performanceInterval, setPerformanceInterval] = useState(String(initialSite?.performance_interval_seconds ?? 21600))
  const [mobileEnabled, setMobileEnabled] = useState(initialSite?.mobile_enabled ?? true)
  const [desktopEnabled, setDesktopEnabled] = useState(initialSite?.desktop_enabled ?? true)
  const [performanceCategories, setPerformanceCategories] = useState<string[]>(initialSite?.performance_categories ?? ['performance'])
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setError('')
    const codes = statusCodes.split(',').map((value) => Number(value.trim())).filter((value) => Number.isInteger(value))
    if (!codes.length || codes.some((code) => code < 100 || code > 599)) {
      setError('Enter one or more HTTP status codes between 100 and 599, separated by commas.')
      return
    }
    if (performanceEnabled && !mobileEnabled && !desktopEnabled) {
      setError('Enable at least one device profile for performance audits.')
      return
    }
    if (performanceEnabled && performanceCategories.length === 0) {
      setError('Select at least one Lighthouse category.')
      return
    }
    setSaving(true)
    try {
      const response = await apiFetch(initialSite ? `/api/v1/websites/${initialSite.id}` : '/api/v1/websites', {
        method: initialSite ? 'PATCH' : 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...(initialSite ? {} : { url, name: name.trim() || null }),
          name: name.trim() || undefined,
          uptime_interval_seconds: Number(interval),
          expected_status_codes: codes,
          expected_content: expectedContent.trim() || null,
          performance_enabled: performanceEnabled,
          performance_interval_seconds: Number(performanceInterval),
          mobile_enabled: mobileEnabled,
          desktop_enabled: desktopEnabled,
          performance_categories: performanceCategories,
        }),
      })
      const body = (await response.json()) as Website | { detail?: string }
      if (!response.ok) throw new Error('detail' in body ? body.detail : 'Unable to save this website')
      onSaved(body as Website)
    } catch (submissionError) {
      setError(submissionError instanceof Error ? submissionError.message : 'Unable to save this website')
    } finally {
      setSaving(false)
    }
  }

  return <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
    <section className="website-modal" role="dialog" aria-modal="true" aria-labelledby="add-website-title">
      <button className="modal-close" aria-label="Close" onClick={onClose}>×</button>
      <div className="modal-icon"><Globe2 size={20} /></div>
      <h2 id="add-website-title">{initialSite ? 'Edit website settings' : 'Add a website'}</h2>
      <p className="modal-subtitle">{initialSite ? 'Update uptime and recurring performance schedules.' : 'Save a public website and configure recurring monitoring.'}</p>
      <form onSubmit={submit}>
        <label className="form-label" htmlFor="website-url">Website URL</label>
        <input id="website-url" className="form-input" type="url" placeholder="https://example.com" value={url} onChange={(event) => setUrl(event.target.value)} required={!initialSite} disabled={Boolean(initialSite)} autoFocus={!initialSite} />
        <label className="form-label" htmlFor="website-name">Display name <span>Optional</span></label>
        <input id="website-name" className="form-input" type="text" placeholder="My website" value={name} onChange={(event) => setName(event.target.value)} maxLength={200} />
        <label className="form-label" htmlFor="website-interval">Check interval</label>
        <select id="website-interval" className="form-input" value={interval} onChange={(event) => setInterval(event.target.value)}>
          <option value="300">Every 5 minutes</option>
          <option value="600">Every 10 minutes</option>
          <option value="900">Every 15 minutes</option>
          <option value="1800">Every 30 minutes</option>
        </select>
        <label className="form-label" htmlFor="website-status-codes">Expected HTTP status codes</label>
        <input id="website-status-codes" className="form-input" type="text" value={statusCodes} onChange={(event) => setStatusCodes(event.target.value)} placeholder="200, 204" />
        <label className="form-label" htmlFor="website-content">Expected response text <span>Optional</span></label>
        <input id="website-content" className="form-input" type="text" value={expectedContent} onChange={(event) => setExpectedContent(event.target.value)} placeholder="A short phrase that should appear on the page" maxLength={2000} />
        <label className="schedule-toggle"><input type="checkbox" checked={performanceEnabled} onChange={(event) => setPerformanceEnabled(event.target.checked)} /><span><strong>Schedule Lighthouse audits</strong><small>Runs separately from uptime checks. Results are lab measurements.</small></span></label>
        {performanceEnabled && <div className="performance-schedule-fields">
          <label className="form-label" htmlFor="performance-interval">Audit interval</label>
          <select id="performance-interval" className="form-input" value={performanceInterval} onChange={(event) => setPerformanceInterval(event.target.value)}>
            <option value="21600">Every 6 hours</option><option value="43200">Every 12 hours</option><option value="86400">Every 24 hours</option><option value="604800">Every 7 days</option>
          </select>
          <span className="form-label">Device profiles</span>
          <div className="category-options"><label><input type="checkbox" checked={mobileEnabled} onChange={(event) => setMobileEnabled(event.target.checked)} />Mobile</label><label><input type="checkbox" checked={desktopEnabled} onChange={(event) => setDesktopEnabled(event.target.checked)} />Desktop</label></div>
          <span className="form-label">Lighthouse categories</span>
          <div className="category-options">{[['performance', 'Performance'], ['accessibility', 'Accessibility'], ['best-practices', 'Best practices'], ['seo', 'SEO']].map(([value, label]) => <label key={value}><input type="checkbox" checked={performanceCategories.includes(value)} onChange={() => setPerformanceCategories((values) => values.includes(value) ? values.filter((item) => item !== value) : [...values, value])} />{label}</label>)}</div>
        </div>}
        {error && <div className="inline-error">{error}</div>}
        <div className="form-note"><ShieldCheck size={14} /><span>{initialSite ? 'Website URL is fixed after registration. Uptime and performance schedules can be configured independently.' : 'Only public HTTP and HTTPS destinations are allowed. Uptime and performance schedules can be configured independently.'}</span></div>
        <div className="modal-actions"><button type="button" className="button button-secondary" onClick={onClose}>Cancel</button><button type="submit" className="button button-primary" disabled={saving}>{saving ? 'Saving…' : initialSite ? 'Save changes' : <><Plus size={15} /> Add website</>}</button></div>
      </form>
    </section>
  </div>
}

export default App

/* PRISM web — общая шапка (островок на каждой странице).
   Сама управляет темой (dark-first, как в DS); навигация — настоящими ссылками
   (страницы сайта раздельные), активный пункт приходит пропсом `active`. */
import React from 'react';
import { Icon } from './chrome/Chrome.jsx';

const ReleaseTour = React.lazy(() => import('./ReleaseTour.jsx'));
const tourVersion = '2.0.0';
// Просмотр черновика не закрывает анонс релиза.
const tourSeen = 'prism:tour:' + tourVersion + ':release';

function ReleaseButton({version,home}) {
  const [open,setOpen]=React.useState(false);
  React.useEffect(()=>{
    if (!home || version !== tourVersion || location.hash) return;
    if (location.pathname.replace(/\/$/,'') !== BASE.replace(/\/$/,'')) return;
    try {
      if (localStorage.getItem(tourSeen)) return;
    } catch { /* Хранилище может быть отключено. */ }
    setOpen(true);
  },[home,version]);
  function close(){
    try { localStorage.setItem(tourSeen,'1'); } catch {}
    setOpen(false);
  }
  if(version !== tourVersion) return <span className="hide-mobile">v{version || '—'}</span>;
  return <>
    <button type="button" aria-haspopup="dialog" title="Что нового в PRISM 2.0" onClick={()=>setOpen(true)}
      style={{font:'12px var(--font-mono)',color:'var(--brand)',padding:'6px 0',background:'none',border:0,cursor:'pointer'}}>v{version}</button>
    {open && <React.Suspense fallback={null}><ReleaseTour close={close}/></React.Suspense>}
  </>;
}

const BASE = import.meta.env.BASE_URL;
const NAV = [
  { key: 'leaderboard', label: 'лидерборд', href: BASE },
  { key: 'methodology', label: 'методология', href: `${BASE}methodology` },
  { key: 'tasks', label: 'задачи', href: `${BASE}tasks` },
  { key: 'inspector', label: 'инспектор', href: `${BASE}inspector/` },
  { key: 'docs', label: 'документация', href: `${BASE}docs` },
];

function NavLink({ label, href, active }) {
  const [hover, setHover] = React.useState(false);
  return (
    <a href={href} className="site-nav-link" onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}
      style={{
        textDecoration: 'none', fontFamily: 'var(--font-mono)', fontSize: 13, fontWeight: active ? 600 : 500,
        color: active ? 'var(--ink-100)' : (hover ? 'var(--ink-200)' : 'var(--ink-400)'),
        position: 'relative', letterSpacing: '0.005em',
        whiteSpace: 'nowrap', flex: 'none',
        transition: 'color var(--dur-fast) var(--ease)',
      }}>
      {label}
      {active && <span style={{ position: 'absolute', left: -2, right: -2, bottom: -1, height: 2, background: 'var(--brand)' }} />}
    </a>
  );
}

function ThemeToggle({ theme, onToggle }) {
  const [hover, setHover] = React.useState(false);
  const light = theme === 'light';
  return (
    <button onClick={onToggle} title={light ? 'Тёмная тема' : 'Светлая тема'} aria-label="Сменить тему"
      onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}
      style={{
        width: 32, height: 32, display: 'grid', placeItems: 'center', cursor: 'pointer',
        borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-strong)',
        background: hover ? 'var(--surface-raised)' : 'var(--surface)',
        color: 'var(--ink-200)', transition: 'background var(--dur-fast) var(--ease)',
      }}>
      <Icon name={light ? 'moon' : 'sun'} size={16} />
    </button>
  );
}

function StarButton({ repo }) {
  const [hover, setHover] = React.useState(false);
  const url = repo?.url || 'https://github.com/genlab-1c/prism';
  const slug = url.replace(/^https?:\/\/github\.com\//, '').replace(/\/$/, '');
  // счётчик тянем с GitHub API на клиенте (near real-time); build-значение — стартовое/фолбэк
  const [stars, setStars] = React.useState(repo?.stars ?? null);
  React.useEffect(() => {
    const key = `prism:stars:${slug}`;
    const ttl = 15 * 60 * 1000;
    let lastKnown = null;
    try {
      const cached = JSON.parse(localStorage.getItem(key));
      if (Number.isSafeInteger(cached?.count) && cached.count >= 0) {
        lastKnown = cached.count;
        setStars(lastKnown);
      }
      if (cached?.until > Date.now()) return;
    } catch { /* Хранилище браузера может быть отключено. */ }
    const controller = new AbortController();
    const cache = count => {
      try { localStorage.setItem(key, JSON.stringify({ count, until: Date.now() + ttl })); }
      catch { /* Бейдж работает и без хранилища. */ }
    };
    fetch(`https://api.github.com/repos/${slug}`, { signal: controller.signal })
      .then(async r => {
        if (!r.ok) return cache(lastKnown);
        const count = (await r.json()).stargazers_count;
        if (!controller.signal.aborted && Number.isSafeInteger(count) && count >= 0) {
          setStars(count);
          cache(count);
        }
      })
      .catch(() => { if (!controller.signal.aborted) cache(lastKnown); });
    return () => controller.abort();
  }, [slug]);
  return (
    <a href={url} target="_blank" rel="noreferrer" className="gh-button"
      onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}
      style={{ display: 'inline-flex', alignItems: 'stretch', borderRadius: 'var(--radius-sm)', overflow: 'hidden', border: '1px solid var(--border-strong)', textDecoration: 'none' }}>
      <span style={{
        display: 'inline-flex', alignItems: 'center', gap: 7, padding: '0 11px', height: 30,
        background: hover ? 'var(--navy-600)' : 'var(--surface-raised)', color: 'var(--ink-100)',
        fontFamily: 'var(--font-mono)', fontSize: 12.5, fontWeight: 500, transition: 'background var(--dur-fast) var(--ease)',
      }}>
        <span className="gh-star" style={{ color: 'var(--one-c)' }}><Icon name="star" size={14} /></span><span className="hide-mobile">GitHub</span>
      </span>
      {stars != null && (
        <span style={{
          display: 'inline-flex', alignItems: 'center', padding: '0 11px', height: 30, borderLeft: '1px solid var(--border-strong)',
          background: 'var(--surface)', color: 'var(--ink-100)', fontFamily: 'var(--font-mono)', fontSize: 12.5, fontWeight: 700,
        }}>{stars}</span>
      )}
    </a>
  );
}

export default function SiteHeader({ active = 'leaderboard', version = '', repo = null, defaultBank }) {
  const [bank11, setBank11] = React.useState(defaultBank === '1.1');
  React.useEffect(() => {
    const sync = () => {
      const bank = new URLSearchParams(location.search).get('bank');
      setBank11(['1.1', 'prism-1.1-1226'].includes(bank) ||
        (defaultBank === '1.1' && !['1.0', 'prism-1.0-0626'].includes(bank)));
    };
    sync();
    window.addEventListener('popstate', sync);
    window.addEventListener('prism-bankchange', sync);
    return () => { window.removeEventListener('popstate', sync); window.removeEventListener('prism-bankchange', sync); };
  }, [defaultBank]);
  const [theme, setTheme] = React.useState(
    () => (typeof document !== 'undefined' && document.documentElement.getAttribute('data-theme')) || 'dark',
  );
  const toggleTheme = () => {
    const next = theme === 'light' ? 'dark' : 'light';
    setTheme(next);
    document.documentElement.setAttribute('data-theme', next);
    try { localStorage.setItem('prism-theme', next); } catch (e) {}
  };
  const logo = `${BASE}assets/${theme === 'light' ? 'locklight' : 'lockdark'}.png`;

  return (
    <header style={{
      position: 'sticky', top: 0, zIndex: 20,
      background: 'var(--surface-translucent)', backdropFilter: 'blur(12px)',
      WebkitBackdropFilter: 'blur(12px)', borderBottom: '1px solid var(--line)',
    }}>
      {/* Раскладка — классами (CSS-медиазапросы), не через JS isMobile: иначе на мобиле
          первый рендер десктопный и шапка прыгает при гидрации/переходах. См. styles.css. */}
      <div className="site-header-inner">
        <div className="site-header-left">
          <a href={BASE} style={{ display: 'flex', alignItems: 'center' }}>
            <img src={logo} alt="PRISM" style={{ height: 26, width: 'auto', display: 'block' }} />
          </a>
          <span aria-hidden="true" className="hide-mobile" style={{ color:'var(--line)',fontSize:18 }}>/</span>
          <a href={BASE} className="hide-mobile crumb-link" style={{ fontFamily: 'var(--font-mono)', fontSize: 13, color: 'var(--ink-300)' }}>genlab-1c</a>
        </div>
        <nav className="nav-bar site-header-nav">
          {NAV.map((n) => <NavLink key={n.key} label={n.label} href={(n.key === 'leaderboard' || n.key === 'tasks') ? `${n.href}?bank=${bank11 ? '1.1' : '1.0'}` : n.href} active={active === n.key} />)}
        </nav>
        <div className="site-header-right">
          <ReleaseButton version={version} home={active==='leaderboard'}/>
          <ThemeToggle theme={theme} onToggle={toggleTheme} />
          <StarButton repo={repo} />
        </div>
      </div>
    </header>
  );
}

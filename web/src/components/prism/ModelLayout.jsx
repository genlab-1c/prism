import React from 'react';
import { Icon } from '../chrome/Chrome.jsx';
import { Button } from '../core/Button.jsx';
import { useIsMobile } from '../../lib/useMediaQuery.js';
import { ModelNav } from './ModelPanels.jsx';

const BASE = import.meta.env.BASE_URL;

export function ModelRank({rank, numbered = false}) {
  const podium = rank <= 3;
  const rankText = podium && !numbered ? `ТОП-${rank}` : `#${rank}`;
  return <span style={{ display: 'inline-flex', alignItems: 'center', height: 30, padding: '0 14px', borderRadius: 'var(--radius-pill)', background: podium ? 'var(--prism)' : 'var(--surface-sunken)', border: podium ? 'none' : '1px solid var(--line)', color: podium ? 'var(--brand-ink)' : 'var(--ink-200)', fontFamily: 'var(--font-mono)', fontSize: 14, fontWeight: 700, letterSpacing: '0.02em' }}>{rankText}</span>;
}

function ShareBar({ model, path }) {
  const [doneLink, setDoneLink] = React.useState(false);
  const url = (typeof window !== 'undefined' ? window.location.origin : '') + BASE + (path ?? 'm/' + model.id);

  const flash = (set) => { set(true); setTimeout(() => set(false), 1400); };
  const shareLink = async () => {
    if (typeof navigator !== 'undefined' && navigator.share) {
      try { await navigator.share({ title: `${model.name} · prism`, url }); return; } catch (e) { if (e.name === 'AbortError') return; }
    }
    try { await navigator.clipboard.writeText(url); } catch { window.prompt('Ссылка на модель', url); return; }
    flash(setDoneLink);
  };

  return (
    <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
      <Button variant="primary" size="sm" iconLeft={<Icon name={doneLink ? 'check' : 'share'} size={15} />} onClick={shareLink}>
        {doneLink ? 'ссылка скопирована' : 'Поделиться'}
      </Button>
    </div>
  );
}

export function ModelDetailLayout({ model:m, ranked, idx, navigate, exportControl, summary, children, sharePath, className }) {
  const isMobile = useIsMobile();
  const prevModel = idx > 0 ? ranked[idx - 1] : null; // выше по рангу
  const nextModel = idx >= 0 && idx < ranked.length - 1 ? ranked[idx + 1] : null; // ниже по рангу

  return (
    <main className={className} style={className ? undefined : { maxWidth: 'var(--container)', margin: '0 auto', padding: '0 24px' }}>
      <div style={{ paddingTop: className ? 0 : 28, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, flexWrap: 'wrap' }}>
        <Button variant="ghost" size="sm" iconLeft={<Icon name="arrowLeft" size={16} />} onClick={() => navigate('leaderboard')}>Лидерборд</Button>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
          {exportControl}
          <ShareBar model={m} path={sharePath} />
        </div>
      </div>

      {/* пред/след модель по общему рангу — листать рейтинг, не возвращаясь в лидерборд */}
      <ModelNav prevModel={prevModel} nextModel={nextModel} idx={idx} isMobile={isMobile} navigate={navigate} style={className ? undefined : { marginTop: 12 }} />

      {/* Карточка-вердикт — она же герой страницы (имя модели здесь, в шапке не дублируем) */}
      <section style={className ? undefined : { margin: '18px 0 28px' }}>
        {summary}
      </section>

      {children}

      {/* мобила: дубль переключателя пред/след внизу — чтобы не листать наверх после кода */}
      {isMobile && <ModelNav prevModel={prevModel} nextModel={nextModel} idx={idx} isMobile={isMobile} navigate={navigate} style={{ marginTop: 4, marginBottom: 8 }} />}
    </main>
  );
}

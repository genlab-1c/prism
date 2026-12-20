/* ============================================================
   PRISM web — синхронизация документации из MkDocs.
   Источник правды — страницы в docs/ и tasks/README.md (их же рендерит MkDocs).
   Здесь копия в src/content/md/ (заигнорена), с правкой MkDocs-синтаксиса
   под Astro: admonitions (!!! / ???) → блок-цитаты, снятие <div>-обёрток
   и генераторных HTML-комментариев. Контент не меняем — только синтаксис.
   ============================================================ */
import fs from 'node:fs';
import { spawnSync } from 'node:child_process';
import yaml from 'js-yaml';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, '..', '..');
const OUT = path.join(HERE, '..', 'src', 'content', 'md');

// Какие документы берём в сайт (slug → файл, заголовок, в каком разделе nav).
// Публичные адреса сохраняются при переносе исходных страниц.
const docs = path.join(REPO, 'docs');
const overrides = {
  'introduction/about.md': { slug: 'introduction-about', seoTitle: 'О проекте PRISM' },
  'community/research.md': { slug: 'community-research' },
  'methodology/scoring.md': { slug: 'how-it-works', seoTitle: 'Методика SMOP — как PRISM оценивает код 1С' },
  'architecture/index.md': { seoTitle: 'Архитектура PRISM — от банка задач до оценки решений' },
  'methodology/validity.md': { seoTitle: 'Возможности и ограничения бенчмарка PRISM' },
  'reference/glossary.md': { seoTitle: 'Глоссарий PRISM — термины бенчмарка и оценки SMOP' },
  'task-authoring/performance.md': { slug: 'performance-profiles' },
};
// Читаем nav отдельно от конфигурации расширений с Python-тегами YAML.
const config = fs.readFileSync(path.join(REPO, 'mkdocs.yml'), 'utf8');
const nav = yaml.load(config.slice(config.indexOf('\nnav:\n'))).nav;
const PAGES = [];
for (const item of nav) {
  const [group, children] = Object.entries(item)[0];
  const entries = Array.isArray(children) ? children : [item];
  for (const entry of entries) {
    const [label, source] = Object.entries(entry)[0];
    if (source === 'index.md') continue;
    const src = path.join(docs, source);
    const dir = path.posix.dirname(source);
    const base = path.basename(source, '.md');
    let slug = base === 'index' ? dir : base;
    if (dir === 'cli' && base !== 'index') slug = 'cli-' + base;
    if (dir === 'guides' && base !== 'troubleshooting') slug = 'guide-' + base;
    if (dir === 'leaderboards' && base !== 'index') slug = 'leaderboard-' + base;
    if (dir === 'adr') slug = base === 'README' ? 'adr' : 'adr-' + base;
    const title = fs.readFileSync(src, 'utf8').match(/^# (.+)$/m)?.[1] ?? label;
    PAGES.push({ src, source, slug, title, section: 'docs', group, label,
      order: PAGES.length, ...overrides[source] });
  }
}
PAGES.push({ src: path.join(REPO, 'tasks', 'README.md'), slug: 'tasks', title: 'Банк задач', section: 'tasks' });

const version = fs.readFileSync(path.join(REPO, 'pyproject.toml'), 'utf8').match(/^version\s*=\s*"([^"]+)"/m)[1];
const releaseConfig = (file) => yaml.load(fs.readFileSync(path.join(REPO, 'releases', file), 'utf8'));
const bank = releaseConfig('config/defaults.yaml').default_release;
const rules = releaseConfig(bank + '.yaml').evaluation;
const cliVersion = `Харнесс PRISM ${version} · Основной банк ${bank}`;

function labelFor(file) {
  const dir = path.basename(path.dirname(file));
  if (dir === 'releases' || dir === 'adr') return '';
  if (dir === 'cli' || dir === 'guides' || path.basename(file) === 'getting-started.md') return cliVersion;
  if (path.basename(file) === 'scoring.md') return 'Исторический выпуск PRISM-1.0';
  if (dir === 'methodology') {
    return `${bank} · Конституция SMOP ${rules.constitution_version} · Протокол L1 ${rules.protocol_version}`;
  }
  const log = spawnSync('git', ['log', '-1', '--format=%cs', '--', path.basename(file)],
    { cwd: path.dirname(file), encoding: 'utf8' });
  return log.status === 0 && log.stdout.trim() ? 'Последний коммит страницы · ' + log.stdout.trim() : '';
}

const ADM = {
  note: 'Заметка', tip: 'Совет', info: 'Инфо', warning: 'Важно', danger: 'Осторожно',
  example: 'Пример', success: 'Готово', question: 'Вопрос', abstract: 'Кратко',
  quote: 'Цитата', bug: 'Баг', failure: 'Провал', caution: 'Осторожно',
};

function transform(src, file) {
  const lines = src.split('\n');
  const out = [];
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];

    // диаграмма Mermaid. MkDocs рисует её сам (pymdownx.superfences), Astro о mermaid не
    // знает и отдаёт блок как обычный код. Отдаём готовую разметку <pre class="mermaid">, а
    // рисует её скрипт на странице документации. Исходник экранируем: браузер вернёт его
    // обратно текстом, и <br/> внутри подписей узлов доживёт до mermaid, а не станет тегом.
    if (/^\s*```mermaid\s*$/.test(line)) {
      const body = [];
      let j = i + 1;
      for (; j < lines.length && !/^\s*```\s*$/.test(lines[j]); j++) body.push(lines[j]);
      const esc = body.join('\n')
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
      out.push('', `<pre class="mermaid">${esc}</pre>`, '');
      i = j;
      continue;
    }

    if (line === '<!-- method-demo: walkthrough -->') {
      out.push('<div data-method-demo="walkthrough"></div>');
      continue;
    }

    // снять <div ...>/</div> обёртки (MkDocs-центрирование таблиц)
    if (/^\s*<\/?div\b[^>]*>\s*$/.test(line)) continue;
    // однострочный HTML-комментарий
    if (/^\s*<!--.*-->\s*$/.test(line)) continue;
    // многострочный HTML-комментарий
    if (/^\s*<!--/.test(line) && !/-->/.test(line)) {
      while (i < lines.length && !/-->/.test(lines[i])) i++;
      continue;
    }

    // admonition: !!! type "Title"  /  ??? type "Title"  → блок-цитата
    const m = line.match(/^(\s*)(?:!!!|\?\?\?\+?)\s+([\w-]+)(?:\s+"([^"]*)")?\s*$/);
    if (m) {
      const indent = m[1].length;
      const type = m[2].toLowerCase();
      const title = m[3] || ADM[type] || (type[0].toUpperCase() + type.slice(1));
      const body = [];
      let j = i + 1;
      for (; j < lines.length; j++) {
        const l = lines[j];
        if (l.trim() === '') { body.push(''); continue; }
        if (l.length - l.trimStart().length > indent) body.push(l.slice(indent + 4));
        else break;
      }
      while (body.length && body[body.length - 1] === '') body.pop();
      out.push(`> **${title}**`, '>');
      for (const b of body) out.push(b === '' ? '>' : `> ${b}`);
      out.push('');
      i = j - 1;
      continue;
    }

    out.push(line);
  }
  // Обрабатываем ссылки и внутри примечаний после преобразования в Markdown.
  return out.join('\n').replace(/\]\(([\w./-]+?)\.md(#[^\s)]+)?\)/g, (_, p, anchor) => {
    const target = path.resolve(path.dirname(file), p + '.md');
    const known = PAGES.find((x) => x.src === target);
    // MkDocs удаляет кириллицу из якоря, Astro сохраняет её.
    if (known?.source === 'adr/0004-holdout.md' && anchor === '#prism-1') {
      anchor = '#полная-ротация-между-выпусками-prism-1';
    }
    if (known?.source === 'introduction/about.md') return `](/about/${anchor || ''})`;
    if (known) return `](/${known.section === 'tasks' ? 'tasks' : 'docs/' + known.slug}${anchor || ''})`;
    if (target === path.join(docs, 'index.md')) return '](/docs/)';
    const relative = path.relative(REPO, target).split(path.sep).join('/');
    return `](https://github.com/genlab-1c/prism/blob/main/${relative}${anchor || ''})`;
  });
}

if (new Set(PAGES.map((page) => page.slug)).size !== PAGES.length) {
  throw new Error('Повтор адреса страницы документации');
}
const expected = new Set(PAGES.map(p => p.slug + '.md'));
fs.mkdirSync(OUT, { recursive: true });
for (const p of PAGES) {
  let raw = fs.readFileSync(p.src, 'utf8');
  // срезать исходный YAML-фронтматтер (иначе утечёт в тело), вытащив из него description для SEO
  let description = '';
  const fmMatch = raw.match(/^---\n([\s\S]*?)\n---\n?/);
  if (fmMatch) {
    const d = fmMatch[1].match(/^description:\s*(.+)$/m);
    if (d) description = d[1].trim().replace(/^["']|["']$/g, '');
    raw = raw.slice(fmMatch[0].length);
  }
  // Определение проекта на главной документации совпадает с первым абзацем «О проекте».
  if (p.source === 'introduction/about.md') p.intro = raw.split(/\n\s*\n/)[1].trim();
  const label = labelFor(p.src);
  if (label && p.section === 'tasks') raw = raw.replace(/^# .+$/m, (title) => title + '\n\n<small>' + label + '</small>');
  const md = transform(raw, p.src);
  const fm = `---\ntitle: ${JSON.stringify(p.title)}\nslug: ${JSON.stringify(p.slug)}\nsection: ${JSON.stringify(p.section)}\n`
    + (p.source ? ['source', 'group', 'label', 'order'].map(key => key + ': ' + JSON.stringify(p[key]) + '\n').join('') : '')
    + (p.intro ? 'intro: ' + JSON.stringify(p.intro) + '\n' : '')
    + (label ? `docLabel: ${JSON.stringify(label)}\n` : '')
    + (p.seoTitle ? `seoTitle: ${JSON.stringify(p.seoTitle)}\n` : '')
    + (description ? `description: ${JSON.stringify(description)}\n` : '')
    + '---\n\n';
  const dest = path.join(OUT, p.slug + '.md');
  if (!fs.existsSync(dest) || fs.readFileSync(dest, 'utf8') !== fm + md) {
    fs.writeFileSync(dest, fm + md);
  }
}
for (const name of fs.readdirSync(OUT)) {
  if (name.endsWith('.md') && !expected.has(name)) fs.unlinkSync(path.join(OUT, name));
}
console.log(`✓ src/content/md — ${PAGES.length} страниц из docs/ + tasks (admonitions → цитаты)`);

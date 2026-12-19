/* ============================================================
   PRISM web — синхронизация документации из MkDocs.
   Источник правды — docs/*.md и tasks/README.md (их же рендерит MkDocs).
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
// index.md и leaderboard.md не берём: их роль на сайте играет живая главная.
const docs = path.join(REPO, 'docs');
const PAGES = [
  { src: path.join(REPO, 'docs', 'how-it-works.md'), slug: 'how-it-works', title: 'Как это работает', seoTitle: 'Методика SMOP — как PRISM оценивает код 1С', section: 'docs' },
  { src: path.join(REPO, 'docs', 'architecture.md'), slug: 'architecture', title: 'Архитектура', seoTitle: 'Архитектура PRISM — как устроен бенчмарк кода 1С', section: 'docs' },
  ...['getting-started.md', 'migration.md', 'configuration.md', 'results-format.md',
    'performance-profiles.md', ...['releases', 'methodology', 'task-authoring', 'cli', 'guides']
    .flatMap((dir) => fs.readdirSync(path.join(docs, dir)).filter((name) => name.endsWith('.md')).sort()
      .map((name) => path.join(dir, name)))].map((name) => {
    const src = path.join(docs, name);
    const base = path.basename(name, '.md');
    const dir = path.dirname(name);
    let slug = base;
    if (base === 'index') slug = dir;
    if (dir === 'cli' && base !== 'index') slug = 'cli-' + base;
    if (dir === 'guides' && base !== 'troubleshooting') slug = 'guide-' + base;
    const title = fs.readFileSync(src, 'utf8').match(/^# (.+)$/m)?.[1] ?? slug;
    return { src, slug, title, section: 'docs' };
  }),
  { src: path.join(REPO, 'docs', 'validity.md'), slug: 'validity', title: 'Честные границы', seoTitle: 'Возможности и ограничения бенчмарка PRISM', section: 'docs' },
  { src: path.join(REPO, 'docs', 'glossary.md'), slug: 'glossary', title: 'Глоссарий', seoTitle: 'Глоссарий PRISM — термины бенчмарка и оценки SMOP', section: 'docs' },
  { src: path.join(REPO, 'tasks', 'README.md'), slug: 'tasks', title: 'Банк задач', section: 'tasks' },
];

const version = fs.readFileSync(path.join(REPO, 'pyproject.toml'), 'utf8').match(/^version\s*=\s*"([^"]+)"/m)[1];
const releaseConfig = (file) => yaml.load(fs.readFileSync(path.join(REPO, 'releases', file), 'utf8'));
const bank = releaseConfig('config/defaults.yaml').default_release;
const rules = releaseConfig(bank + '.yaml').evaluation;
const cliVersion = `Харнесс PRISM ${version} · Основной банк ${bank}`;

function labelFor(file) {
  const dir = path.basename(path.dirname(file));
  if (dir === 'releases') return '';
  if (dir === 'cli' || dir === 'guides' || path.basename(file) === 'getting-started.md') return cliVersion;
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

    // ссылки на соседние .md → на маршруты сайта (/docs/<slug>), битые якоря убираем хвост .md
    out.push(line.replace(/\]\(([\w./-]+?)\.md(#[\w-]+)?\)/g, (_, p, anchor) => {
      const base = p.split('/').pop();
      const known = PAGES.find((x) => x.src === path.resolve(path.dirname(file), p + '.md'));
      if (known) return `](/${known.section === 'tasks' ? 'tasks' : 'docs/' + known.slug}${anchor || ''})`;
      if (base === 'leaderboard') return '](/)';
      const relative = path.relative(REPO, path.resolve(path.dirname(file), p + '.md')).split(path.sep).join('/');
      return `](https://github.com/genlab-1c/prism/blob/main/${relative}${anchor || ''})`;
    }));
  }
  return out.join('\n');
}

if (new Set(PAGES.map((page) => page.slug)).size !== PAGES.length) {
  throw new Error('Повтор адреса страницы документации');
}
fs.rmSync(OUT, { recursive: true, force: true });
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
  const label = labelFor(p.src);
  if (label && p.section === 'tasks') raw = raw.replace(/^# .+$/m, (title) => title + '\n\n<small>' + label + '</small>');
  const md = transform(raw, p.src);
  const fm = `---\ntitle: ${JSON.stringify(p.title)}\nslug: ${JSON.stringify(p.slug)}\nsection: ${JSON.stringify(p.section)}\n`
    + (label ? `docLabel: ${JSON.stringify(label)}\n` : '')
    + (p.seoTitle ? `seoTitle: ${JSON.stringify(p.seoTitle)}\n` : '')
    + (description ? `description: ${JSON.stringify(description)}\n` : '')
    + '---\n\n';
  fs.writeFileSync(path.join(OUT, `${p.slug}.md`), fm + md);
}
console.log(`✓ src/content/md — ${PAGES.length} страниц из docs/ + tasks (admonitions → цитаты)`);

// @ts-check
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'astro/config';
import react from '@astrojs/react';
import sitemap from '@astrojs/sitemap';

/* Таблицы из markdown (доки, методология) заворачиваем в скролл-обёртку — тот же приём,
   что TableScroll на лидерборде: на узком экране листается САМА ТАБЛИЦА, а не страница.
   Широким таблицам (3+ колонки) CSS добавит min-width, чтобы колонки не схлопывались;
   узкие («условие | балл») помещаются и так, им скролл не нужен — поэтому считаем колонки. */
function rehypeTableScroll() {
  const countCols = (table) => {
    let cols = 0;
    const findRow = (n) => {
      if (cols || !n) return;
      if (n.type === 'element' && n.tagName === 'tr') {
        cols = n.children.filter((c) => c.type === 'element' && (c.tagName === 'th' || c.tagName === 'td')).length;
        return;
      }
      (n.children || []).forEach(findRow);
    };
    findRow(table);
    return cols;
  };
  return (tree) => {
    const walk = (node) => {
      if (!Array.isArray(node.children)) return;
      node.children.forEach(walk);
      node.children = node.children.map((child) => {
        if (child.type !== 'element' || child.tagName !== 'table') return child;
        const className = ['table-scroll'];
        if (countCols(child) >= 3) className.push('table-scroll--wide');
        return { type: 'element', tagName: 'div', properties: { className }, children: [child] };
      });
    };
    walk(tree);
  };
}

// Витрина PRISM. Статика + React-островки. Бэкенд не нужен.
// site — адрес деплоя: нужен для АБСОЛЮТНЫХ ссылок canonical/OG (превью в соцсетях)
// и для sitemap. Для GitHub Pages в подпуть добавить ещё base: '/<repo>/'.
// sitemap() генерит sitemap-index.xml + sitemap-0.xml по всем собранным страницам —
// на него ссылается public/robots.txt (карта для Google/Yandex).
export default defineConfig({
  site: 'https://prism.genlab-1c.ru',
  devToolbar: { enabled: false },
  // Страница «Что умеет сейчас» слита с «Честными границами»: половина её разделов
  // дублировала архитектуру и лидерборд, а уникальное (таблица способностей и роадмап)
  // отвечает на тот же вопрос, что и границы. Старый адрес проиндексирован, поэтому
  // остаётся редиректом, а не 404.
  redirects: {
    '/docs/status': '/docs/validity',
    '/docs/status/': '/docs/validity',
  },
  integrations: [
    react(),
    sitemap({ filter: url => !new URL(url).pathname.endsWith('/docs/introduction-about/') }),
  ],
  markdown: { rehypePlugins: [rehypeTableScroll] },
  // Серверный рендер React берём из браузерной сборки, а не из Node-сборки. В Node-сборке
  // React 18.3.1 (последняя в ветке 18) ошибка в writeStringChunk: строку, не влезшую в
  // буфер на 2048 байт, он дописывает через encodeInto и отправляет буфер ЦЕЛИКОМ. Если на
  // стыке русская буква (2 байта), а места остался 1 байт, в HTML уходит нулевой байт, и
  // браузер показывает его как «�» («поиск �модели…», «ос�ей»). Браузерная сборка кодирует
  // строку целиком через TextEncoder.encode, ошибки там нет; Astro сам переключается на
  // renderToReadableStream, который в ней есть. Убрать после перехода на React 19.
  vite: {
    // При генерации типов Astro закрывает временный Vite до завершения предсборки React.
    plugins: [{
      name: 'prism-watch-docs',
      apply: 'serve',
      configureServer(server) {
        const root = fileURLToPath(new URL('../', import.meta.url));
        // Astro инвалидирует getStaticPaths при событиях Vite. Вне web/ сводки
        // нужно подключить явно. Публикация атомарно меняет сводку последней.
        const summaries = ['results/collecting/', 'results/public/'].map(dir => root + dir);
        server.watcher.add(summaries);
        let refresh;
        const docs = root + 'docs/';
        const files = ['mkdocs.yml', 'tasks/README.md', 'web/scripts/sync-docs.mjs'].map(f => root + f);
        server.watcher.add([docs, ...files]);
        let timer;
        server.watcher.on('all', (_, file) => {
          if (file.endsWith('.json') && summaries.some(dir => file.startsWith(dir))) {
            clearTimeout(refresh);
            refresh = setTimeout(() => server.ws.send({ type: 'full-reload' }), 150);
            return;
          }
          if (!files.includes(file) && !(file.startsWith(docs) && file.endsWith('.md'))) return;
          clearTimeout(timer);
          timer = setTimeout(() => {
            try {
              execFileSync(process.execPath, [root + 'web/scripts/sync-docs.mjs'], { stdio: 'inherit' });
            } catch (error) {
              server.config.logger.error(String(error));
            }
          }, 200);
        });
        server.httpServer?.once('close', () => { clearTimeout(timer); clearTimeout(refresh); });
      },
    }, {
      name: "prism-astro-sync",
      config(config) {
        if (config.optimizeDeps?.noDiscovery) config.optimizeDeps.include = [];
      },
    }],
    resolve: { alias: [{ find: /^react-dom\/server$/, replacement: fileURLToPath(new URL('./src/lib/react-dom-server.mjs', import.meta.url)) }] },
  },
});

import { parseFragment } from 'parse5';
import { documents, pages } from '../../lib/docs.js';

// Индексируем видимый текст готовых статей, включая команды и таблицы.
// Якоря берём из HTML, чтобы не воспроизводить правила генерации slug.
function sections(mod, page) {
  const items = [];
  let row;
  function start(heading, anchor) {
    row = { group: page.group, title: page.title, heading, href: page.href + anchor, text: '' };
    items.push(row);
  }
  function visit(node) {
    if (node.nodeName === '#text') row.text += node.value;
    if (['script', 'style', 'h1'].includes(node.tagName)) return;
    if (/^h[234]$/.test(node.tagName)) {
      const id = node.attrs.find(a => a.name === 'id')?.value;
      if (id) {
        start('', '#' + id);
        node.childNodes.forEach(visit);
        row.heading = row.text.trim();
        row.text = '';
        return;
      }
    }
    node.childNodes?.forEach(visit);
    if (['p', 'div', 'td', 'th', 'li', 'br', 'pre'].includes(node.tagName)) row.text += ' ';
  }
  start('', '');
  visit(parseFragment(mod.compiledContent()));
  return items.map(item => ({ ...item, text: item.text.replace(/\s+/g, ' ').trim() }));
}

export function GET() {
  const index = documents.flatMap((mod, i) => sections(mod, pages[i]));
  return new Response(JSON.stringify(index), { headers: { 'Content-Type': 'application/json' } });
}

// Метаданные страниц задаёт nav из mkdocs.yml при sync-docs.
const modules = import.meta.glob('../content/md/*.md', { eager: true });
export const documents = Object.values(modules)
  .filter(m => m.frontmatter.section === 'docs')
  .sort((a, b) => a.frontmatter.order - b.frontmatter.order);
export const pages = documents.map(({ frontmatter: page }) => ({
  ...page, href: import.meta.env.BASE_URL + 'docs/' + page.slug + '/',
}));
export const groups = [...new Set(pages.map(page => page.group))].map(name => {
  const links = pages.filter(page => page.group === name);
  return { name, id: links[0].source.split('/')[0], links };
});

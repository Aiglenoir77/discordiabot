import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';
import path from 'node:path';

const rawBase = process.env.DOCS_BASE ?? '/discordiabot';
const base = rawBase === '/' ? '/' : '/' + rawBase.replace(/^\/+|\/+$/g, '');
const basePrefix = base === '/' ? '/' : `${base}/`;

function remarkDiscordiaDocs() {
  return (tree, file) => {
    const filePath = (file.history && file.history[0]) || '';
    const norm = filePath.split(path.sep).join('/');
    const marker = '/src/content/docs/';
    const idx = norm.indexOf(marker);
    const rel = idx >= 0 ? norm.slice(idx + marker.length) : '';
    const isEn = rel.startsWith('en/');
    const langPrefix = isEn ? 'en/' : '';
    const relWithinLang = isEn ? rel.slice(3) : rel;
    const pageDir = path.posix.dirname(relWithinLang);

    function rewriteScreen(val) {
      const m = /(?:^|\/)assets\/screens\/([^?#]+)$/.exec(val);
      if (!m) return null;
      return `${basePrefix}screens/${isEn ? 'en' : 'fr'}/${m[1]}`;
    }

    function rewriteLink(val) {
      if (!val || val.startsWith('#') || val.startsWith('http://') || val.startsWith('https://') || val.startsWith('mailto:') || val.startsWith('/')) {
        return val;
      }
      const scr = rewriteScreen(val);
      if (scr) return scr;
      const hashIdx = val.indexOf('#');
      const pPart = hashIdx >= 0 ? val.slice(0, hashIdx) : val;
      const hash = hashIdx >= 0 ? val.slice(hashIdx) : '';
      let joined = path.posix.normalize(path.posix.join(pageDir === '.' ? '' : pageDir, pPart));
      if (joined.startsWith('../')) joined = joined.replace(/^(\.\.\/)+/, '');
      joined = joined.replace(/(?:^|\/)index\.mdx?$/, '').replace(/\.mdx?$/, '');
      if (joined === '.' || joined === '') {
        return `${basePrefix}${langPrefix}${hash}`;
      }
      if (!joined.endsWith('/')) joined += '/';
      return `${basePrefix}${langPrefix}${joined}${hash}`;
    }

    function walk(node) {
      if (!node || typeof node !== 'object') return;
      if (node.type === 'html' && typeof node.value === 'string') {
        node.value = node.value
          .replace(/(src)="([^"]+)"/g, (_, attr, val) => {
            const scr = rewriteScreen(val);
            return `${attr}="${scr || val}"`;
          })
          .replace(/(href)="([^"]+)"/g, (_, attr, val) => `${attr}="${rewriteLink(val)}"`);
      }
      if ((node.type === 'mdxJsxFlowElement' || node.type === 'mdxJsxTextElement') && Array.isArray(node.attributes)) {
        for (const a of node.attributes) {
          if (a.type === 'mdxJsxAttribute' && typeof a.value === 'string') {
            if (a.name === 'src') {
              const scr = rewriteScreen(a.value);
              if (scr) a.value = scr;
            } else if (a.name === 'href') {
              a.value = rewriteLink(a.value);
            }
          }
        }
      }
      if (node.type === 'image' && typeof node.url === 'string') {
        const scr = rewriteScreen(node.url);
        if (scr) node.url = scr;
      }
      if (node.type === 'link' && typeof node.url === 'string') {
        node.url = rewriteLink(node.url);
      }
      if (Array.isArray(node.children)) {
        for (const child of node.children) walk(child);
      }
    }
    walk(tree);
  };
}

export default defineConfig({
  site: 'https://aiglenoir77.github.io',
  base,
  trailingSlash: 'always',
  markdown: {
    remarkPlugins: [remarkDiscordiaDocs],
  },
  integrations: [
    starlight({
      title: 'DiscordiaBot',
      description: 'Bot communautaire Discord open source avec tableau de bord web (AGPL-3.0)',
      logo: {
        src: './src/assets/logo.svg',
        alt: 'DiscordiaBot',
      },
      favicon: '/logo.svg',
      defaultLocale: 'root',
      locales: {
        root: { label: 'Français', lang: 'fr' },
        en: { label: 'English', lang: 'en' },
      },
      social: [
        { icon: 'github', label: 'GitHub', href: 'https://github.com/Aiglenoir77/discordiabot' },
      ],
      customCss: ['./src/styles/custom.css'],
      components: {
        ThemeProvider: './src/components/ThemeProvider.astro',
        Footer: './src/components/Footer.astro',
      },
      sidebar: [
        { label: 'Accueil', translations: { en: 'Home' }, slug: 'index' },
        {
          label: 'Fonctions',
          translations: { en: 'Features' },
          items: [
            { label: 'Tous les modules', translations: { en: 'All modules' }, slug: 'modules' },
            { label: 'Modération et sécurité', translations: { en: 'Moderation and safety' }, slug: 'features/moderation' },
            { label: 'Animation', translations: { en: 'Engagement' }, slug: 'features/engagement' },
            { label: 'Contenu et annonces', translations: { en: 'Content and feeds' }, slug: 'features/content' },
            { label: 'Vocal et support', translations: { en: 'Voice and support' }, slug: 'features/voice-support' },
            { label: 'Statistiques', translations: { en: 'Statistics' }, slug: 'features/statistics' },
            { label: 'League of Legends', translations: { en: 'League of Legends' }, slug: 'features/league-of-legends' },
            { label: 'Tableau de bord', translations: { en: 'Dashboard' }, slug: 'dashboard' },
            { label: 'Commandes', translations: { en: 'Commands' }, slug: 'commands' },
          ],
        },
        {
          label: 'Installer',
          translations: { en: 'Setup' },
          items: [
            { label: 'Installation', translations: { en: 'Installation' }, slug: 'getting-started' },
            { label: 'Application Discord', translations: { en: 'Discord application' }, slug: 'discord-app' },
            { label: 'Avec Docker', translations: { en: 'With Docker' }, slug: 'docker' },
            { label: 'Configuration', translations: { en: 'Configuration' }, slug: 'configuration' },
            { label: 'HTTPS et site public', translations: { en: 'HTTPS and public site' }, slug: 'reverse-proxy' },
            { label: 'Sauvegardes et mises à jour', translations: { en: 'Backups and updates' }, slug: 'maintenance' },
            { label: 'Résoudre un problème', translations: { en: 'Troubleshooting' }, slug: 'troubleshooting' },
            { label: 'Questions fréquentes', translations: { en: 'FAQ' }, slug: 'faq' },
          ],
        },
        {
          label: 'Développer',
          translations: { en: 'Develop' },
          items: [
            { label: 'Écrire un module', translations: { en: 'Writing a module' }, slug: 'writing-a-module' },
            { label: 'Contribuer', translations: { en: 'Contributing' }, slug: 'contributing' },
          ],
        },
        { label: 'Nouveautés', translations: { en: 'Changelog' }, slug: 'changelog' },
        { label: 'Confidentialité', translations: { en: 'Privacy' }, slug: 'privacy' },
      ],
    }),
  ],
});

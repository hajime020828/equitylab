/* The part every page shares: the menu in the header and the light / dark switch.
   A page gives <header data-on="…"> with whatever is its own inside (the search box, the as-of note). */
(() => {
  for (const k of Object.keys(localStorage)) {                 // settings saved under the names of the two earlier apps
    const m = /^(stocklab-|bl\.)(.+)$/.exec(k); if (!m) continue;
    const to = 'equitylab-' + (m[1] === 'bl.' ? 'basket-' : '') + m[2];
    if (localStorage.getItem(to) == null) localStorage.setItem(to, localStorage.getItem(k));
    localStorage.removeItem(k);
  }
  const root = document.documentElement;
  root.dataset.theme = localStorage.getItem('equitylab-theme') === 'light' ? 'light' : 'dark';
  const PAGES = [['home', '/', 'Market'], ['day', '/?view=day', 'Day'], ['cal', '/?view=cal', 'Calendar'], ['screen', '/?view=screen', 'Screener'], ['factors', '/?view=factors', 'Factors'],
    ['charts', '/?view=charts', 'Charts'], ['data', '/?view=data', 'Data'], ['basket', '/basket/', 'Baskets']];
  const h = document.querySelector('header'), own = [...h.children], search = own.find(e => e.classList.contains('search'));
  h.innerHTML = '<a class="logo" href="/"><i></i>EquityLab</a>';
  if (search) h.append(search);
  for (const [id, href, name] of PAGES) {
    const a = document.createElement('a'); a.className = 'nav' + (h.dataset.on === id ? ' on' : ''); a.id = 'nav-' + id; a.href = href; a.textContent = name;
    if (id !== 'basket') a.dataset.view = id;
    h.append(a);
  }
  const sp = document.createElement('span'); sp.className = 'sp'; h.append(sp, ...own.filter(e => e !== search));
  const b = document.createElement('button'); b.id = 'theme'; b.title = 'Light / dark'; b.textContent = '◐'; h.append(b);
  b.onclick = () => {
    root.dataset.theme = root.dataset.theme === 'light' ? 'dark' : 'light';
    localStorage.setItem('equitylab-theme', root.dataset.theme);
    window.dispatchEvent(new Event('themechange'));
  };
})();

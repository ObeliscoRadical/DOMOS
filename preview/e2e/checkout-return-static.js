// Regressão do regresso do Stripe num host ESTÁTICO SEM FALLBACK (como o site Render atual, sem rewrite).
// O build do front é servido por um servidor que só devolve ficheiros existentes (e index.html em «/»): /planos, /login → 404.
// O Stripe volta para «/?checkout=success|cancel»; o router trata o resto no cliente. A query nunca é prova de pagamento.
// Uso: preview a correr em BASE (porta do build, ex.: 8012) →  BASE=http://127.0.0.1:8012 node checkout-return-static.js
const { chromium } = require('playwright');
const http = require('http'), fs = require('fs'), path = require('path');
const BASE = process.env.BASE || 'http://127.0.0.1:8001';
const SPORT = Number(process.env.STATIC_PORT || 8013);
const STATIC = `http://127.0.0.1:${SPORT}`;
const ROOT = path.resolve(__dirname, '../../frontend/build');
const MIME = { '.html': 'text/html', '.js': 'application/javascript', '.css': 'text/css', '.json': 'application/json', '.png': 'image/png', '.jpg': 'image/jpeg', '.ico': 'image/x-icon', '.svg': 'image/svg+xml' };
let fails = 0; const ok = (n, c, x = '') => { if (!c) fails++; console.log(`${c ? 'PASS' : 'FAIL'} ${n}${x ? ' — ' + x : ''}`); };
const A = async (method, p, body, token) => { const r = await fetch(BASE + '/api' + p, { method, headers: { ...(body ? { 'Content-Type': 'application/json' } : {}), ...(token ? { Authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined }); let b = null; try { b = await r.json(); } catch {} return { s: r.status, b }; };

const server = http.createServer((req, res) => {          // SEM fallback: só ficheiros que existem
  let p = decodeURIComponent(req.url.split('?')[0]); if (p === '/') p = '/index.html';
  const f = path.join(ROOT, p);
  if (!f.startsWith(ROOT) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) { res.writeHead(404); return res.end('Not Found'); }
  res.writeHead(200, { 'Content-Type': MIME[path.extname(f)] || 'application/octet-stream' }); fs.createReadStream(f).pipe(res);
});

(async () => {
  await new Promise((r) => server.listen(SPORT, '127.0.0.1', r));
  try {
    // 0. o host estático é mesmo «sem fallback»
    const st = async (p) => (await fetch(STATIC + p)).status;
    ok('host estático: / → 200', (await st('/')) === 200);
    for (const p of ['/planos', '/login', '/orcamentos', '/planos?checkout=success']) ok(`host estático: ${p} → 404 (sem rewrite)`, (await st(p)) === 404);

    const browser = await chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    await ctx.route(`${BASE}/api/**`, async (route) => {     // a API está noutra origem: CORS só para o teste
      const h = { 'access-control-allow-origin': STATIC, 'access-control-allow-credentials': 'true', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*' };
      if (route.request().method() === 'OPTIONS') return route.fulfill({ status: 204, headers: h });
      const r = await route.fetch(); await route.fulfill({ response: r, headers: { ...r.headers(), ...h } });
    });
    const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
    const path_ = () => { const u = new URL(page.url()); return u.pathname + u.search; };
    const vis = (id) => page.isVisible(`[data-testid="${id}"]`).catch(() => false);
    const email = `ret-${Date.now()}@example.test`;

    // 1. cadastro dentro do host estático (a navegação é toda do lado do cliente)
    await page.goto(STATIC + '/'); await page.waitForURL(/\/login/);
    ok('«/» sem sessão → /login (cliente, sem pedir /login ao servidor)', path_() === '/login');
    await page.click('[data-testid=auth-tab-register]');
    await page.fill('[data-testid=register-name-input]', 'Responsável Fictício'); await page.fill('[data-testid=register-company-name-input]', 'Empresa Retorno QA');
    await page.fill('[data-testid=register-email-input]', email); await page.fill('[data-testid=register-password-input]', 'segredo123');
    await page.click('[data-testid=register-submit-button]'); await page.waitForURL(/\/planos/); await page.waitForSelector('[data-testid=planos-page]');
    ok('cadastro → /planos por navegação interna', /^\/planos/.test(path_()));
    const login = (await A('POST', '/auth/login', { email, password: 'segredo123' })).b; const T = login.access_token;
    const sub = async () => (await A('GET', '/billing/subscription', null, T)).b;

    // 2. compra do Start aberta (checkout falso no servidor do preview); URLs de retorno vêm do servidor
    await page.click('[data-testid=request-start]'); await page.waitForURL(/__preview__\/checkout\//, { timeout: 15000 });
    const sid = (page.url().match(/checkout\/([^/?#]+)/) || [])[1];
    const html = await (await fetch(`${BASE}/__preview__/checkout/${sid}`)).text();
    ok('cancel_url enviado ao Stripe é a RAIZ (/?checkout=cancel)', /href="[^"]*\/\?checkout=cancel"/.test(html));

    // 3. «success» SEM pagamento: a query não é prova
    await page.goto(STATIC + '/?checkout=success'); await page.waitForURL(/\/planos\?checkout=success/); await page.waitForSelector('[data-testid=planos-page]');
    ok('/?checkout=success → /planos?checkout=success (router, sem 404)', path_() === '/planos?checkout=success');
    await page.waitForTimeout(4500);
    ok('sem pagamento confirmado pelo servidor: nada ativado, sem «plano atual»', (await sub()).subscription.activated === false && !(await vis('current-start')));

    // 4. «cancel»: o regresso fecha a compra em aberto (via servidor) e volta a poder comprar
    await page.goto(STATIC + '/?checkout=cancel'); await page.waitForURL(/\/planos\?checkout=cancel/); await page.waitForSelector('[data-testid=planos-page]');
    await page.waitForSelector('[data-testid=request-start]', { timeout: 15000 });
    ok('/?checkout=cancel → /planos?checkout=cancel e a reserva é libertada pelo servidor', (await sub()).pending_checkouts.length === 0 && await vis('request-start'));

    // 5. pagamento real (simulado) → regresso em «/» → plano ativado pelo webhook, confirmado pelo servidor
    await page.click('[data-testid=request-start]'); await page.waitForURL(/__preview__\/checkout\//, { timeout: 15000 });
    const sid2 = (page.url().match(/checkout\/([^/?#]+)/) || [])[1];
    const paid = await (await fetch(`${BASE}/__preview__/checkout/${sid2}/pay`, { method: 'POST' })).json();
    ok('success_url enviado ao Stripe é a RAIZ (/?checkout=success)', new URL(paid.redirect).pathname === '/' && new URL(paid.redirect).search === '?checkout=success', paid.redirect.replace(BASE, ''));
    await page.goto(STATIC + new URL(paid.redirect).pathname + new URL(paid.redirect).search);
    await page.waitForURL(/\/planos\?checkout=success/); await page.waitForSelector('[data-testid=current-start]', { timeout: 20000 });
    ok('pago + webhook: «plano atual» aparece e o servidor confirma', (await sub()).subscription.activated === true);

    // 6. sessão expirada no regresso: passa pelo login e volta ao destino (sem tratar a query como prova)
    await page.evaluate(() => sessionStorage.clear()); await ctx.clearCookies();   // sessão expirada de verdade (token + cookie)
    await page.goto(STATIC + '/?checkout=success'); await page.waitForURL(/\/login/);
    ok('regresso sem sessão → /login', path_() === '/login');
    await page.fill('[data-testid=login-email-input]', email); await page.fill('[data-testid=login-password-input]', 'segredo123'); await page.click('[data-testid=login-submit-button]');
    await page.waitForURL(/\/planos\?checkout=success/, { timeout: 15000 }); await page.waitForSelector('[data-testid=planos-page]');
    ok('após o login volta a /planos?checkout=success', path_() === '/planos?checkout=success');
    await page.evaluate(() => sessionStorage.clear()); await ctx.clearCookies();   // sessão expirada de verdade (token + cookie)
    await page.goto(STATIC + '/?checkout=cancel'); await page.waitForURL(/\/login/);
    await page.fill('[data-testid=login-email-input]', email); await page.fill('[data-testid=login-password-input]', 'segredo123'); await page.click('[data-testid=login-submit-button]');
    await page.waitForURL(/\/planos\?checkout=cancel/, { timeout: 15000 });
    ok('cancel com sessão expirada: login → /planos?checkout=cancel', path_() === '/planos?checkout=cancel');
    await page.evaluate(() => sessionStorage.clear()); await ctx.clearCookies();   // sessão expirada de verdade (token + cookie)
    await page.goto(STATIC + '/'); await page.waitForURL(/\/login/);
    await page.fill('[data-testid=login-email-input]', email); await page.fill('[data-testid=login-password-input]', 'segredo123'); await page.click('[data-testid=login-submit-button]');
    await page.waitForSelector('[data-testid=dashboard-page], [data-testid=nav-planos]', { timeout: 15000 });
    ok('login normal NÃO herda o destino do Stripe (usa a raiz)', path_() === '/');

    // 7. valores desconhecidos nunca são tratados como regresso; /planos continua na navegação interna
    await page.goto(STATIC + '/?checkout=hack'); await page.waitForSelector('[data-testid=nav-planos]');
    ok('/?checkout=hack → raiz normal (sem /planos)', path_() === '/?checkout=hack' || path_() === '/');
    await page.click('[data-testid=nav-planos]'); await page.waitForSelector('[data-testid=planos-page]');
    ok('navegação interna para /planos continua a funcionar', path_() === '/planos');
    ok('pedido direto a /planos no host estático continua 404 (precisa de rewrite; ver ROLLOUT_PAGAMENTOS.md)', (await st('/planos')) === 404);
    ok('sem erros de página', errs.length === 0, errs.slice(0, 2).join(' | '));
    await browser.close();
  } finally { server.close(); }
  console.log(fails ? `\n${fails} FALHA(S)` : '\nTudo OK'); process.exit(fails ? 1 : 0);
})();

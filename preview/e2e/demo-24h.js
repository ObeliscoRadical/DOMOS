// Demonstração de 24 h na prévia local (dados fictícios, sem serviços externos). Uso: BASE=http://127.0.0.1:8012 node demo-24h.js
const { chromium } = require('playwright');
const BASE = process.env.BASE || 'http://127.0.0.1:8001';
let fails = 0; const ok = (n, c, x = '') => { if (!c) fails++; console.log(`${c ? 'PASS' : 'FAIL'} ${n}${x ? ' — ' + x : ''}`); };
const H = () => ({ 'x-forwarded-for': `10.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}` });
const A = async (m, p, b, t) => { const r = await fetch(BASE + '/api' + p, { method: m, headers: { 'Content-Type': 'application/json', ...H(), ...(t ? { Authorization: 'Bearer ' + t } : {}) }, body: b ? JSON.stringify(b) : undefined }); let j = null; try { j = await r.json(); } catch {} return { s: r.status, b: j }; };
const clock = (s) => fetch(`${BASE}/__preview__/demo-clock?seconds=${s}`, { method: 'POST' });
(async () => {
  const browser = await chromium.launch();
  const sa = await (await browser.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  await sa.goto(BASE + '/login'); await sa.fill('[data-testid=login-email-input]', 'owner@example.test'); await sa.fill('[data-testid=login-password-input]', 'preview-owner-pass-123');
  await sa.click('[data-testid=login-submit-button]'); await sa.waitForURL(/superadmin/);
  await sa.click('[data-testid=tab-demos]'); await sa.waitForSelector('[data-testid=create-demo-button]');
  await sa.click('[data-testid=create-demo-button]'); await sa.waitForSelector('[data-testid=demo-credentials-dialog]');
  const email = (await sa.textContent('[data-testid="demo-cred-E-mail"]')).trim(), pass = (await sa.textContent('[data-testid="demo-cred-Palavra-passe"]')).trim();
  ok('painel Super Admin: demonstração criada, credenciais mostradas', /@demo\.domus\.invalid$/.test(email) && pass.length >= 20, email);
  await sa.click('text=Já guardei');
  ok('lista mostra a demonstração ativa (sem palavra-passe)', (await sa.textContent('[data-testid=demos-table]')).includes('ativa') && !(await sa.content()).includes(pass));
  await sa.screenshot({ path: process.env.SHOTS ? `${process.env.SHOTS}/demo-painel.png` : '/tmp/demo-painel.png' }).catch(() => {});

  // primeiro acesso da demonstração (contexto limpo = outro utilizador)
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } }); const dp = await ctx.newPage();
  await dp.goto(BASE + '/login'); await dp.fill('[data-testid=login-email-input]', email); await dp.fill('[data-testid=login-password-input]', pass);
  await dp.click('[data-testid=login-submit-button]'); await dp.waitForSelector('[data-testid=demo-banner]', { timeout: 20000 });
  ok('demonstração entra no Domus com o aviso de prazo e sem passar por compra', await dp.isVisible('[data-testid=demo-banner]') && !/planos/.test(dp.url()), dp.url().replace(BASE, ''));
  await dp.screenshot({ path: process.env.SHOTS ? `${process.env.SHOTS}/demo-dashboard.png` : '/tmp/demo-dashboard.png' }).catch(() => {});
  const tok = (await A('POST', '/auth/login', { email, password: pass })).b;
  ok('sem papel global: não é Super Admin e /superadmin é recusado', tok.is_superadmin === false && (await A('GET', '/superadmin/companies', null, tok.access_token)).s === 403);
  ok('plano Complete (8 módulos de IA) sem compra', (await A('GET', '/billing/entitlements', null, tok.access_token)).b.ai_modules_allowed.length === 8);
  ok('compra/cobrança recusadas', [403, 503].includes((await A('POST', '/billing/create-checkout-session', { plan_id: 'start' }, tok.access_token)).s));
  const ai = await A('POST', '/price-lookup', { item_name: 'Cabo 3x2.5' }, tok.access_token);
  ok('IA real não prometida na demonstração (503 claro)', ai.s === 503, String(ai.b && ai.b.detail).slice(0, 60));

  // fim das 24 h: relógio da prévia avança 24 h
  await clock(24 * 3600 + 5);
  ok('após 24 h: o token existente é recusado (401)', (await A('GET', '/auth/me', null, tok.access_token)).s === 401);
  ok('após 24 h: novo login recusado', (await A('POST', '/auth/login', { email, password: pass })).s === 401);
  await dp.goto(BASE + '/'); await dp.waitForURL(/login/, { timeout: 20000 });
  ok('no navegador a sessão da demonstração volta ao login', /login/.test(dp.url()));
  const sw = await (await fetch(BASE + '/__preview__/demo-sweep', { method: 'POST' })).json();
  ok('o varrimento elimina a demonstração', sw.purged >= 1);
  await clock(0);
  const list = (await A('GET', '/superadmin/demos', null, (await A('POST', '/auth/login', { email: 'owner@example.test', password: 'preview-owner-pass-123' })).b.access_token)).b.demos;
  ok('lista: estado «eliminada»', list.some((d) => d.status === 'purged'));
  await browser.close();
  console.log(fails ? `\n${fails} FALHA(S)` : '\nTudo OK'); process.exit(fails ? 1 : 0);
})();

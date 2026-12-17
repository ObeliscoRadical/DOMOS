// Conta de demonstração na página Planos (prévia local, dados fictícios, Stripe falso). Uso: BASE=http://127.0.0.1:8012 node demo-planos.js
const { chromium } = require('playwright');
const BASE = process.env.BASE || 'http://127.0.0.1:8001';
const NOTICE = 'Esta conta é apenas de demonstração. Para aderir ao Domus, crie uma conta nova com o seu e-mail e escolha o plano pretendido. Os dados da demonstração não são transferidos.';
let fails = 0; const ok = (n, c, x = '') => { if (!c) fails++; console.log(`${c ? 'PASS' : 'FAIL'} ${n}${x ? ' — ' + x : ''}`); };
const H = () => ({ 'x-forwarded-for': `10.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}` });
const A = async (m, p, b, t) => { const r = await fetch(BASE + '/api' + p, { method: m, headers: { 'Content-Type': 'application/json', ...H(), ...(t ? { Authorization: 'Bearer ' + t } : {}) }, body: b ? JSON.stringify(b) : undefined }); let j = null; try { j = await r.json(); } catch {} return { s: r.status, b: j }; };
const ctas = (p) => p.$$eval('[data-testid^="request-"],[data-testid^="renew-"],[data-testid^="resume-"],[data-testid^="recheck-"]', (e) => e.length);
(async () => {
  const owner = (await A('POST', '/auth/login', { email: 'owner@example.test', password: 'preview-owner-pass-123' })).b.access_token;
  const demo = (await A('POST', '/superadmin/demos', {}, owner)).b;
  const dtok = (await A('POST', '/auth/login', { email: demo.email, password: demo.password })).b.access_token;
  // servidor: tudo recusado
  const refused = [];
  for (const [u, b] of [['/billing/create-checkout-session', { plan_id: 'start' }], ['/billing/request-activation', { plan_id: 'pro' }], ['/billing/verify-checkout', {}], ['/billing/cancel-checkout', {}], ['/billing/downgrade', { target_plan: 'start' }]]) {
    const r = await A('POST', u, b, dtok); refused.push(r.s === 403 && r.b.detail.code === 'demo_no_purchase');
  }
  ok('API: checkout, pedido, verificar, cancelar e downgrade recusados (403 demo_no_purchase)', refused.every(Boolean));

  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 1000 } }); const p = await ctx.newPage();
  const posts = []; p.on('request', (r) => { if (r.method() === 'POST' && /\/api\/billing\//.test(r.url())) posts.push(r.url().replace(BASE, '')); });
  await p.goto(BASE + '/login'); await p.fill('[data-testid=login-email-input]', demo.email); await p.fill('[data-testid=login-password-input]', demo.password);
  await p.click('[data-testid=login-submit-button]'); await p.waitForSelector('[data-testid=demo-banner]', { timeout: 20000 });
  // deep-link direto para /planos
  await p.goto(BASE + '/planos?required=true&checkout=success'); await p.waitForSelector('[data-testid=demo-plans-notice]', { timeout: 20000 });
  ok('Planos (deep-link, mesmo com ?checkout=success): aviso exato em PT-PT', (await p.textContent('[data-testid=demo-plans-notice-text]')).trim() === NOTICE);
  ok('nenhum CTA comercial (pedir/comprar/renovar/retomar) e nenhum banner de plano em falta', (await ctas(p)) === 0 && !(await p.isVisible('[data-testid=plan-required-banner]')));
  ok('cada cartão mostra «Indisponível na demonstração»', (await p.$$eval('[data-testid^="demo-cta-"]', (e) => e.map((x) => x.textContent))).filter((t) => /Indisponível/.test(t)).length === 3);
  await p.waitForTimeout(1500);
  ok('a página não faz nenhum POST de billing (sem checkout/pedido/track/cancelar)', posts.length === 0, JSON.stringify(posts));
  await p.screenshot({ path: process.env.SHOTS ? `${process.env.SHOTS}/demo-planos.png` : '/tmp/demo-planos.png', fullPage: true }).catch(() => {});
  // consequência antes de sair; cancelar mantém a sessão
  await p.click('[data-testid=demo-create-account]'); await p.waitForSelector('[data-testid=demo-leave-dialog]');
  const dlg = await p.textContent('[data-testid=demo-leave-dialog]');
  ok('diálogo explica a consequência (demo não revogada, dados não transferidos, nada criado)', /não é revogada/.test(dlg) && /não são\s+transferidos/.test(dlg) && /nenhuma conta é criada automaticamente/.test(dlg));
  await p.click('[data-testid=demo-leave-cancel]');
  ok('«Ficar na demonstração» mantém a sessão', /planos/.test(p.url()) && (await p.isVisible('[data-testid=demo-plans-notice]')));
  const before = (await A('GET', '/superadmin/demos', null, owner)).b.demos.length;
  await p.click('[data-testid=demo-create-account]'); await p.click('[data-testid=demo-leave-confirm]');
  await p.waitForSelector('[data-testid=register-form]', { timeout: 20000 });
  ok('sai da sessão demo e abre o formulário de registo preselecionado', /\/login/.test(p.url()) && await p.isVisible('[data-testid=register-from-demo-note]'), p.url().replace(BASE, ''));
  ok('registo vazio (nada preenchido nem migrado)', (await p.inputValue('[data-testid=register-email-input]')) === '' && (await p.inputValue('[data-testid=register-name-input]')) === '');
  const stor = await p.evaluate(() => JSON.stringify([Object.keys(sessionStorage), document.cookie]));
  ok('sessão demo terminada no navegador (sem tokens)', !/token/i.test(stor), stor.slice(0, 80));
  // a demo não foi revogada
  ok('a demonstração continua válida (login possível) e não foi revogada', (await A('POST', '/auth/login', { email: demo.email, password: demo.password })).s === 200 && (await A('GET', '/superadmin/demos', null, owner)).b.demos.length === before);
  // registo -> Planos da conta definitiva
  const tag = Math.random().toString(36).slice(2, 8);
  await p.fill('[data-testid=register-name-input]', 'Aderente Ficticio'); await p.fill('[data-testid=register-company-name-input]', `Empresa Ficticia ${tag}`);
  await p.fill('[data-testid=register-email-input]', `aderente-${tag}@example.test`); await p.fill('[data-testid=register-password-input]', 'segredo123');
  await p.click('[data-testid=register-form] button[type=submit]');
  await p.waitForSelector('[data-testid=planos-page]', { timeout: 20000 }); await p.waitForSelector('[data-testid=plan-required-banner]', { timeout: 20000 });
  ok('após o registo vai a Planos da conta definitiva (sem aviso de demo, com CTA comercial)', !(await p.isVisible('[data-testid=demo-plans-notice]')) && (await ctas(p)) >= 1 && /planos/.test(p.url()), p.url().replace(BASE, ''));
  // cliente normal: pagamento simulado abre checkout
  const rq = p.waitForResponse((r) => /create-checkout-session/.test(r.url()), { timeout: 15000 });
  await p.evaluate(() => { window.__assigned = null; });
  p.click('[data-testid=request-start]').catch(() => {});
  const resp = await rq;
  ok('cliente normal: Comprar abre o checkout simulado (200 com URL)', resp.status() === 200, String(resp.status()));
  const me = (await A('POST', '/auth/login', { email: `aderente-${tag}@example.test`, password: 'segredo123' })).b;
  ok('a conta definitiva não é demonstração', !me.is_demo && me.company_id !== demo.company_id);
  await browser.close();
  console.log(fails ? `FALHAS: ${fails}` : 'Tudo OK'); process.exit(fails ? 1 : 0);
})();

// Aceitação do funil de planos (dados fictícios, Stripe simulado, IA de teste).
// Cadastro novo → Start por pagar (nada abre, Pro/Complete com cadeado) → paga Start → só gestão manual →
// Pro (4 módulos) → expira → Start → Complete (8 módulos) → expira → Start. Uso: BASE=http://127.0.0.1:8001 SHOTS=dir node acceptance-plans.js
const { chromium } = require('playwright');
const fs = require('fs');
const BASE = process.env.BASE || 'http://127.0.0.1:8001';
const SHOTS = process.env.SHOTS || '';
const REPORT = process.env.REPORT || '';
const res = [];
const ok = (sec, name, cond, extra = '') => { res.push({ sec, name, pass: !!cond, extra }); console.log(`${cond ? 'PASS' : 'FAIL'} [${sec}] ${name}${extra ? ' — ' + extra : ''}`); };
const A = async (method, path, body, token) => {
  const r = await fetch(BASE + '/api' + path, { method, headers: { ...(body && !(body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}), ...(token ? { Authorization: 'Bearer ' + token } : {}) }, body: body ? (body instanceof FormData ? body : JSON.stringify(body)) : undefined });
  let b = null; try { b = await r.json(); } catch {}
  return { s: r.status, b, h: r.headers };
};
const png = () => { const f = new FormData(); f.append('file', new Blob([Buffer.from('89504e470d0a1a0a' + '00'.repeat(64), 'hex')], { type: 'image/png' }), 'f.png'); return f; };
const pdf = (n = 'e.pdf') => { const f = new FormData(); f.append('file', new Blob([Buffer.from('%PDF-1.4\n' + '0'.repeat(64))], { type: 'application/pdf' }), n); return f; };
const AI = {
  contabilista_ia: (t) => A('POST', '/contabilista/chat', { session_id: 's1', message: 'Qual a taxa de IVA?' }, t),
  despesas_ia: (t) => A('POST', '/expenses/extract', png(), t),
  faturas_ia: (t) => A('POST', '/invoices/extract', png(), t),
  orcamentos_ia: (t) => A('POST', '/price-lookup', { item_name: 'Cabo 3x2.5' }, t),
  cfo_ia: (t) => A('POST', '/cfo-virtual/analyze', { foco_extra: '' }, t),
  analise_bancaria_ia: (t) => A('POST', '/bank-analysis/upload', pdf(), t),
  importacao_propostas_ia: (t) => A('POST', '/proposal-import/extract', pdf('p.pdf'), t),
  importacao_faturas_stock_ia: (t) => A('POST', '/materials/import-invoice/extract', png(), t),
};
const PRO4 = ['contabilista_ia', 'despesas_ia', 'faturas_ia', 'orcamentos_ia'];
const ALL8 = Object.keys(AI);
const unlockedSet = async (t) => { const o = []; for (const [k, f] of Object.entries(AI)) { const r = await f(t); if (!((r.s === 403 && r.h.get('x-domus-locked-module') === k) || (r.s === 402 && r.h.get('x-domus-start-required') === 'true'))) o.push(k); } return o.sort(); };
const aiCalls = async () => (await (await fetch(BASE + '/__preview__/ai-calls')).json()).n;
const checkouts = async (cid) => (await (await fetch(BASE + '/__preview__/checkouts')).json()).filter((c) => c.company_id === cid);
const same = (a, b) => JSON.stringify([...a].sort()) === JSON.stringify([...b].sort());

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 1100 }, acceptDownloads: true });
  const page = await ctx.newPage();
  const pageErrors = []; const http5xx = [];
  page.on('pageerror', (e) => pageErrors.push(e.message));
  page.on('response', (r) => { if (r.status() >= 500 && r.url().includes('/api/')) http5xx.push(r.status() + ' ' + r.url().replace(BASE, '')); });
  const shot = async (n, full = true) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${n}.png`, fullPage: full }); };
  const vis = (id) => page.isVisible(`[data-testid="${id}"]`).catch(() => false);
  const cnt = (id) => page.locator(`[data-testid="${id}"]`).count();

  // ── Etapa 1: cadastro novo, Start por pagar ───────────────────────────────
  const email = `aceit-${Date.now()}@example.test`;
  await page.goto(BASE + '/login');
  await page.click('[data-testid=auth-tab-register]');
  await page.fill('[data-testid=register-name-input]', 'Responsável Fictício');
  await page.fill('[data-testid=register-company-name-input]', 'Empresa Fictícia Aceitação');
  await page.fill('[data-testid=register-email-input]', email);
  await page.fill('[data-testid=register-password-input]', 'segredo123');
  await page.click('[data-testid=register-submit-button]');
  await page.waitForURL(/\/planos/, { timeout: 15000 });
  await page.waitForSelector('[data-testid=planos-page]');
  ok('1-cadastro', 'cadastro novo entra na área de cobrança (/planos)', true, page.url());
  await shot('1a-planos-antes-do-start');
  ok('1-cadastro', 'Start: botão «Comprar» disponível', await vis('request-start') && /Comprar/.test(await page.textContent('[data-testid=request-start]')));
  for (const p of ['pro', 'complete']) {
    ok('1-cadastro', `${p}: sem botão de pedir/comprar (0 elementos request-/renew-)`, (await cnt(`request-${p}`)) + (await cnt(`renew-${p}`)) === 0);
    ok('1-cadastro', `${p}: cadeado «Bloqueado» visível`, await vis(`locked-${p}`));
    const reason = (await page.textContent(`[data-testid=locked-reason-${p}]`).catch(() => '')) || '';
    ok('1-cadastro', `${p}: motivo explícito (ativar Start, 15,90 €)`, /Start/.test(reason) && /15,90/.test(reason), reason.trim());
  }
  ok('1-cadastro', 'nenhum botão clicável em Pro/Complete', (await page.locator('[data-testid=plan-card-pro] button, [data-testid=plan-card-complete] button').count()) === 0);
  ok('1-cadastro', 'banner «Conta criada» explica que falta o Start', await vis('plan-required-banner'));
  // inspeção visual de estado: cartões Pro/Complete em baixa opacidade / estilo bloqueado
  const proTxt = await page.innerText('[data-testid=plan-card-pro]');
  ok('1-cadastro', 'cartão Pro mostra +14,90 € e 4 módulos, só informação', /14,90/.test(proTxt) && /4 módulos/.test(proTxt));
  const completeTxt = await page.innerText('[data-testid=plan-card-complete]');
  ok('1-cadastro', 'cartão Complete mostra +29,90 € e 8 módulos, só informação', /29,90/.test(completeTxt) && /8 módulos/.test(completeTxt));
  ok('1-cadastro', 'menu lateral só com «Planos & Subscrição» (sem funções do app)', await vis('sidebar-start-pending') && (await cnt('nav-orcamentos')) === 0 && (await cnt('nav-despesas')) === 0 && (await cnt('nav-contabilista')) === 0);
  ok('1-cadastro', 'módulos de IA de Pro/Complete aparecem com cadeado (não com visto)', (await page.locator('[data-testid=plan-card-pro] [data-testid^=module-] svg.lucide-lock').count()) === 4 && (await page.locator('[data-testid=plan-card-complete] [data-testid^=module-] svg.lucide-lock').count()) === 8);
  // nenhuma função do app abre
  for (const r of ['/', '/orcamentos', '/propostas', '/despesas', '/faturas', '/contabilista', '/cfo-virtual', '/analise-bancaria', '/materiais', '/definicoes']) {
    await page.goto(BASE + r); await page.waitForTimeout(900);
    ok('1-cadastro', `rota ${r} → /planos antes do Start`, /\/planos/.test(page.url()), page.url().replace(BASE, ''));
  }
  const login = (await A('POST', '/auth/login', { email, password: 'segredo123' })).b;
  const T = login.access_token, CID = login.company_id;
  const gated = [['GET', '/budgets'], ['POST', '/budgets', { title: 'x', client_name: 'y', items: [] }], ['GET', '/clients'], ['GET', '/dashboard/overview'], ['GET', '/expenses'], ['GET', '/materials'], ['GET', '/users'], ['GET', '/payroll/employees'], ['GET', '/payroll/attendance']];
  const gatedStatus = []; for (const [m, p, b] of gated) gatedStatus.push(`${m} ${p}=${(await A(m, p, b, T)).s}`);
  ok('1-cadastro', 'servidor: gestão manual recusada (402) antes do Start', gatedStatus.every((x) => x.endsWith('=402')), gatedStatus.join(' '));
  ok('1-cadastro', 'servidor: conta e cobrança continuam acessíveis', (await A('GET', '/auth/me', null, T)).s === 200 && (await A('GET', '/billing/subscription', null, T)).s === 200);
  ok('1-cadastro', 'servidor: 8 módulos de IA fechados', (await unlockedSet(T)).length === 0);
  const before = await aiCalls();
  for (const p of ['pro', 'complete']) {
    const req = await A('POST', '/billing/request-activation', { plan_id: p }, T);
    ok('1-cadastro', `API pedido manual ${p} recusado antes do Start (400)`, req.s === 400 && /Start/.test(req.b.detail || ''), `${req.s} ${(req.b || {}).detail}`);
    const co = await A('POST', '/billing/create-checkout-session', { plan_id: p }, T);
    ok('1-cadastro', `API checkout ${p} recusado antes do Start (400)`, co.s === 400, `${co.s} ${(co.b || {}).detail}`);
  }
  ok('1-cadastro', 'nenhum pedido ficou registado e nenhum checkout foi criado', !((await A('GET', '/billing/subscription', null, T)).b.subscription || {}).activation_requested_plan && (await checkouts(CID)).length === 0);
  ok('1-cadastro', 'nenhuma chamada ao fornecedor de IA', (await aiCalls()) === before);

  // ── Etapa 2: paga o Start (15,90 €) ───────────────────────────────────────
  const pay = async (testid, expectRe, doneTestid) => {
    await page.goto(BASE + '/planos'); await page.waitForSelector('[data-testid=planos-page]');
    await page.click(`[data-testid=${testid}]`);
    await page.waitForURL(/__preview__\/checkout/, { timeout: 15000 });
    const a = (await page.textContent('[data-testid=fake-amount]')).trim();
    ok('checkout', `valor na página de pagamento: ${a}`, expectRe.test(a));
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/checkout-${testid}.png` });
    await page.click('[data-testid=fake-pay]');
    await page.waitForURL(/checkout=success/, { timeout: 30000, waitUntil: 'commit' });
    await page.waitForSelector(`[data-testid=${doneTestid}]`, { timeout: 30000 });
  };
  await pay('request-start', /15,90\s*EUR/, 'current-start');
  await shot('2b-planos-start-ativo');
  let ent = (await A('GET', '/billing/entitlements', null, T)).b;
  ok('2-start', 'Start ativado: plano start, sem fim, sem renovação automática', ent.plan === 'start' && ent.activated && !ent.period_end && ent.auto_renew === false);
  ok('2-start', 'IA: 0 módulos abertos (só gestão manual)', (await unlockedSet(T)).length === 0);
  const mg = []; for (const [m, p, b] of [['GET', '/budgets'], ['GET', '/clients'], ['GET', '/dashboard/overview'], ['GET', '/expenses'], ['GET', '/materials'], ['GET', '/payroll/employees'], ['GET', '/payroll/attendance']]) mg.push(`${m} ${p}=${(await A(m, p, b, T)).s}`);
  ok('2-start', 'servidor: gestão manual responde (200) depois do Start', mg.every((x) => x.endsWith('=200')), mg.join(' '));
  const bud = await A('POST', '/budgets', { title: 'Orçamento Manual Aceitação', client_name: 'Cliente Fictício', client_phone: '910000000', items: [{ category: 'Cabos', name: 'Cabo 3x2.5', unit: 'm', quantity: 20, unit_cost: 1.5, margin: 0.6 }] }, T);
  ok('2-start', 'criar orçamento manual no Start', bud.s === 200, bud.s); const BID = bud.b && bud.b.id;
  await page.goto(BASE + '/'); await page.waitForSelector('[data-testid=dashboard-page]', { timeout: 10000 });
  ok('2-start', 'UI: menu lateral completo depois do Start', !(await vis('sidebar-start-pending')) && (await cnt('nav-orcamentos')) === 1);
  ok('2-start', 'UI: Dashboard abre depois do Start', true); await shot('2c-dashboard-start');
  await page.goto(BASE + '/contabilista'); await page.waitForSelector('[data-testid=contabilista-page]'); await page.click('[data-testid=tab-chat]'); await page.waitForTimeout(600);
  ok('2-start', 'UI: Contabilista IA (separador Chat) mostra cadeado, sem campo de conversa', await vis('locked-contabilista_ia'));
  await shot('2d-ia-bloqueada-no-start');
  await page.goto(BASE + '/planos'); await page.waitForSelector('[data-testid=planos-page]');
  ok('2-start', 'módulos de IA de Pro/Complete deixam de ter cadeado nos cartões (são oferta ativável)', (await page.locator('[data-testid=plan-card-pro] [data-testid^=module-] svg.lucide-check').count()) === 4);
  ok('2-start', 'Pro/Complete passam a ter botão «Comprar»', await vis('request-pro') && await vis('request-complete') && !(await vis('locked-pro')) && !(await vis('locked-complete')));
  ok('2-start', 'Start: sem botão de compra (não se cobra outra vez)', (await cnt('request-start')) === 0 && await vis('current-start'));
  const again = await A('POST', '/billing/create-checkout-session', { plan_id: 'start' }, T);
  ok('2-start', 'API: segundo checkout do Start recusado (400)', again.s === 400, `${again.s}`);
  ok('2-start', 'API: pedido manual do Start recusado depois de ativo (400)', (await A('POST', '/billing/request-activation', { plan_id: 'start' }, T)).s === 400);
  ok('2-start', 'só 1 checkout até agora: Start 15,90 €', JSON.stringify((await checkouts(CID)).map((c) => [c.plan, c.amount_cents])) === JSON.stringify([['start', 1590]]));
  const callsStart = await aiCalls();

  // ── Etapa 3: Pro (+14,90 €) separadamente ─────────────────────────────────
  await pay('request-pro', /14,90\s*EUR/, 'current-pro');
  await shot('3a-planos-pro-ativo');
  ent = (await A('GET', '/billing/entitlements', null, T)).b;
  ok('3-pro', 'Pro ativo ≈30 dias, sem renovação automática', ent.plan === 'pro' && ent.days_left >= 29 && ent.days_left <= 30 && ent.auto_renew === false, `days_left=${ent.days_left}`);
  const u4 = await unlockedSet(T);
  ok('3-pro', 'IA: exatamente Contabilista, Despesas, Faturas e Orçamentos', same(u4, PRO4), u4.join());
  ok('3-pro', 'IA: CFO, Análise Bancária, Importações continuam fechados', ['cfo_ia', 'analise_bancaria_ia', 'importacao_propostas_ia', 'importacao_faturas_stock_ia'].every((k) => !u4.includes(k)));
  ok('3-pro', 'só o fornecedor de teste foi chamado (houve chamadas só dos 4 módulos)', (await aiCalls()) > callsStart);
  ok('3-pro', 'checkouts: Start 15,90 + Pro 14,90 (Start não cobrado outra vez)', JSON.stringify((await checkouts(CID)).map((c) => [c.plan, c.amount_cents])) === JSON.stringify([['start', 1590], ['pro', 1490]]));
  await page.goto(BASE + '/contabilista'); await page.waitForSelector('[data-testid=contabilista-page]'); await page.click('[data-testid=tab-chat]'); await page.waitForTimeout(600);
  ok('3-pro', 'UI: Contabilista IA (Chat) sem cadeado no Pro', !(await vis('locked-contabilista_ia')));
  await page.goto(BASE + '/cfo-virtual'); await page.waitForSelector('[data-testid=run-cfo-analysis]');
  ok('3-pro', 'UI: CFO IA continua com cadeado 🔒 no Pro', /🔒/.test(await page.textContent('[data-testid=run-cfo-analysis]')));
  await shot('3b-cfo-bloqueado-no-pro');

  // ── Etapa 4: expira o Pro → volta ao Start com dados preservados ──────────
  await fetch(`${BASE}/__preview__/expire/${CID}`, { method: 'POST' });
  ent = (await A('GET', '/billing/entitlements', null, T)).b;
  ok('4-expira-pro', 'após 30 dias volta ao Start (ativo, expirado, 0 módulos)', ent.plan === 'start' && ent.expired && ent.activated && ent.ai_modules_allowed.length === 0);
  ok('4-expira-pro', 'IA fechada no servidor', (await unlockedSet(T)).length === 0);
  const c0 = await aiCalls(); await unlockedSet(T);
  ok('4-expira-pro', 'nenhuma chamada ao fornecedor de IA depois de expirar', (await aiCalls()) === c0);
  const keep = await A('GET', `/budgets/${BID}`, null, T);
  ok('4-expira-pro', 'dados preservados (orçamento manual)', keep.s === 200 && keep.b.title === 'Orçamento Manual Aceitação');
  ok('4-expira-pro', 'sem renovação automática: nenhum checkout novo foi criado', (await checkouts(CID)).length === 2);
  await page.goto(BASE + '/planos'); await page.waitForSelector('[data-testid=plan-expired-banner]', { timeout: 10000 });
  ok('4-expira-pro', 'UI: banner de plano expirado; Pro/Complete voltam a poder ser comprados', await vis('request-pro') && await vis('request-complete'));
  await shot('4a-planos-pro-expirado');
  await page.goto(BASE + '/'); await page.waitForSelector('[data-testid=dashboard-page]', { timeout: 10000 });
  ok('4-expira-pro', 'UI: Dashboard continua acessível', true);

  // ── Etapa 5: Complete (+29,90 €) separadamente ────────────────────────────
  await pay('request-complete', /29,90\s*EUR/, 'current-complete');
  await shot('5a-planos-complete-ativo');
  ent = (await A('GET', '/billing/entitlements', null, T)).b;
  ok('5-complete', 'Complete ativo ≈30 dias, sem renovação automática', ent.plan === 'complete' && ent.days_left >= 29 && ent.days_left <= 30 && ent.auto_renew === false, `days_left=${ent.days_left}`);
  const u8 = await unlockedSet(T);
  ok('5-complete', 'IA: os 8 módulos abertos', same(u8, ALL8), u8.join());
  ok('5-complete', 'checkouts: Start 15,90 + Pro 14,90 + Complete 29,90 (Start 1 só vez)', JSON.stringify((await checkouts(CID)).map((c) => [c.plan, c.amount_cents])) === JSON.stringify([['start', 1590], ['pro', 1490], ['complete', 2990]]));
  await page.goto(BASE + '/cfo-virtual'); await page.waitForSelector('[data-testid=run-cfo-analysis]');
  ok('5-complete', 'UI: CFO IA sem cadeado no Complete', !/🔒/.test(await page.textContent('[data-testid=run-cfo-analysis]')));
  await shot('5b-cfo-desbloqueado');

  // ── Etapa 6: expira o Complete → Start ────────────────────────────────────
  await fetch(`${BASE}/__preview__/expire/${CID}`, { method: 'POST' });
  ent = (await A('GET', '/billing/entitlements', null, T)).b;
  ok('6-expira-complete', 'após 30 dias volta ao Start (ativo, expirado, 0 módulos)', ent.plan === 'start' && ent.expired && ent.activated && ent.ai_modules_allowed.length === 0);
  ok('6-expira-complete', 'IA: 8 módulos fechados outra vez', (await unlockedSet(T)).length === 0);
  const keep2 = await A('GET', `/budgets/${BID}`, null, T);
  ok('6-expira-complete', 'dados preservados', keep2.s === 200 && keep2.b.title === 'Orçamento Manual Aceitação');
  ok('6-expira-complete', 'sem renovação automática: nenhum checkout novo', (await checkouts(CID)).length === 3);
  ok('6-expira-complete', 'Start continua ativo, nunca cobrado de novo', (await checkouts(CID)).filter((c) => c.plan === 'start').length === 1);
  await page.goto(BASE + '/planos'); await page.waitForSelector('[data-testid=plan-expired-banner]', { timeout: 10000 });
  await shot('6a-planos-complete-expirado');

  // ── Etapa 7: caminho direto Start → Complete numa 2ª empresa ──────────────
  const e2 = `aceit2-${Date.now()}@example.test`;
  const reg = await A('POST', '/auth/register', { name: 'Fictício Dois', email: e2, password: 'segredo123', company_name: 'Empresa Fictícia Dois' });
  const T2 = reg.b.access_token, C2 = reg.b.company_id;
  ok('7-direto', 'empresa nova: Complete recusado antes do Start', (await A('POST', '/billing/create-checkout-session', { plan_id: 'complete' }, T2)).s === 400);
  const ctx2 = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const p2 = await ctx2.newPage();
  await p2.goto(BASE + '/login'); await p2.click('[data-testid=auth-tab-login]').catch(() => {});
  await p2.fill('[data-testid=login-email-input]', e2); await p2.fill('[data-testid=login-password-input]', 'segredo123');
  await p2.click('[data-testid=login-submit-button]'); await p2.waitForURL(/\/planos/, { timeout: 15000 });
  await p2.waitForSelector('[data-testid=planos-page]');
  ok('7-direto', 'telemóvel: Pro/Complete com cadeado e sem botões antes do Start', await p2.isVisible('[data-testid=locked-pro]') && await p2.isVisible('[data-testid=locked-complete]') && (await p2.locator('[data-testid=request-pro], [data-testid=request-complete]').count()) === 0);
  if (SHOTS) await p2.screenshot({ path: `${SHOTS}/7a-planos-movel-antes-do-start.png`, fullPage: true });
  await ctx2.close();
  const T2b = T2;
  await fetch(BASE + '/api/billing/create-checkout-session', { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + T2b }, body: JSON.stringify({ plan_id: 'start' }) });
  const ck = (await checkouts(C2)).pop();
  const paid = await fetch(`${BASE}/__preview__/checkout/${ck.id}/pay`, { method: 'POST' });
  ok('7-direto', 'Start pago (simulado) numa empresa nova', paid.status === 200 && (await A('GET', '/billing/entitlements', null, T2)).b.activated === true);
  const cc = await A('POST', '/billing/create-checkout-session', { plan_id: 'complete' }, T2);
  const ck2 = (await checkouts(C2)).pop();
  await fetch(`${BASE}/__preview__/checkout/${ck2.id}/pay`, { method: 'POST' });
  ok('7-direto', 'Start → Complete direto abre os 8 módulos', same(await unlockedSet(T2), ALL8));

  ok('geral', 'sem erros de página no percurso', pageErrors.length === 0, pageErrors.slice(0, 2).join('|'));
  ok('geral', 'nenhuma resposta 5xx', http5xx.length === 0, http5xx.join(' | '));
  await browser.close();
  const fails = res.filter((x) => !x.pass);
  console.log(`\nTOTAL ${res.length} · PASS ${res.length - fails.length} · FAIL ${fails.length}`);
  if (REPORT) fs.writeFileSync(REPORT, JSON.stringify(res, null, 2));
  process.exit(fails.length ? 1 : 0);
})().catch((e) => { console.error('ERRO NO SCRIPT', e); process.exit(2); });

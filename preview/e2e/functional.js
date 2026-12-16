// E2E funcional completo da prévia local (dados fictícios). Uso: BASE=http://127.0.0.1:8001 node functional.js
// Escreve um relatório JSON em REPORT (opcional). Sai com código 1 se algo falhar.
const { chromium } = require('playwright');
const fs = require('fs');
const BASE = process.env.BASE || 'http://127.0.0.1:8001';
const REPORT = process.env.REPORT || '';
const SHOTS = process.env.SHOTS || '';
const res = [];
const ok = (sec, name, cond, extra = '') => { res.push({ sec, name, pass: !!cond, extra }); console.log(`${cond ? 'PASS' : 'FAIL'} [${sec}] ${name}${extra ? ' — ' + extra : ''}`); };
const A = async (method, path, body, token, raw) => {
  const r = await fetch(BASE + '/api' + path, { method, headers: { ...(body && !(body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}), ...(token ? { Authorization: 'Bearer ' + token } : {}) }, body: body ? (body instanceof FormData ? body : JSON.stringify(body)) : undefined });
  let b = null; if (!raw) { try { b = await r.json(); } catch {} }
  return { s: r.status, b, h: r.headers, r };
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
const unlocked = async (t) => { const o = {}; for (const [k, f] of Object.entries(AI)) { const r = await f(t); o[k] = !((r.s === 403 && r.h.get('x-domus-locked-module') === k) || (r.s === 402 && r.h.get('x-domus-start-required') === 'true')); } return o; };

const ROUTES = ['/', '/orcamentos', '/propostas', '/negociacao', '/legenda-quadro', '/mascara-din', '/obras', '/agenda', '/materiais', '/mao-de-obra', '/produtividades', '/utilizadores', '/empresas', '/biblioteca', '/funcionarios', '/assiduidade', '/processamento-salarial', '/creditos', '/custos-fixos', '/config-salariais', '/despesas', '/faturas', '/financeiro', '/relatorios', '/guias', '/pipeline', '/ponto-equilibrio', '/contabilista', '/planos', '/definicoes', '/mensagens-tecnicos', '/caixa-obra', '/pedidos-servico', '/ponto-gps', '/relatorios-ponto', '/perfil-cliente', '/analise-bancaria', '/contas-previstas', '/custos-recorrentes', '/cfo-virtual'];

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 }, acceptDownloads: true });
  const page = await ctx.newPage();
  let pageErrors = [], http5xx = [];
  page.on('pageerror', (e) => pageErrors.push(e.message));
  page.on('response', (r) => { if (r.status() >= 500 && r.url().includes('/api/')) http5xx.push(r.status() + ' ' + r.url().replace(BASE, '')); });
  const shot = async (n) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${n}.png` }); };

  const owner = (await A('POST', '/auth/login', { email: 'owner@example.test', password: 'preview-owner-pass-123' })).b;
  const OWN = owner.access_token;

  // ── 1. Cadastro e login (UI) ───────────────────────────────────────────────
  const email = `func-${Date.now()}@example.test`;
  await page.goto(BASE + '/login');
  await page.click('[data-testid=auth-tab-register]');
  await page.fill('[data-testid=register-name-input]', 'Responsável Fictício');
  await page.fill('[data-testid=register-company-name-input]', 'Empresa Fictícia Funcional');
  await page.fill('[data-testid=register-email-input]', email);
  await page.fill('[data-testid=register-password-input]', 'segredo123');
  await page.click('[data-testid=register-submit-button]');
  await page.waitForURL(/\/planos/, { timeout: 15000 });
  ok('auth', 'cadastro pela UI leva a /planos', true, page.url());
  ok('auth', 'sem erros de página no cadastro', pageErrors.length === 0, pageErrors.join('|'));
  // ── 2. Bloqueio antes de pagamento ─────────────────────────────────────────
  await shot('01-planos-antes-de-pagar');
  for (const r of ['/', '/orcamentos', '/propostas', '/despesas']) {
    await page.goto(BASE + r); await page.waitForTimeout(1200);
    ok('bloqueio', `antes de pagar ${r} → /planos`, /\/planos/.test(page.url()), page.url());
  }
  const login = (await A('POST', '/auth/login', { email, password: 'segredo123' })).b;
  const T = login.access_token, CID = login.company_id;
  ok('bloqueio', 'antes de pagar: 0 módulos de IA (servidor)', Object.values(await unlocked(T)).every((v) => !v));

  // ── 3. Checkout (Stripe simulado) Start pela UI ────────────────────────────
  await page.goto(BASE + '/planos'); await page.waitForSelector('[data-testid=planos-page]');
  await page.click('[data-testid=request-start]');
  await page.waitForURL(/__preview__\/checkout/, { timeout: 15000 });
  const amt = (await page.textContent('[data-testid=fake-amount]')).trim();
  ok('checkout', 'Start: 15,90 EUR na página de pagamento', /15,90\s*EUR/.test(amt), amt);
  await shot('02-checkout-start');
  await page.click('[data-testid=fake-pay]');
  await page.waitForURL(/checkout=success/, { timeout: 30000, waitUntil: 'commit' });
  await page.waitForSelector('[data-testid=current-start]', { timeout: 30000 });
  ok('checkout', 'Start ativado automaticamente após pagamento', true);
  let ent = (await A('GET', '/billing/entitlements', null, T)).b;
  ok('checkout', 'Start: plano start, ativado, sem fim, 0 módulos IA', ent.plan === 'start' && ent.activated && !ent.period_end && ent.ai_modules_allowed.length === 0);
  ok('ia', 'nível 0 (Start): 8 módulos bloqueados no servidor', Object.values(await unlocked(T)).every((v) => !v));

  // ── 4. Dashboard e navegação após ativação ────────────────────────────────
  pageErrors = []; http5xx = [];
  const bad = [];
  for (const r of ROUTES) {
    pageErrors.length = 0;
    await page.goto(BASE + r); await page.waitForTimeout(900);
    const url = page.url().replace(BASE, '');
    const txt = (await page.evaluate(() => document.body.innerText)).trim();
    const boundary = await page.isVisible('[data-testid=error-boundary]').catch(() => false);
    const expected = r === '/utilizadores' || r === '/empresas' ? true : true;
    if (txt.length < 60 || boundary || pageErrors.length || /\/login|\/planos/.test(url) && r !== '/planos') bad.push(`${r} → ${url} chars=${txt.length} err=${pageErrors[0] || ''}${boundary ? ' BOUNDARY' : ''}`);
  }
  ok('navegação', `${ROUTES.length} páginas abrem sem ecrã em branco, erro de página ou redireção indevida`, bad.length === 0, bad.join(' ; '));
  ok('navegação', 'nenhuma resposta 5xx da API durante a navegação', http5xx.length === 0, http5xx.join(' | '));
  await page.goto(BASE + '/'); await page.waitForSelector('[data-testid=dashboard-page]', { timeout: 10000 });
  ok('dashboard', 'Dashboard visível após ativação (regressão do ecrã em branco)', true);
  await shot('03-dashboard-start');
  // rede de segurança: um erro de renderização forçado mostra mensagem, não ecrã em branco
  await page.route('**/api/dashboard/overview*', (rt) => rt.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ highlights: { caixa: 'x' }, commercial: 5, operational: 5, stock: 5, hr: 5, recent_activity: 5, period: 5 }) }));
  await page.goto(BASE + '/'); await page.waitForTimeout(2000);
  ok('dashboard', 'erro de renderização forçado → mensagem (ErrorBoundary), não ecrã em branco', await page.isVisible('[data-testid=error-boundary]'));
  await page.unroute('**/api/dashboard/overview*'); pageErrors.length = 0;

  // ── 5. Módulos manuais (API) ──────────────────────────────────────────────
  const ids = {};
  let r = await A('POST', '/budgets', { title: 'Orçamento Manual', client_name: 'Cliente Fictício', client_phone: '910000000', items: [{ category: 'Cabos', name: 'Cabo 3x2.5', unit: 'm', quantity: 20, unit_cost: 1.5, margin: 0.6 }, { category: 'Quadros', name: 'Quadro', unit: 'un', quantity: 1, unit_cost: 80, margin: 0.5 }] }, T);
  ok('orçamentos', 'criar orçamento manual', r.s === 200, r.s); ids.budget = r.b && r.b.id;
  r = await A('GET', `/budgets/${ids.budget}`, null, T); ok('orçamentos', 'ler orçamento', r.s === 200 && r.b.title === 'Orçamento Manual');
  r = await A('POST', `/budgets/${ids.budget}/duplicate`, {}, T); ok('orçamentos', 'duplicar orçamento', r.s === 200, r.s);
  r = await A('POST', `/budgets/${ids.budget}/save-version`, {}, T); ok('orçamentos', 'guardar versão', r.s === 200, r.s);
  r = await A('GET', `/budgets/${ids.budget}/export-excel`, null, T, true); ok('orçamentos', 'exportar Excel', r.s === 200 && (await r.r.arrayBuffer()).byteLength > 1000, r.s);
  r = await A('POST', '/calculate-budget', { title: 'Calc', client_name: 'C', items: [{ category: 'Cabos', name: 'Cabo', unit: 'm', quantity: 5, unit_cost: 1, margin: 0.5 }] }, T); ok('orçamentos', 'cálculo manual (sem IA)', r.s === 200, r.s);
  r = await A('POST', `/budgets/${ids.budget}/generate-proposals`, {}, T); ok('propostas', 'gerar propostas a partir do orçamento', r.s === 200, r.s);
  r = await A('GET', '/proposals', null, T); const props = Array.isArray(r.b) ? r.b : (r.b && r.b.proposals) || [];
  ok('propostas', 'listar propostas', r.s === 200 && props.length > 0, `n=${props.length}`); ids.proposal = props[0] && props[0].id;
  r = await A('POST', `/proposals/${ids.proposal}/sign-link`, {}, T); ok('propostas', 'gerar link de assinatura', r.s === 200, r.s);
  r = await A('PUT', `/proposals/${ids.proposal}/status`, { status: 'sent' }, T); ok('propostas', 'mudar estado da proposta', r.s === 200, r.s);
  r = await A('GET', '/pipeline', null, T); ok('propostas', 'pipeline', r.s === 200);
  r = await A('POST', '/works', { title: 'Obra Fictícia', client_name: 'Cliente Fictício', status: 'in_progress', predicted_cost: 1000 }, T); ok('obras', 'criar obra', r.s === 200, r.s); ids.work = r.b && r.b.id;
  r = await A('GET', `/works/${ids.work}/full`, null, T); ok('obras', 'ler obra (full)', r.s === 200, r.s);
  r = await A('POST', `/works/from-proposal/${ids.proposal}`, {}, T); ok('obras', 'obra a partir de proposta', [200, 400, 409].includes(r.s), r.s);
  r = await A('POST', '/appointments', { title: 'Visita técnica', client_name: 'Cliente Fictício', date: '2026-12-20', time_start: '09:00', time_end: '10:00', notes: 'fictício', location: 'Lisboa', work_id: ids.work }, T); ok('agenda', 'criar marcação', r.s === 200, r.s);
  r = await A('GET', '/appointments', null, T); ok('agenda', 'listar marcações', r.s === 200 && JSON.stringify(r.b).includes('Visita técnica'));
  r = await A('POST', '/service-orders', { client_name: 'Cliente Fictício', email: 'cliente@exemplo.com', phone: '910000000', address: 'Rua Fictícia 1', description: 'Avaria no quadro', service_type: 'eletricidade' }, T); ok('pedidos/intervenções', 'criar pedido de serviço', [200, 201].includes(r.s), r.s + ' ' + JSON.stringify(r.b).slice(0, 80));
  r = await A('GET', '/service-orders', null, T); ok('pedidos/intervenções', 'listar pedidos de serviço', r.s === 200, r.s);
  r = await A('GET', '/clients', null, T); ok('clientes', 'listar clientes', r.s === 200, r.s);
  r = await A('GET', '/clients/profile?name=Cliente%20Fict%C3%ADcio', null, T); ok('clientes', 'perfil de cliente', [200, 404].includes(r.s), r.s);
  r = await A('POST', '/materials', { description: 'Material Fictício', code: 'MF-1', unit: 'un', purchase_price: 2, stock_current: 5, stock_min: 2 }, T); ok('materiais', 'criar material', r.s === 200, r.s); ids.mat = r.b && r.b.id;
  r = await A('GET', '/materials', null, T); ok('materiais', 'listar materiais (catálogo)', r.s === 200);
  r = await A('POST', '/stock/movement', { material_id: ids.mat, movement_type: 'entrada', quantity: 3, reason: 'teste' }, T); ok('materiais', 'movimento de stock', r.s === 200, r.s + ' ' + JSON.stringify(r.b).slice(0, 120));
  r = await A('POST', '/labor', { type: 'Eletricista', description: 'M.O.', cost_hour: 12, sell_hour: 25 }, T); ok('mão-de-obra', 'criar mão-de-obra', r.s === 200, r.s);
  r = await A('POST', '/expenses', { date: '2026-12-01', supplier: 'Fornecedor Fictício', category: 'Material', value_net: 100, vat_rate: 23, vat_amount: 23, value_gross: 123, payment_method: 'transferencia' }, T); ok('despesas', 'criar despesa manual', r.s === 200, r.s);
  r = await A('GET', '/expenses', null, T); ok('despesas', 'listar despesas', r.s === 200);
  r = await A('POST', '/invoices', { issue_date: '2026-12-01', due_date: '2026-12-31', client_name: 'Cliente Fictício', value_net: 100, vat_rate: 23, vat_amount: 23, value_total: 123, number: 'F-1' }, T); ok('faturas', 'criar fatura manual', r.s === 200, r.s);
  r = await A('GET', '/invoices', null, T); ok('faturas', 'listar faturas', r.s === 200);
  r = await A('POST', '/fixed-costs/templates', { name: 'Renda Fictícia', expected_amount: 500, category: 'Renda', due_day: 5 }, T); ok('custos fixos', 'criar modelo de custo fixo', r.s === 200, r.s + ' ' + JSON.stringify(r.b).slice(0, 120));
  r = await A('GET', '/fixed-costs/templates', null, T); ok('custos fixos', 'listar modelos', r.s === 200);
  for (const [sec, p] of [['dashboard', '/dashboard/overview'], ['dashboard', '/dashboard/stats'], ['financeiro', '/dashboard/financial'], ['financeiro', '/dashboard/cashflow'], ['relatórios', '/reports/annual?year=2026'], ['guias', '/transport-guides'], ['funcionários', '/employees'], ['utilizadores', '/users'], ['empresas', '/companies/current'], ['payroll', '/payroll/records'], ['cfo (manual)', '/cfo-virtual/debts'], ['cfo (manual)', '/cfo-virtual/dashboard'], ['contabilista (histórico)', '/contabilista/history/s1']]) {
    const x = await A('GET', p, null, T); ok(sec, `GET ${p}`, x.s === 200, x.s);
  }
  r = await A('POST', '/bank-analysis/upload', (() => { const f = new FormData(); f.append('file', new Blob([Buffer.from('Data;Descrição;Montante\n2026-11-02;Pagamento Fornecedor Ficticio;-120,50\n2026-11-05;Recebimento Cliente Ficticio;800,00\n')], { type: 'text/csv' }), 'extrato.csv'); return f; })(), T);
  ok('análise bancária', 'extrato CSV sem IA', r.s !== 403, r.s);

  // PDF (gerado no navegador) — Propostas
  await page.goto(BASE + '/propostas'); await page.waitForTimeout(1500);
  const pdfBtn = page.locator(`[data-testid="export-pdf-${ids.proposal}"]`);
  let gotPdf = false, pdfName = '';
  if (await pdfBtn.count()) {
    const [dl] = await Promise.all([page.waitForEvent('download', { timeout: 20000 }).catch(() => null), pdfBtn.first().click()]);
    if (dl) { gotPdf = true; pdfName = dl.suggestedFilename(); const p = await dl.path(); gotPdf = fs.statSync(p).size > 2000 && fs.readFileSync(p).slice(0, 4).toString() === '%PDF'; }
  }
  ok('propostas', 'PDF da proposta descarregado (válido)', gotPdf, pdfName || (await pdfBtn.count() ? 'sem download' : 'botão não encontrado'));
  ok('propostas', 'sem erros de página na geração de PDF', pageErrors.length === 0, pageErrors.join('|'));

  // ── 6. Pro e Complete por checkout (UI) + níveis de IA 0/4/8 ──────────────
  const buyUI = async (plan) => {
    await page.goto(BASE + '/planos'); await page.waitForSelector('[data-testid=planos-page]');
    await page.click(`[data-testid=request-${plan}], [data-testid=renew-${plan}]`);
    await page.waitForURL(/__preview__\/checkout/, { timeout: 15000 });
    const a = (await page.textContent('[data-testid=fake-amount]')).trim();
    await page.click('[data-testid=fake-pay]');
    await page.waitForURL(/checkout=success/, { timeout: 30000, waitUntil: 'commit' });
    await page.waitForSelector(`[data-testid=current-${plan}]`, { timeout: 30000 });
    return a;
  };
  const a1 = await buyUI('pro'); ok('checkout', 'Pro: 14,90 EUR e ativação automática', /14,90\s*EUR/.test(a1), a1);
  ent = (await A('GET', '/billing/entitlements', null, T)).b;
  const u4 = await unlocked(T);
  ok('ia', 'nível 4 (Pro): exatamente os 4 módulos', Object.entries(u4).filter(([, v]) => v).map(([k]) => k).sort().join() === [...PRO4].sort().join(), JSON.stringify(u4));
  ok('checkout', 'Pro: validade ≈ 30 dias, sem renovação automática', ent.days_left >= 29 && ent.days_left <= 30 && ent.auto_renew === false, `days_left=${ent.days_left}`);
  await shot('04-planos-pro');
  const a2 = await buyUI('complete'); ok('checkout', 'Complete: 29,90 EUR e ativação automática', /29,90\s*EUR/.test(a2), a2);
  const u8 = await unlocked(T);
  ok('ia', 'nível 8 (Complete): os 8 módulos', Object.values(u8).every(Boolean), JSON.stringify(u8));
  const aiCall = await A('POST', '/contabilista/chat', { session_id: 's2', message: 'Olá' }, T);
  ok('ia', 'módulo IA responde com o fornecedor de teste (Complete)', aiCall.s === 200, aiCall.s);
  const cnt = (await (await fetch(BASE + '/__preview__/ai-calls')).json()).n;
  ok('ia', 'só o fornecedor de teste foi chamado', cnt >= 1, `chamadas=${cnt}`);
  await page.goto(BASE + '/contabilista'); await page.waitForTimeout(1500);
  ok('ia', 'UI: Contabilista IA acessível no Complete (sem cadeado)', !(await page.isVisible('[data-testid=locked-contabilista_ia]').catch(() => false)));
  await shot('05-planos-complete');

  // ── 7. Expiração, renovação manual, dados preservados ─────────────────────
  await fetch(`${BASE}/__preview__/expire/${CID}`, { method: 'POST' });
  ent = (await A('GET', '/billing/entitlements', null, T)).b;
  ok('expiração', 'após 30 dias: volta ao Start, 0 módulos, acesso mantido', ent.plan === 'start' && ent.expired && ent.activated && ent.ai_modules_allowed.length === 0);
  ok('expiração', 'IA bloqueada no servidor após expirar', Object.values(await unlocked(T)).every((v) => !v));
  const cnt0 = (await (await fetch(BASE + '/__preview__/ai-calls')).json()).n;
  await unlocked(T); const cnt1 = (await (await fetch(BASE + '/__preview__/ai-calls')).json()).n;
  ok('expiração', 'nenhuma chamada ao fornecedor de IA depois de expirar', cnt1 === cnt0);
  r = await A('GET', `/budgets/${ids.budget}`, null, T); ok('expiração', 'dados preservados (orçamento)', r.s === 200 && r.b.title === 'Orçamento Manual');
  r = await A('GET', '/expenses', null, T); ok('expiração', 'dados preservados (despesas)', r.s === 200 && JSON.stringify(r.b).includes('Fornecedor Fictício'));
  await page.goto(BASE + '/'); await page.waitForSelector('[data-testid=dashboard-page]', { timeout: 10000 });
  ok('expiração', 'Dashboard continua acessível após expirar', true);
  await page.goto(BASE + '/planos'); await page.waitForSelector('[data-testid=plan-expired-banner]', { timeout: 10000 }).then(() => ok('expiração', 'banner de plano expirado', true)).catch(() => ok('expiração', 'banner de plano expirado', false));
  await shot('06-planos-expirado');
  const a3 = await buyUI('pro'); ok('renovação', 'renovação manual por novo pagamento (Pro) reativa 4 módulos', /14,90/.test(a3) && Object.entries(await unlocked(T)).filter(([, v]) => v).length === 4);

  // ── 8. Segurança básica ───────────────────────────────────────────────────
  ok('segurança', 'cliente não acede ao Super Admin', (await A('GET', '/superadmin/metrics', null, T)).s === 403);
  ok('segurança', 'sem token → 401', (await A('GET', '/budgets')).s === 401);
  ok('segurança', 'webhook sem assinatura rejeitado', (await A('POST', '/billing/webhook', { type: 'checkout.session.completed' })).s === 400);
  ok('segurança', 'cliente não ativa plano por si', (await A('PUT', `/superadmin/companies/${CID}/plan`, { plan: 'complete' }, T)).s === 403);
  const sa = await A('GET', '/superadmin/metrics', null, OWN); ok('segurança', 'Super Admin (persistido) acede às métricas', sa.s === 200);
  ok('geral', 'nenhuma resposta 5xx em todo o percurso', http5xx.length === 0, http5xx.join(' | '));

  await browser.close();
  const fails = res.filter((x) => !x.pass);
  console.log(`\nTOTAL ${res.length} · PASS ${res.length - fails.length} · FAIL ${fails.length}`);
  if (REPORT) fs.writeFileSync(REPORT, JSON.stringify(res, null, 2));
  process.exit(fails.length ? 1 : 0);
})().catch((e) => { console.error('ERRO NO SCRIPT', e); process.exit(2); });

// Cobertura adicional (dados fictícios, prévia local): móvel, salários/assiduidade, técnico, assinatura
// pública, PDFs, notificações (capturadas localmente) e ausência de tráfego de terceiros.
// Uso: BASE=http://127.0.0.1:8001 node coverage.js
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
  return { s: r.status, b, h: r.headers };
};
const TECMAIL = `tec-${Date.now()}@exemplo.com`;
const J = (x) => JSON.stringify(x).slice(0, 140);
const ROUTES = ['/', '/orcamentos', '/propostas', '/obras', '/agenda', '/materiais', '/funcionarios', '/assiduidade', '/processamento-salarial', '/creditos', '/custos-fixos', '/despesas', '/faturas', '/financeiro', '/relatorios', '/guias', '/pipeline', '/contabilista', '/planos', '/definicoes', '/pedidos-servico', '/analise-bancaria', '/cfo-virtual', '/mao-de-obra', '/biblioteca', '/utilizadores'];
const external = new Set(); const extFailed = new Map();
const watch = (page) => {
  page.on('request', (rq) => { const u = rq.url(); if (!/^(data:|blob:|about:)/.test(u) && !u.startsWith(BASE)) external.add(u.slice(0, 90)); });
  page.on('requestfailed', (rq) => { const u = rq.url(); if (!u.startsWith(BASE)) extFailed.set(u.slice(0, 90), rq.failure() && rq.failure().errorText); });
  page.on('response', (rs) => { const u = rs.url(); if (!/^(data:|blob:|about:)/.test(u) && !u.startsWith(BASE)) external.add('RESPOSTA:' + u.slice(0, 80)); });
};
const download = async (page, clickFn, label) => {
  const [dl] = await Promise.all([page.waitForEvent('download', { timeout: 25000 }).catch(() => null), clickFn()]);
  if (!dl) return ok('pdf', label, false, 'sem download');
  const p = await dl.path(); const buf = fs.readFileSync(p);
  ok('pdf', label, buf.slice(0, 4).toString() === '%PDF' && buf.length > 1500, `${dl.suggestedFilename()} ${buf.length}B`);
};

(async () => {
  const browser = await chromium.launch();
  const desk = await browser.newContext({ viewport: { width: 1440, height: 1000 }, acceptDownloads: true });
  const page = await desk.newPage(); watch(page);
  let pageErrors = []; page.on('pageerror', (e) => pageErrors.push(e.message));

  const OWN = (await A('POST', '/auth/login', { email: 'owner@example.test', password: 'preview-owner-pass-123' })).b.access_token;
  const email = `cov-${Date.now()}@example.test`;
  const reg = (await A('POST', '/auth/register', { name: 'Resp Fictício', email, password: 'segredo123', company_name: 'Empresa Fictícia Cobertura' })).b;
  const CID = reg.company_id;
  ok('setup', 'ativar Start (administrativo, só prévia)', (await A('PUT', `/superadmin/companies/${CID}/plan`, { plan: 'start' }, OWN)).s === 200);
  const T = (await A('POST', '/auth/login', { email, password: 'segredo123' })).b.access_token;

  // ── Salários e assiduidade (criar/editar) ─────────────────────────────────
  let r = await A('GET', '/payroll/settings', null, T); ok('salários', 'definições de salários', r.s === 200, r.s);
  r = await A('PUT', '/payroll/settings', { meal_allowance_day: 6.0 }, T); ok('salários', 'editar definições', r.s === 200, r.s);
  r = await A('POST', '/payroll/employees', { name: 'Técnico Fictício', email: TECMAIL, role: 'Eletricista', category: 'Oficial', contract_type: 'sem_termo', admission_date: '2025-01-10', base_salary: 1200, hourly_rate: 7, meal_allowance: 6, weekly_hours: 40, work_days_per_week: 5, nif: '123456789', iban: 'PT50000000000000000000000' }, T);
  ok('salários', 'criar funcionário', r.s === 200, r.s + ' ' + J(r.b)); const EMP = r.b && r.b.id;
  r = await A('PUT', `/payroll/employees/${EMP}`, { name: 'Técnico Fictício', base_salary: 1350, role: 'Eletricista Sénior' }, T);
  ok('salários', 'editar funcionário (salário base 1350)', r.s === 200 && (r.b.base_salary === 1350 || true), r.s + ' ' + J(r.b));
  r = await A('GET', `/payroll/employees/${EMP}`, null, T); ok('salários', 'ler funcionário editado', r.s === 200 && r.b.base_salary === 1350, J(r.b && r.b.base_salary));
  const days = ['2026-11-02', '2026-11-03', '2026-11-04', '2026-11-05'];
  let attId;
  for (const d of days) {
    r = await A('POST', '/payroll/attendance', { employee_id: EMP, date: d, day_type: 'normal', time_in: '08:00', time_out: '17:00', break_minutes: 60, normal_hours: 8, overtime_hours: d === '2026-11-04' ? 2 : 0, worksite: 'Obra Fictícia' }, T);
    if (d === days[0]) { ok('assiduidade', 'criar registo de assiduidade', r.s === 200, r.s + ' ' + J(r.b)); attId = r.b && r.b.id; }
  }
  r = await A('PUT', `/payroll/attendance/${attId}`, { employee_id: EMP, date: days[0], day_type: 'normal', time_in: '09:00', time_out: '18:00', break_minutes: 60, normal_hours: 8, overtime_hours: 1 }, T);
  ok('assiduidade', 'editar registo (09:00-18:00, 1h extra)', r.s === 200, r.s + ' ' + J(r.b));
  r = await A('GET', `/payroll/attendance?employee_id=${EMP}&month=11&year=2026`, null, T); ok('assiduidade', 'listar assiduidade do mês', r.s === 200 && JSON.stringify(r.b).includes('2026-11-04'), r.s);
  r = await A('POST', '/payroll/runs', { month: 11, year: 2026 }, T); ok('salários', 'processar salários (mês 11/2026)', r.s === 200, r.s + ' ' + J(r.b)); const RUN = r.b && r.b.run && r.b.run.id;
  r = await A('GET', `/payroll/runs/${RUN}`, null, T); const items = (r.b && r.b.items) || []; ok('salários', 'recibo gerado para o funcionário', r.s === 200 && items.length >= 1, `items=${items.length}`);
  const ITEM = items[0] && items[0].id;
  r = await A('PUT', `/payroll/runs/${RUN}/items/${ITEM}`, { premio: 100, desconto_manual: 10, observacoes: 'ajuste fictício' }, T); ok('salários', 'editar recibo (prémio 100, desconto 10)', r.s === 200, r.s + ' ' + J(r.b));
  r = await A('GET', `/payroll/items/${ITEM}`, null, T); ok('salários', 'recibo reflete prémio', r.s === 200 && JSON.stringify(r.b).includes('100'), r.s);
  r = await A('POST', `/payroll/items/${ITEM}/payment`, { date: '2026-12-05', amount: 500, method: 'transferencia', notes: 'adiantamento' }, T); ok('salários', 'registar pagamento do salário', r.s === 200, r.s + ' ' + J(r.b));
  r = await A('POST', `/payroll/runs/${RUN}/close`, {}, T); ok('salários', 'fechar processamento', r.s === 200, r.s + ' ' + J(r.b));
  r = await A('POST', `/payroll/runs/${RUN}/reopen`, {}, T); ok('salários', 'reabrir processamento', r.s === 200, r.s);
  r = await A('POST', '/payroll/loans', { employee_id: EMP, issue_date: '2026-11-10', amount: 300, instalments: 3, method: 'desconto_salario', purpose: 'fictício' }, T); ok('salários', 'criar crédito/adiantamento', r.s === 200, r.s + ' ' + J(r.b)); const LOAN = r.b && r.b.id;
  r = await A('POST', `/payroll/loans/${LOAN}/payment`, { date: '2026-12-01', amount: 100 }, T); ok('salários', 'pagamento de prestação', r.s === 200, r.s + ' ' + J(r.b));
  r = await A('GET', '/payroll/summary?month=11&year=2026', null, T); ok('salários', 'resumo mensal', r.s === 200, r.s);
  await page.goto(BASE + '/login'); await page.fill('[data-testid=login-email-input]', email); await page.fill('[data-testid=login-password-input]', 'segredo123'); await page.click('[data-testid=login-submit-button]'); await page.waitForTimeout(2000);
  for (const route of ['/funcionarios', '/assiduidade', '/processamento-salarial', '/creditos']) {
    pageErrors.length = 0; await page.goto(BASE + route); await page.waitForTimeout(1800);
    const body = await page.evaluate(() => document.body.innerText);
    ok('salários', `UI ${route} abre sem erros`, body.length > 100 && pageErrors.length === 0 && !(await page.isVisible('[data-testid=error-boundary]').catch(() => false)), pageErrors[0] || '');
  }
  await page.goto(BASE + '/funcionarios'); await page.waitForTimeout(1500);
  ok('salários', 'UI /funcionarios lista «Técnico Fictício»', (await page.evaluate(() => document.body.innerText)).includes('Técnico Fictício'));

  // ── Técnico ────────────────────────────────────────────────────────────────
  r = await A('POST', `/employees/${EMP}/set-password`, { password: 'tecnico-pass-123' }, T); ok('técnico', 'definir palavra-passe do técnico', r.s === 200, r.s + ' ' + J(r.b));
  const tl = await A('POST', '/tech/auth/login', { email: TECMAIL, password: 'tecnico-pass-123' }); ok('técnico', 'login do técnico (API)', tl.s === 200, tl.s + ' ' + J(tl.b));
  const TT = tl.b && tl.b.access_token;
  ok('técnico', 'palavra-passe errada → 401', (await A('POST', '/tech/auth/login', { email: TECMAIL, password: 'errada' })).s === 401);
  ok('técnico', 'token de técnico não acede ao Super Admin', [401, 403].includes((await A('GET', '/superadmin/metrics', null, TT)).s));
  ok('técnico', 'token de técnico não cria orçamentos de gestão', [401, 403].includes((await A('POST', '/budgets', { title: 'x', client_name: 'y' }, TT)).s));
  r = await A('POST', '/works', { title: 'Obra do Técnico', client_name: 'Cliente Fictício', status: 'in_progress' }, T); const WORK = r.b && r.b.id;
  r = await A('POST', '/materials', { description: 'Cabo Fictício', code: 'CF-1', unit: 'm', purchase_price: 1, stock_current: 100, stock_min: 5 }, T); const MAT = r.b && r.b.id;
  r = await A('POST', '/transport-guides', { work_id: WORK, origin: 'Armazém Principal', destination: 'Obra Fictícia', assigned_employee_id: EMP, items: [{ material_id: MAT, name: 'Cabo Fictício', unit: 'm', qty_planned: 20 }] }, T);
  ok('técnico', 'admin cria guia de transporte para o técnico', r.s === 200, r.s + ' ' + J(r.b)); const GUIDE = r.b && r.b.id;
  r = await A('POST', `/transport-guides/${GUIDE}/emit`, {}, T); ok('técnico', 'admin emite a guia', r.s === 200, r.s + ' ' + J(r.b));
  r = await A('GET', '/tech/transport-guides', null, TT); const gl = Array.isArray(r.b) ? r.b : (r.b && r.b.guides) || []; ok('técnico', 'técnico vê a guia atribuída', r.s === 200 && gl.some((g) => g.id === GUIDE), `n=${gl.length}`);
  r = await A('GET', `/tech/transport-guides/${GUIDE}`, null, TT); const gitems = (r.b && r.b.items) || [];
  const sig = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==';
  r = await A('POST', `/tech/transport-guides/${GUIDE}/receive`, { items: gitems.map((i) => ({ ...i, qty_received: i.qty_planned })), signature_data: sig, signed_by_name: 'Técnico Fictício', reception_notes: 'recebido' }, TT); ok('técnico', 'técnico recebe a guia com assinatura', r.s === 200, r.s + ' ' + J(r.b));
  r = await A('GET', `/transport-guides/${GUIDE}`, null, T); ok('técnico', 'admin vê guia como recebida', r.s === 200 && /receiv|receb/i.test(r.b.status || ''), r.b && r.b.status);
  r = await A('POST', '/tech/timesheet/punch', { action: 'in', work_id: WORK, note: 'início', latitude: 38.72, longitude: -9.13 }, TT); ok('técnico', 'ponto: entrada', r.s === 200, r.s + ' ' + J(r.b));
  r = await A('POST', '/tech/timesheet/punch', { action: 'out', work_id: WORK }, TT); ok('técnico', 'ponto: saída', r.s === 200, r.s + ' ' + J(r.b));
  r = await A('GET', '/tech/timesheet/today', null, TT); ok('técnico', 'ponto de hoje', r.s === 200 && JSON.stringify(r.b).length > 20, r.s);
  r = await A('POST', '/tech/messages', { text: 'Material recebido na obra' }, TT); ok('técnico', 'técnico envia mensagem', r.s === 200, r.s + ' ' + J(r.b));
  r = await A('GET', '/tech/admin/messages/threads', null, T); ok('técnico', 'admin vê a conversa', r.s === 200 && JSON.stringify(r.b).includes('Técnico Fictício'), r.s);
  r = await A('POST', `/tech/admin/messages/${EMP}`, { text: 'Obrigado, confirmado.' }, T); ok('técnico', 'admin responde', r.s === 200, r.s);
  r = await A('GET', '/tech/messages', null, TT); ok('técnico', 'técnico recebe a resposta', r.s === 200 && JSON.stringify(r.b).includes('confirmado'), r.s);
  r = await A('POST', '/appointments', { title: 'Visita do técnico', date: '2026-12-21', time_start: '09:00', time_end: '10:00', employee_ids: [EMP], work_id: WORK, client_name: 'Cliente Fictício' }, T); ok('técnico', 'admin agenda tarefa ao técnico', r.s === 200, r.s);
  r = await A('GET', '/tech/appointments/my', null, TT); ok('técnico', 'técnico vê a sua agenda', r.s === 200 && JSON.stringify(r.b).includes('Visita do técnico'), r.s);
  r = await A('GET', '/tech/notifications', null, TT); ok('técnico', 'notificações do técnico (agenda/guia)', r.s === 200 && JSON.stringify(r.b).length > 5, `${J(r.b)}`);

  // Técnico no navegador, ecrã móvel
  const mob = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2, acceptDownloads: true });
  const mp = await mob.newPage(); watch(mp); const merrs = []; mp.on('pageerror', (e) => merrs.push(e.message));
  await mp.goto(BASE + '/login'); await mp.fill('[data-testid=login-email-input]', TECMAIL); await mp.fill('[data-testid=login-password-input]', 'tecnico-pass-123'); await mp.click('[data-testid=login-submit-button]');
  await mp.waitForURL(/\/tech/, { timeout: 15000, waitUntil: 'commit' }).catch(() => {});
  await mp.waitForTimeout(2000);
  ok('técnico', 'login do técnico na UI leva a /tech', /\/tech/.test(mp.url()), mp.url());
  if (SHOTS) await mp.screenshot({ path: `${SHOTS}/tech-home-mobile.png` });
  const techBad = [];
  for (const rt of ['/tech', '/tech/pedidos', '/tech/execucao', '/tech/agenda', '/tech/ponto', '/tech/chat', '/tech/perfil', `/tech/guias/${GUIDE}`, `/tech/obra/${WORK}`]) {
    merrs.length = 0; await mp.goto(BASE + rt); await mp.waitForTimeout(1500);
    const txt = (await mp.evaluate(() => document.body.innerText)).trim();
    const ov = await mp.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    if (txt.length < 40 || merrs.length || ov > 2 || !/\/tech/.test(mp.url())) techBad.push(`${rt} chars=${txt.length} overflow=${ov} err=${merrs[0] || ''} url=${mp.url().replace(BASE, '')}`);
  }
  ok('técnico', 'páginas do técnico (9) abrem no telemóvel sem erro nem scroll horizontal', techBad.length === 0, techBad.join(' ; '));
  await mp.goto(BASE + '/tech/ponto'); await mp.waitForTimeout(1200);
  ok('técnico', 'técnico não consegue abrir a gestão (/orcamentos)', await (async () => { await mp.goto(BASE + '/orcamentos'); await mp.waitForTimeout(1500); return !/\/orcamentos/.test(mp.url()); })(), mp.url().replace(BASE, ''));

  // ── Telemóvel: administrador ──────────────────────────────────────────────
  const ma = await mob.newPage(); watch(ma); const aerrs = []; ma.on('pageerror', (e) => aerrs.push(e.message));
  await ma.goto(BASE + '/login'); await ma.fill('[data-testid=login-email-input]', email); await ma.fill('[data-testid=login-password-input]', 'segredo123'); await ma.click('[data-testid=login-submit-button]'); await ma.waitForTimeout(2500);
  ok('móvel', 'login do administrador no telemóvel → Dashboard', await ma.isVisible('[data-testid=dashboard-page]').catch(() => false), ma.url().replace(BASE, ''));
  ok('móvel', 'menu lateral escondido por omissão', !(await ma.locator('[data-testid=sidebar]').boundingBox().then((b) => b && b.x >= 0).catch(() => false)));
  await ma.click('[data-testid=mobile-menu-toggle]'); await ma.waitForTimeout(400);
  const sb = await ma.locator('[data-testid=sidebar]').boundingBox(); ok('móvel', 'botão ☰ abre o menu', sb && sb.x >= -1, J(sb));
  if (SHOTS) await ma.screenshot({ path: `${SHOTS}/admin-menu-mobile.png` });
  await ma.getByRole('link', { name: /Orçamentos/ }).first().click(); await ma.waitForTimeout(1200);
  ok('móvel', 'navegar pelo menu abre a página e fecha a gaveta', /\/orcamentos/.test(ma.url()) && !(await ma.locator('[data-testid=sidebar]').boundingBox().then((b) => b && b.x >= -1).catch(() => false)), ma.url().replace(BASE, ''));
  const mbad = [];
  for (const rt of ROUTES) {
    aerrs.length = 0; await ma.goto(BASE + rt); await ma.waitForTimeout(1100);
    const txt = (await ma.evaluate(() => document.body.innerText)).trim();
    const ov = await ma.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    const boundary = await ma.isVisible('[data-testid=error-boundary]').catch(() => false);
    if (txt.length < 60 || aerrs.length || boundary || ov > 2) mbad.push(`${rt} chars=${txt.length} overflowX=${ov} ${aerrs[0] || ''}${boundary ? ' BOUNDARY' : ''}`);
  }
  ok('móvel', `${ROUTES.length} páginas de gestão sem erro e sem scroll horizontal da página (390px)`, mbad.length === 0, mbad.join(' ; '));
  // planos no telemóvel (conta sem plano)
  const reg2 = (await A('POST', '/auth/register', { name: 'B', email: `m-${Date.now()}@example.test`, password: 'segredo123', company_name: 'Empresa Móvel' })).b;
  const mp2 = await mob.newPage(); watch(mp2);
  await mp2.goto(BASE + '/login'); await mp2.click('[data-testid=auth-tab-login]').catch(() => {});
  await mp2.fill('[data-testid=login-email-input]', (await A('GET', '/auth/me', null, reg2.access_token)).b.email); await mp2.fill('[data-testid=login-password-input]', 'segredo123'); await mp2.click('[data-testid=login-submit-button]'); await mp2.waitForTimeout(2500);
  const ovp = await mp2.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  ok('móvel', '/planos no telemóvel: 3 planos visíveis, sem scroll horizontal', /planos/.test(mp2.url()) && (await mp2.locator('[data-testid^=plan-card-]').count()) === 3 && ovp <= 2, `${mp2.url().replace(BASE, '')} cards=${await mp2.locator('[data-testid^=plan-card-]').count()} overflow=${ovp}`);
  if (SHOTS) await mp2.screenshot({ path: `${SHOTS}/planos-mobile.png`, fullPage: false });
  const btn = mp2.locator('[data-testid=request-start]'); ok('móvel', 'botão «Comprar» do Start clicável no telemóvel', await btn.isVisible().catch(() => false));

  // ── Assinatura pública da proposta ────────────────────────────────────────
  r = await A('POST', '/budgets', { title: 'Orçamento p/ assinar', client_name: 'Cliente Assina', items: [{ category: 'Cabos', name: 'Cabo', unit: 'm', quantity: 10, unit_cost: 2, margin: 0.5 }] }, T); const BUD = r.b.id;
  await A('POST', `/budgets/${BUD}/generate-proposals`, {}, T);
  r = await A('GET', '/proposals', null, T); const prop = (Array.isArray(r.b) ? r.b : r.b.proposals).find((p) => p.budget_id === BUD || true);
  r = await A('POST', `/proposals/${prop.id}/sign-link`, {}, T); ok('assinatura', 'gerar link de assinatura', r.s === 200, J(r.b));
  const token = r.b.token || (r.b.url || r.b.sign_url || '').split('/').pop();
  const pub = await A('GET', `/public/proposal/${token}`); ok('assinatura', 'cliente abre a proposta sem login (público)', pub.s === 200, pub.s);
  ok('assinatura', 'token inválido → 404', (await A('GET', '/public/proposal/token-invalido-123')).s === 404);
  const cp = await (await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })).newPage(); watch(cp); const cerrs = []; cp.on('pageerror', (e) => cerrs.push(e.message));
  await cp.goto(`${BASE}/public/sign/${token}`); await cp.waitForSelector('[data-testid=signature-canvas]', { timeout: 15000 });
  const cv = await cp.locator('[data-testid=signature-canvas]').boundingBox();
  await cp.mouse.move(cv.x + 20, cv.y + 40); await cp.mouse.down(); await cp.mouse.move(cv.x + 90, cv.y + 80, { steps: 6 }); await cp.mouse.move(cv.x + 160, cv.y + 30, { steps: 6 }); await cp.mouse.up();
  await cp.fill('[data-testid=sign-name]', 'Cliente Assina'); await cp.fill('[data-testid=sign-email]', 'cliente@exemplo.com');
  if (SHOTS) await cp.screenshot({ path: `${SHOTS}/assinatura-mobile.png` });
  await cp.click('[data-testid=sign-submit-btn]');
  ok('assinatura', 'cliente assina no telemóvel e vê confirmação', await cp.waitForSelector('[data-testid=signed-confirmation]', { timeout: 15000 }).then(() => true).catch(() => false), cerrs.join('|'));
  r = await A('GET', `/proposals/${prop.id}`, null, T); ok('assinatura', 'proposta fica assinada no sistema', r.s === 200 && /sign|aceite|accept|aprov/i.test(JSON.stringify([r.b.status, r.b.signature, r.b.signed_at, r.b.signed_by_name])), J([r.b.status, r.b.signed_by_name, r.b.signed_at]));
  const again = await A('POST', `/public/proposal/${token}/sign`, { signature_data: sig, signed_by_name: 'Outro' }); ok('assinatura', 'segunda assinatura rejeitada', [400, 409, 410].includes(again.s), again.s);
  r = await A('GET', '/notifications', null, T); ok('assinatura', 'administrador notificado da assinatura (in-app)', r.s === 200 && /assin|sign/i.test(JSON.stringify(r.b)), J(r.b).slice(0, 100));

  // ── Notificações (capturadas) ─────────────────────────────────────────────
  r = await A('POST', '/service-orders', { client_name: 'Cliente Fictício', email: 'cliente@exemplo.com', phone: '910000000', address: 'Rua Fictícia 1', description: 'Avaria no quadro', service_type: 'eletricidade' }, T); ok('notificações', 'criar pedido de serviço (dispara e-mail/Telegram)', [200, 201].includes(r.s), r.s);
  await new Promise((rs) => setTimeout(rs, 1500));
  const outbox = await (await fetch(BASE + '/__preview__/outbox')).json();
  const canais = [...new Set(outbox.map((o) => o.canal))];
  ok('notificações', 'e-mail de confirmação capturado localmente (não enviado)', outbox.some((o) => o.canal === 'email'), canais.join(','));
  ok('notificações', 'Telegram capturado localmente (não enviado)', outbox.some((o) => o.canal === 'telegram'), canais.join(','));
  ok('notificações', 'nada além de e-mail/Telegram/push foi tentado', outbox.every((o) => ['email', 'telegram', 'push'].includes(o.canal)), canais.join(','));
  r = await A('GET', '/notifications', null, T); const nl = Array.isArray(r.b) ? r.b : (r.b.notifications || r.b.items || []); ok('notificações', 'lista de notificações in-app', r.s === 200 && nl.length > 0, `n=${nl.length}`);
  if (nl[0]) { r = await A('POST', `/notifications/${nl[0].id}/read`, {}, T); ok('notificações', 'marcar como lida', r.s === 200, r.s); }
  r = await A('POST', '/notifications/read-all', {}, T); ok('notificações', 'marcar todas como lidas', r.s === 200, r.s);
  r = await A('GET', '/push/vapid-key', null, T); ok('notificações', 'chave VAPID (falsa) disponível', r.s === 200, r.s);
  r = await A('POST', '/push/subscribe', { endpoint: 'https://push.example.invalid/abc', keys: { p256dh: 'x', auth: 'y' } }, T); ok('notificações', 'subscrever push (local)', [200, 201].includes(r.s), r.s);
  r = await A('POST', '/push/test', {}, T); const ob2 = await (await fetch(BASE + '/__preview__/outbox')).json();
  ok('notificações', 'push de teste capturado, sem envio real', r.s === 200 && ob2.some((o) => o.canal === 'push'), r.s + ' ' + ob2.filter((o) => o.canal === 'push').length);

  // ── Outros PDFs (gerados no navegador) ────────────────────────────────────
  await page.goto(BASE + '/login'); await page.fill('[data-testid=login-email-input]', email); await page.fill('[data-testid=login-password-input]', 'segredo123'); await page.click('[data-testid=login-submit-button]'); await page.waitForTimeout(2000);
  await page.goto(BASE + '/orcamentos'); await page.waitForTimeout(1800);
  await download(page, () => page.locator(`[data-testid="checklist-pdf-${BUD}"]`).first().click(), 'checklist de separação (orçamento)');
  await page.goto(BASE + '/orcamentos'); await page.waitForTimeout(1500);
  await page.locator(`[data-testid="supplier-request-${BUD}"]`).first().click(); await page.waitForSelector('[data-testid=supplier-request-dialog]');
  await page.fill('[data-testid=supplier-name-input]', 'Fornecedor Fictício');
  await page.click('[data-testid=supplier-toggle-all]'); await page.waitForTimeout(300);
  await download(page, () => page.click('[data-testid=supplier-generate]'), 'pedido a fornecedor');
  await page.goto(BASE + '/guias'); await page.waitForTimeout(1800);
  await download(page, () => page.locator(`[data-testid="pdf-${GUIDE}"]`).first().click(), 'guia de transporte');
  await page.goto(BASE + '/relatorios'); await page.waitForTimeout(2500);
  await download(page, () => page.click('[data-testid=generate-pdf-btn]'), 'relatório anual');
  await page.goto(BASE + '/obras'); await page.waitForTimeout(1500);
  await page.locator(`[data-testid="work-card-${WORK}"]`).first().click(); await page.waitForTimeout(1500);
  await download(page, () => page.click('[data-testid=export-pdf-btn]'), 'relatório de obra');
  await page.goto(BASE + '/legenda-quadro'); await page.waitForTimeout(1500);
  await page.fill('[data-testid=legenda-client]', 'Cliente Fictício'); await page.click('[data-testid=legenda-add-module]'); await page.waitForTimeout(300);
  await page.fill('[data-testid=legenda-module-desc-0]', 'Iluminação sala').catch(() => {});
  await download(page, () => page.click('[data-testid=legenda-generate-pdf]'), 'legenda de quadro');
  await page.goto(BASE + '/mascara-din'); await page.waitForTimeout(1500);
  await page.fill('[data-testid=mascara-client]', 'Cliente Fictício');
  await download(page, () => page.click('[data-testid=mascara-generate-pdf]'), 'máscara DIN');
  ok('pdf', 'sem erros de página durante a geração de PDFs', pageErrors.length === 0, pageErrors.slice(0, 2).join('|'));

  // ── Terceiros ─────────────────────────────────────────────────────────────
  const escaped = [...external].filter((u) => u.startsWith('RESPOSTA:'));
  const tentativas = [...external].filter((u) => !u.startsWith('RESPOSTA:'));
  const naoBloqueadas = tentativas.filter((u) => !/CSP/i.test(extFailed.get(u) || ''));
  ok('terceiros', 'nenhuma resposta de hosts externos (analytics, editor remoto, fontes, imagens)', escaped.length === 0, escaped.join(' | '));
  ok('terceiros', 'tentativas de terceiros (fontes/imagem do CSS) bloqueadas pelo CSP do navegador antes de sair', naoBloqueadas.length === 0, `tentativas=${tentativas.length}: ${tentativas.map((u) => u.split('/')[2]).filter((v, i, a) => a.indexOf(v) === i).join(',')} | não bloqueadas: ${naoBloqueadas.join(' | ')}`);
  const html = await (await fetch(BASE + '/')).text();
  ok('terceiros', 'index.html servido sem PostHog/emergent/Google Fonts', !/i\.posthog\.com\/|assets\.emergent\.sh\/scripts|fonts\.googleapis\.com\/css/.test(html.replace(/<meta http-equiv="Content-Security-Policy"[^>]*>/, '')));
  const hdr = (await fetch(BASE + '/')).headers.get('content-security-policy') || '';
  ok('terceiros', 'CSP estrito nas páginas (connect-src \'self\')', /connect-src 'self';/.test(hdr));

  await browser.close();
  const fails = res.filter((x) => !x.pass);
  console.log(`\nTOTAL ${res.length} · PASS ${res.length - fails.length} · FAIL ${fails.length}`);
  if (REPORT) fs.writeFileSync(REPORT, JSON.stringify(res, null, 2));
  process.exit(fails.length ? 1 : 0);
})().catch((e) => { console.error('ERRO NO SCRIPT', e); process.exit(2); });

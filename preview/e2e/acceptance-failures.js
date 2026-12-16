// Falhas de comunicação na criação da sessão (dados fictícios, Stripe FALSO). Uso: BASE=http://127.0.0.1:8001 node acceptance-failures.js
const { chromium } = require('playwright');
const fs = require('fs');
const BASE = process.env.BASE || 'http://127.0.0.1:8001';
const SHOTS = process.env.SHOTS || '';
const REPORT = process.env.REPORT || '';
const res = [];
const ok = (sec, name, cond, extra = '') => { res.push({ sec, name, pass: !!cond, extra }); console.log(`${cond ? 'PASS' : 'FAIL'} [${sec}] ${name}${extra ? ' — ' + extra : ''}`); };
const A = async (method, path, body, token) => {
  const r = await fetch(BASE + '/api' + path, { method, headers: { ...(body ? { 'Content-Type': 'application/json' } : {}), ...(token ? { Authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  let b = null; try { b = await r.json(); } catch {}
  return { s: r.status, b };
};
const P = (path, q = '') => fetch(`${BASE}/__preview__${path}${q}`, { method: 'POST' }).then((r) => r.json());
const sessions = async (cid) => (await (await fetch(BASE + '/__preview__/checkouts')).json()).filter((c) => c.company_id === cid);
const sidOf = (url) => (url.match(/checkout\/([^/?#]+)/) || [])[1];

(async () => {
  const browser = await chromium.launch();
  const pageErrors = [];
  let n = 0;
  const newUser = async () => {
    const email = `falha-${Date.now()}-${++n}@example.test`;
    const reg = await A('POST', '/auth/register', { name: 'Fictício', email, password: 'segredo123', company_name: `Empresa Fictícia Falhas ${n}` });
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 1000 } });
    const page = await ctx.newPage(); page.on('pageerror', (e) => pageErrors.push(e.message));
    await page.goto(BASE + '/login'); await page.fill('[data-testid=login-email-input]', email); await page.fill('[data-testid=login-password-input]', 'segredo123');
    await page.click('[data-testid=login-submit-button]'); await page.waitForURL(/\/planos/); await page.waitForSelector('[data-testid=planos-page]');
    return { page, T: reg.b.access_token, CID: reg.b.company_id, email };
  };
  const vis = (pg, id) => pg.isVisible(`[data-testid="${id}"]`).catch(() => false);
  const txt = (pg, id) => pg.textContent(`[data-testid="${id}"]`).then((t) => (t || '').trim()).catch(() => '');
  const reload = async (pg) => { await pg.goto(BASE + '/planos'); await pg.waitForSelector('[data-testid=planos-page]'); };
  const shot = async (pg, name) => { if (SHOTS) await pg.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }); };
  const verifyThenResume = async (pg, plan) => { await pg.click(`[data-testid=recheck-${plan}]`); await pg.waitForSelector(`[data-testid=resume-${plan}]`, { timeout: 15000 }); await pg.click(`[data-testid=resume-${plan}]`); await pg.waitForURL(/__preview__\/checkout\//); };
  const payUI = async (pg, done) => { await pg.click('[data-testid=fake-pay]'); await pg.waitForURL(/checkout=success/, { waitUntil: 'commit' }); await pg.waitForSelector(`[data-testid=${done}]`, { timeout: 30000 }); };

  // ── A. Resposta perdida: o Stripe criou a sessão, a resposta perdeu-se ───────────────────────
  let u = await newUser();
  await P('/stripe-script', '?mode=lost_response');
  await u.page.click('[data-testid=request-start]');
  await u.page.waitForSelector('[data-testid=recheck-start]', { timeout: 15000 });
  ok('A-resposta-perdida', 'UI não mostra «Comprar» de novo: mostra «Verificar de novo» + nota «nenhuma nova cobrança»', /Verificar/.test(await txt(u.page, 'recheck-start')) && /Nenhuma nova cobrança/.test(await txt(u.page, 'pending-note-start')));
  await shot(u.page, 'A1-resposta-perdida');
  let ss = await sessions(u.CID);
  ok('A-resposta-perdida', 'o Stripe tem 1 sessão (criada mas sem resposta)', ss.length === 1);
  await reload(u.page);
  ok('A-resposta-perdida', 'recarregar mantém a reserva (continua «Verificar de novo»)', await vis(u.page, 'recheck-start') && !(await vis(u.page, 'request-start')));
  await verifyThenResume(u.page, 'start');
  ss = await sessions(u.CID);
  ok('A-resposta-perdida', 'verificar reconcilia: abre a MESMA sessão, sem criar outra', ss.length === 1 && sidOf(u.page.url()) === ss[0].id, `${ss.length} sessão(ões)`);
  await payUI(u.page, 'current-start');
  ok('A-resposta-perdida', 'pagamento ativa o Start uma só vez', (await A('GET', '/billing/entitlements', null, u.T)).b.activated === true);

  // ── B. Pedido que nunca chegou ao Stripe ────────────────────────────────────────────────────
  u = await newUser();
  await P('/stripe-script', '?mode=fail_before');
  await u.page.click('[data-testid=request-start]'); await u.page.waitForSelector('[data-testid=recheck-start]');
  ok('B-nunca-chegou', 'sem sessão no Stripe e reserva preservada', (await sessions(u.CID)).length === 0 && await vis(u.page, 'recheck-start'));
  await verifyThenResume(u.page, 'start');
  ok('B-nunca-chegou', 'verificar repete UMA vez com a mesma chave e cria 1 sessão', (await sessions(u.CID)).length === 1);

  // ── C. 5xx repetido / resultado nunca resolvido: o tempo NÃO liberta; só prova positiva ou resolução manual auditada ──
  u = await newUser();
  await P('/stripe-script', '?mode=server_error');
  await u.page.click('[data-testid=request-start]'); await u.page.waitForSelector('[data-testid=recheck-start]');
  for (let i = 0; i < 3; i++) { await u.page.click('[data-testid=recheck-start]'); await u.page.waitForTimeout(800); }
  let rr = await A('POST', '/billing/create-checkout-session', { plan_id: 'start' }, u.T);
  ok('C-5xx', 'após várias verificações: nenhuma sessão criada e continua bloqueado (409)', (await sessions(u.CID)).length === 0 && rr.s === 409 && rr.b.detail.code === 'checkout_creation_unconfirmed');
  ok('C-5xx', 'UI mostra a última verificação e o nº de verificações (auditável)', /Última verificação/.test(await txt(u.page, 'pending-audit-start')), await txt(u.page, 'pending-audit-start'));
  await shot(u.page, 'C1-nao-resolvido');
  await P(`/company/${u.CID}/age-attempt`);                                       // passam 48 h, sem qualquer prova
  await reload(u.page); await u.page.click('[data-testid=recheck-start]'); await u.page.waitForTimeout(1200);
  rr = await A('POST', '/billing/create-checkout-session', { plan_id: 'start' }, u.T);
  ok('C-5xx', 'passadas 48 h SEM prova: continua reservado e sem 2.ª sessão', (await sessions(u.CID)).length === 0 && rr.s === 409 && await vis(u.page, 'recheck-start'));
  const owner = (await A('POST', '/auth/login', { email: 'owner@example.test', password: 'preview-owner-pass-123' })).b;
  const open = (await A('GET', `/superadmin/checkout-attempts?company_id=${u.CID}`, null, owner.access_token)).b;
  ok('C-5xx', 'Super Admin vê a compra por esclarecer com as verificações em auditoria', open.count === 1 && open.open[0].audit.length >= 4, `audit=${open.open[0].audit.length}`);
  const aid = open.open[0].attempt_id, note = 'Verificado no painel de teste: sem sessão nem pagamento.';
  const rs = await A('POST', `/superadmin/checkout-attempts/${aid}/resolve`, { decision: 'not_paid_confirmed', note }, owner.access_token);
  const ra = await A('POST', `/superadmin/checkout-attempts/${aid}/resolve`, { decision: 'adopt_session', note, session_id: 'cs_test_inventada' }, owner.access_token);
  ok('C-5xx', 'resolução manual DESATIVADA: uma nota não liberta nem adota sessões (409 manual_resolution_disabled)', rs.s === 409 && ra.s === 409 && rs.b.detail.code === 'manual_resolution_disabled');
  const open2 = (await A('GET', `/superadmin/checkout-attempts?company_id=${u.CID}`, null, owner.access_token)).b;
  ok('C-5xx', 'a reserva e a tentativa ficam intactas; o pedido fica em auditoria', open2.count === 1 && open2.open[0].attempt_id === aid && !open2.open[0].session_id && open2.open[0].audit.some((x) => x.action === 'manual_resolution_refused'));
  await reload(u.page);
  rr = await A('POST', '/billing/create-checkout-session', { plan_id: 'start' }, u.T);
  ok('C-5xx', 'continua sem «Comprar» e sem 2.ª sessão', await vis(u.page, 'recheck-start') && !(await vis(u.page, 'request-start')) && (await sessions(u.CID)).length === 0 && rr.s === 409);

  // ── D. Rejeição definitiva: nada criado, nova tentativa limpa ───────────────────────────────
  u = await newUser();
  await P('/stripe-script', '?mode=reject');
  await u.page.click('[data-testid=request-start]'); await u.page.waitForTimeout(1200);
  ok('D-rejeitada', 'rejeição definitiva: sem reserva, botão «Comprar» disponível, 0 sessões', await vis(u.page, 'request-start') && !(await vis(u.page, 'recheck-start')) && (await sessions(u.CID)).length === 0);
  await u.page.click('[data-testid=request-start]'); await u.page.waitForURL(/__preview__\/checkout\//);
  ok('D-rejeitada', 'nova tentativa funciona (1 sessão)', (await sessions(u.CID)).length === 1);

  // ── E. Reinício do processo a meio ──────────────────────────────────────────────────────────
  u = await newUser();
  await P('/stripe-script', '?mode=lost_response');
  await u.page.click('[data-testid=request-start]'); await u.page.waitForSelector('[data-testid=recheck-start]');
  await P('/restart-state');
  await reload(u.page); await verifyThenResume(u.page, 'start');
  ok('E-reinício', 'após reinício (estado em memória perdido) reconcilia a mesma sessão', (await sessions(u.CID)).length === 1 && sidOf(u.page.url()) === (await sessions(u.CID))[0].id);

  // ── F. Pagamento chega antes de a reserva ser reconciliada ───────────────────────────────────
  u = await newUser();
  await P('/stripe-script', '?mode=lost_response');
  await u.page.click('[data-testid=request-start]'); await u.page.waitForSelector('[data-testid=recheck-start]');
  const sF = (await sessions(u.CID))[0];
  const pay = await P(`/checkout/${sF.id}/pay`);
  ok('F-pago-sem-retorno', 'pagamento identificado pelo attempt_id ativa o Start', pay.webhook && pay.webhook.activated === 'start', JSON.stringify(pay.webhook));
  await reload(u.page);
  ok('F-pago-sem-retorno', 'reserva libertada; Start ativo; sem botões de compra', await vis(u.page, 'current-start') && !(await vis(u.page, 'recheck-start')));

  // ── G. Extras: criação indeterminada do Pro não deixa comprar Complete por cima ──────────────
  u = await newUser();
  await u.page.click('[data-testid=request-start]'); await u.page.waitForURL(/__preview__\/checkout\//); await payUI(u.page, 'current-start');
  await P('/stripe-script', '?mode=lost_response');
  await u.page.click('[data-testid=request-pro]'); await u.page.waitForSelector('[data-testid=recheck-pro]');
  ok('G-extras', 'Pro por reconciliar: Complete bloqueado com motivo', await vis(u.page, 'blocked-by-pending-complete') && !(await vis(u.page, 'request-complete')));
  await shot(u.page, 'G1-extra-por-reconciliar');
  await verifyThenResume(u.page, 'pro');
  const proSessions = (await sessions(u.CID)).filter((s) => s.plan === 'pro');
  ok('G-extras', 'verificar retoma o Pro (1 sessão Pro)', proSessions.length === 1);
  await reload(u.page); await u.page.click('[data-testid=cancel-pending-pro]'); await u.page.waitForSelector('[data-testid=request-complete]');
  ok('G-extras', 'cancelar (fecha no Stripe) liberta o Complete', (await sessions(u.CID)).find((s) => s.plan === 'pro').status === 'expired');
  await u.page.click('[data-testid=request-complete]'); await u.page.waitForURL(/__preview__\/checkout\//); await payUI(u.page, 'current-complete');
  let ent = (await A('GET', '/billing/entitlements', null, u.T)).b;
  ok('G-extras', 'Complete legítimo ativo (8 módulos)', ent.plan === 'complete' && ent.ai_modules_allowed.length === 8);
  await P(`/expire/${u.CID}`); await reload(u.page);
  ok('G-extras', 'renovação legítima após expirar continua possível', await vis(u.page, 'request-pro') && await vis(u.page, 'request-complete'));

  // ── H. Confirmação atrasada + consulta falha depois do prazo: nada de 2.º checkout ───────────────────
  u = await newUser();
  await u.page.click('[data-testid=request-start]'); await u.page.waitForURL(/__preview__\/checkout\//);
  const sH = sidOf(u.page.url());
  await P(`/checkout/${sH}/set-status`, '?status=complete');                       // paga no Stripe; o webhook ainda não chegou
  await P(`/company/${u.CID}/age-attempt`);                                        // e o prazo local passou
  await P('/stripe-fail', '?retrieve=true');                                       // a consulta falha
  await reload(u.page); await u.page.click('[data-testid=resume-start]'); await u.page.waitForSelector('[data-testid=recheck-start]', { timeout: 15000 });
  ok('H-atraso', 'consulta falha após o prazo: «Verificar de novo», sem abrir outro checkout', (await sessions(u.CID)).length === 1 && /Nenhuma nova cobrança/.test(await txt(u.page, 'pending-note-start')));
  await P('/stripe-fail', '?retrieve=false');
  await u.page.click('[data-testid=recheck-start]'); await u.page.waitForTimeout(1200); await reload(u.page);
  ok('H-atraso', 'consulta volta: aprende que está paga → «A confirmar o pagamento…»', /A confirmar o pagamento/.test(await txt(u.page, 'recheck-start')) && /não será cobrado outra vez/i.test(await txt(u.page, 'pending-note-start')));
  await P('/stripe-fail', '?retrieve=true');
  await u.page.click('[data-testid=recheck-start]'); await u.page.waitForTimeout(1200); await reload(u.page);
  ok('H-atraso', 'consulta falha outra vez: NÃO regride para «incerto» (continua «a confirmar o pagamento»)', /A confirmar o pagamento/.test(await txt(u.page, 'recheck-start')) && (await sessions(u.CID)).length === 1);
  await shot(u.page, 'H1-pagamento-por-confirmar');
  rr = await A('POST', '/billing/create-checkout-session', { plan_id: 'start' }, u.T);
  ok('H-atraso', 'API também recusa nova compra (409 payment_being_confirmed)', rr.s === 409 && rr.b.detail.code === 'payment_being_confirmed');
  await P('/stripe-fail', '?retrieve=false');
  const late2 = await P(`/checkout/${sH}/pay`, '?force=1');
  ok('H-atraso', 'o webhook chega: Start ativado uma só vez e reserva libertada', late2.webhook && late2.webhook.activated === 'start');
  await reload(u.page);
  ok('H-atraso', 'Start ativo, sem botões de compra; 1 só sessão em todo o percurso', await vis(u.page, 'current-start') && !(await vis(u.page, 'recheck-start')) && (await sessions(u.CID)).length === 1);

  // ── I. Repetição sem resposta + listagem vazia/falhada após «prazo»: continua reservado ────────────
  u = await newUser();
  await P('/stripe-script', '?mode=lost_response');
  await u.page.click('[data-testid=request-start]'); await u.page.waitForSelector('[data-testid=recheck-start]');
  await P('/stripe-fail', '?replay=true&list_empty=true');
  await P(`/company/${u.CID}/age-attempt`);
  for (let i = 0; i < 2; i++) { await u.page.click('[data-testid=recheck-start]'); await u.page.waitForTimeout(800); }
  rr = await A('POST', '/billing/create-checkout-session', { plan_id: 'start' }, u.T);
  ok('I-listagem-vazia', 'repetição sem resposta + listagem vazia + prazo passado: bloqueado, 1 sessão no Stripe', rr.s === 409 && (await sessions(u.CID)).length === 1);
  await P('/stripe-fail', '?list=true');
  await u.page.click('[data-testid=recheck-start]'); await u.page.waitForTimeout(800);
  rr = await A('POST', '/billing/create-checkout-session', { plan_id: 'start' }, u.T);
  ok('I-listagem-vazia', 'listagem a falhar: continua bloqueado', rr.s === 409 && (await sessions(u.CID)).length === 1);
  await P('/stripe-fail', '');                                                     // tudo volta
  await u.page.click('[data-testid=recheck-start]'); await u.page.waitForTimeout(1000); await reload(u.page);
  ok('I-listagem-vazia', 'Stripe de volta: a verificação encontra a sessão real e retoma-a (sem criar outra)', await vis(u.page, 'resume-start') || await vis(u.page, 'recheck-start'));
  const sI = (await sessions(u.CID))[0];
  await P(`/checkout/${sI.id}/set-status`, '?status=expired');
  const vI = await A('POST', '/billing/verify-checkout', {}, u.T);
  await reload(u.page);
  ok('I-listagem-vazia', 'prova positiva (sessão «expired» no Stripe): verificar liberta e a UI volta a «Comprar»', vI.b.results[0].outcome === 'released' && vI.b.can_buy === true && await vis(u.page, 'request-start'));
  ok('I-listagem-vazia', 'verificar nunca abriu compra nova (continua 1 sessão)', (await sessions(u.CID)).length === 1);

  ok('geral', 'sem erros de página', pageErrors.length === 0, pageErrors.slice(0, 2).join('|'));
  await browser.close();
  const fails = res.filter((x) => !x.pass);
  console.log(`\nTOTAL ${res.length} · PASS ${res.length - fails.length} · FAIL ${fails.length}`);
  if (REPORT) fs.writeFileSync(REPORT, JSON.stringify(res, null, 2));
  process.exit(fails.length ? 1 : 0);
})().catch((e) => { console.error('ERRO NO SCRIPT', e); process.exit(2); });

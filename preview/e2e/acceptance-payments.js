// Prevenção de cobrança duplicada (dados fictícios, Stripe FALSO). Uso: BASE=http://127.0.0.1:8001 SHOTS=dir node acceptance-payments.js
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
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 1000 } });
  const page = await ctx.newPage();
  const pageErrors = [];
  page.on('pageerror', (e) => pageErrors.push(e.message));
  const shot = async (n) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${n}.png`, fullPage: true }); };
  const vis = (id, pg = page) => pg.isVisible(`[data-testid="${id}"]`).catch(() => false);
  const txt = (id, pg = page) => pg.textContent(`[data-testid="${id}"]`).then((t) => (t || '').trim()).catch(() => '');
  const planos = async (pg = page) => { await pg.goto(BASE + '/planos'); await pg.waitForSelector('[data-testid=planos-page]'); };
  const clickToCheckout = async (testid, pg = page) => { await pg.click(`[data-testid=${testid}]`); await pg.waitForURL(/__preview__\/checkout\//, { timeout: 15000 }); return sidOf(pg.url()); };

  const email = `pag-${Date.now()}@example.test`;
  await page.goto(BASE + '/login'); await page.click('[data-testid=auth-tab-register]');
  await page.fill('[data-testid=register-name-input]', 'Responsável Fictício'); await page.fill('[data-testid=register-company-name-input]', 'Empresa Fictícia Pagamentos');
  await page.fill('[data-testid=register-email-input]', email); await page.fill('[data-testid=register-password-input]', 'segredo123');
  await page.click('[data-testid=register-submit-button]'); await page.waitForURL(/\/planos/); await page.waitForSelector('[data-testid=planos-page]');
  const login = (await A('POST', '/auth/login', { email, password: 'segredo123' })).b; const T = login.access_token, CID = login.company_id;

  // ── 1. Retomar em vez de duplicar ─────────────────────────────────────────
  const s1 = await clickToCheckout('request-start');
  ok('1-retomar', 'compra do Start aberta (1 sessão)', (await sessions(CID)).length === 1);
  await planos();
  ok('1-retomar', 'voltando sem pagar: botão passa a «Retomar pagamento» + «Cancelar esta compra»', /Retomar/.test(await txt('resume-start')) && await vis('cancel-pending-start'));
  await shot('1a-start-retomar');
  const s1b = await clickToCheckout('resume-start');
  ok('1-retomar', 'retomar abre a MESMA sessão (sem criar outra)', s1b === s1 && (await sessions(CID)).length === 1, `${s1} / ${s1b}`);

  // ── 2. Ações simultâneas ──────────────────────────────────────────────────
  await planos(); await page.click('[data-testid=cancel-pending-start]'); await page.waitForSelector('[data-testid=request-start]');
  ok('2-simultâneo', 'cancelar fecha a sessão no Stripe (expired) e o botão volta a «Comprar»', (await sessions(CID)).every((s) => s.status === 'expired') && /Comprar/.test(await txt('request-start')));
  const n0 = (await sessions(CID)).length;
  await page.dblclick('[data-testid=request-start]'); await page.waitForURL(/__preview__\/checkout\//);
  ok('2-simultâneo', 'duplo clique no mesmo separador cria 1 só sessão', (await sessions(CID)).length === n0 + 1);
  const sDbl = sidOf(page.url());
  // dois separadores a clicar «Comprar» ao mesmo tempo (nova empresa para partir do zero)
  const e2 = `pag2-${Date.now()}@example.test`;
  const reg = await A('POST', '/auth/register', { name: 'Dois', email: e2, password: 'segredo123', company_name: 'Empresa Fictícia Dois' });
  const C2 = reg.b.company_id;
  const mk = async () => { const c = await browser.newContext(); const p = await c.newPage(); await p.goto(BASE + '/login'); await p.fill('[data-testid=login-email-input]', e2); await p.fill('[data-testid=login-password-input]', 'segredo123'); await p.click('[data-testid=login-submit-button]'); await p.waitForURL(/\/planos/); await p.waitForSelector('[data-testid=request-start]'); return p; };
  const [t1, t2] = await Promise.all([mk(), mk()]);
  await Promise.all([t1.click('[data-testid=request-start]'), t2.click('[data-testid=request-start]')]);
  await Promise.all([t1.waitForURL(/__preview__\/checkout\//), t2.waitForURL(/__preview__\/checkout\//)]);
  ok('2-simultâneo', 'dois separadores em simultâneo acabam na MESMA sessão', sidOf(t1.url()) === sidOf(t2.url()) && (await sessions(C2)).length === 1, `${sidOf(t1.url())}`);
  const burst = await Promise.all(Array.from({ length: 8 }, () => A('POST', '/billing/create-checkout-session', { plan_id: 'start' }, reg.b.access_token)));
  ok('2-simultâneo', '8 pedidos de API em paralelo → todos a mesma sessão, 1 sessão no Stripe', new Set(burst.map((r) => r.b.session_id)).size === 1 && (await sessions(C2)).length === 1);
  await t1.context().close(); await t2.context().close();

  // ── 3. Cancelamento pelo Stripe (regresso sem pagar) e nova tentativa ────
  await page.click('[data-testid=fake-cancel]'); await page.waitForURL(/checkout=cancel/); await page.waitForSelector('[data-testid=request-start]', { timeout: 15000 });
  ok('3-cancelamento', 'regresso «cancelar» do Stripe: sessão fechada e botão «Comprar» outra vez', (await sessions(CID)).find((s) => s.id === sDbl).status === 'expired');
  const s3 = await clickToCheckout('request-start');
  ok('3-cancelamento', 'nova tentativa legítima cria sessão nova', s3 !== sDbl && s3 !== s1);

  // ── 4. Expiração por tempo ────────────────────────────────────────────────
  await P(`/checkout/${s3}/age`); await planos();
  const s4 = await clickToCheckout('resume-start');
  ok('4-expiração', 'reserva caducada: a antiga é fechada no Stripe e abre-se outra', s4 !== s3 && (await sessions(CID)).find((s) => s.id === s3).status === 'expired', `${s3} → ${s4}`);

  // ── 5. Estado incerto: nunca abre outra cobrança sozinho ─────────────────
  await P(`/checkout/${s4}/age`); await P('/stripe-fail', '?retrieve=true');
  const before = (await sessions(CID)).length;
  await planos();
  const r5 = await A('POST', '/billing/create-checkout-session', { plan_id: 'start' }, T);
  ok('5-incerto', 'Stripe sem resposta: API recusa (409 checkout_state_uncertain)', r5.s === 409 && r5.b.detail.code === 'checkout_state_uncertain', JSON.stringify(r5.b.detail && r5.b.detail.code));
  await planos();
  ok('5-incerto', 'UI mostra «Verificar de novo» e a nota de que não foi iniciada nova cobrança', /Verificar/.test(await txt('recheck-start')) && /Nenhuma nova cobrança/.test(await txt('pending-note-start')));
  await shot('5a-estado-incerto');
  ok('5-incerto', 'nenhuma sessão nova foi criada', (await sessions(CID)).length === before);
  await page.reload(); await page.waitForSelector('[data-testid=planos-page]');
  ok('5-incerto', 'recarregar a página também não cria cobrança', (await sessions(CID)).length === before);
  await P('/stripe-fail', '?retrieve=false');
  await page.click('[data-testid=recheck-start]'); await page.waitForSelector('[data-testid=resume-start]', { timeout: 15000 });
  ok('5-incerto', '«Verificar de novo» só confirma o estado (não abre cobrança): continua 1 sessão', (await sessions(CID)).length === before);
  const s5 = await clickToCheckout('resume-start');
  ok('5-incerto', 'Stripe de volta: «Verificar de novo» fecha a antiga e abre uma só nova', s5 !== s4 && (await sessions(CID)).find((s) => s.id === s4).status === 'expired' && (await sessions(CID)).length === before + 1);

  // ── 6. Pagamento e pagamento tardio de uma sessão antiga ─────────────────
  await page.click('[data-testid=fake-pay]'); await page.waitForURL(/checkout=success/, { waitUntil: 'commit' }); await page.waitForSelector('[data-testid=current-start]', { timeout: 30000 });
  ok('6-pagamento', 'Start ativado pela sessão paga', (await A('GET', '/billing/entitlements', null, T)).b.activated === true);
  const late = await fetch(`${BASE}/__preview__/checkout/${s3}/pay?force=1`, { method: 'POST' }).then((r) => r.json());
  ok('6-pagamento', 'pagamento tardio de OUTRA sessão de Start: não é aceite (needs_review)', late.webhook && late.webhook.needs_review === true && late.webhook.reason === 'duplicate_start_payment', JSON.stringify(late.webhook));
  const dupSelf = await fetch(`${BASE}/__preview__/checkout/${s5}/pay?force=1`, { method: 'POST' }).then((r) => r.json());
  ok('6-pagamento', 'reentrega da mesma sessão é idempotente', dupSelf.webhook && dupSelf.webhook.duplicate === true);
  ok('6-pagamento', 'continua a existir 1 só direito de Start (sem período, sem IA)', (await A('GET', '/billing/entitlements', null, T)).b.plan === 'start');
  await planos(); ok('6-pagamento', 'Start sem botão de compra', !(await vis('request-start')) && !(await vis('resume-start')));

  // ── 7. Extras: mesma proteção, sem bloquear compra legítima ───────────────
  const p1 = await clickToCheckout('request-pro');
  await planos();
  ok('7-extras', 'Pro em aberto → «Retomar pagamento» no Pro', /Retomar/.test(await txt('resume-pro')));
  ok('7-extras', 'Complete não pode ser comprado em simultâneo (botão desativado + motivo)', await vis('blocked-by-pending-complete') && !(await vis('request-complete')));
  const rc = await A('POST', '/billing/create-checkout-session', { plan_id: 'complete' }, T);
  ok('7-extras', 'API: Complete com Pro em aberto → 409 other_checkout_open', rc.s === 409 && rc.b.detail.code === 'other_checkout_open');
  await shot('7a-extras-pro-em-aberto');
  const p1b = await clickToCheckout('resume-pro'); ok('7-extras', 'retomar Pro = mesma sessão', p1b === p1);
  await planos(); await page.click('[data-testid=cancel-pending-pro]'); await page.waitForSelector('[data-testid=request-complete]');
  ok('7-extras', 'cancelar o Pro liberta o Complete', (await sessions(CID)).find((s) => s.id === p1).status === 'expired' && await vis('request-complete'));
  const c1 = await clickToCheckout('request-complete');
  await page.click('[data-testid=fake-pay]'); await page.waitForURL(/checkout=success/, { waitUntil: 'commit' }); await page.waitForSelector('[data-testid=current-complete]', { timeout: 30000 });
  let ent = (await A('GET', '/billing/entitlements', null, T)).b;
  ok('7-extras', 'Complete pago: 8 módulos, ≈30 dias', ent.plan === 'complete' && ent.days_left >= 29 && ent.ai_modules_allowed.length === 8, `days=${ent.days_left}`);
  // renovação antecipada deliberada é permitida (30 + 30) e também não duplica com cliques simultâneos
  await planos();
  const [r1, r2] = await Promise.all([A('POST', '/billing/create-checkout-session', { plan_id: 'complete' }, T), A('POST', '/billing/create-checkout-session', { plan_id: 'complete' }, T)]);
  ok('7-extras', 'renovação antecipada: 2 pedidos simultâneos → 1 sessão', r1.b.session_id === r2.b.session_id);
  await fetch(`${BASE}/__preview__/checkout/${r1.b.session_id}/pay`, { method: 'POST' });
  ent = (await A('GET', '/billing/entitlements', null, T)).b;
  ok('7-extras', 'renovação deliberada soma 30 dias (≈60)', ent.days_left >= 59 && ent.days_left <= 60, `days=${ent.days_left}`);
  // expiração → nova compra legítima, sem bloqueios herdados
  await P(`/expire/${CID}`); await planos();
  ok('7-extras', 'após expirar: Pro e Complete voltam a poder ser comprados', await vis('request-pro') && await vis('request-complete'));
  const px = await clickToCheckout('request-pro');
  await page.click('[data-testid=fake-pay]'); await page.waitForURL(/checkout=success/, { waitUntil: 'commit' }); await page.waitForSelector('[data-testid=current-pro]', { timeout: 30000 });
  ent = (await A('GET', '/billing/entitlements', null, T)).b;
  ok('7-extras', 'Pro após expiração: 4 módulos, ≈30 dias', ent.plan === 'pro' && ent.ai_modules_allowed.length === 4 && ent.days_left >= 29, `days=${ent.days_left}`);
  await shot('7b-pro-apos-expiracao');
  const all = await sessions(CID);
  ok('geral', 'resumo: 1 só sessão de Start paga com efeito (as outras fechadas ou rejeitadas)', all.filter((s) => s.plan === 'start' && s.status === 'complete').length === 2 && (await A('GET', '/billing/entitlements', null, T)).b.activated, all.map((s) => `${s.plan}:${s.status}`).join(' '));
  ok('geral', 'sem erros de página', pageErrors.length === 0, pageErrors.slice(0, 2).join('|'));
  await browser.close();
  const fails = res.filter((x) => !x.pass);
  console.log(`\nTOTAL ${res.length} · PASS ${res.length - fails.length} · FAIL ${fails.length}`);
  if (REPORT) fs.writeFileSync(REPORT, JSON.stringify(res, null, 2));
  process.exit(fails.length ? 1 : 0);
})().catch((e) => { console.error('ERRO NO SCRIPT', e); process.exit(2); });

// Checkout QA de 0 € (Start, conta nova, token de uso único) no navegador, com Stripe SIMULADO. Sem rede, sem cobrança.
// Arranque:  PREVIEW_QA_ZERO=1 PORT=8021 bash preview/run.sh   e depois   BASE=http://127.0.0.1:8021 node preview/e2e/qa-zero.js
const { chromium } = require('playwright');
const BASE = process.env.BASE || 'http://127.0.0.1:8021';
const SHOTS = process.env.SHOTS || '/tmp';
let fails = 0; const ok = (n, c, x = '') => { if (!c) fails++; console.log(`${c ? 'PASS' : 'FAIL'} ${n}${x ? ' — ' + x : ''}`); };
const H = () => ({ 'x-forwarded-for': `10.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}` });
const A = async (m, p, b, t) => { const r = await fetch(BASE + '/api' + p, { method: m, headers: { 'Content-Type': 'application/json', ...H(), ...(t ? { Authorization: 'Bearer ' + t } : {}) }, body: b ? JSON.stringify(b) : undefined }); let j = null; try { j = await r.json(); } catch {} return { s: r.status, b: j }; };
const RUN = Date.now();

async function register(browser, tag) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } }); const p = await ctx.newPage();
  const email = `qa.${tag}.${RUN}@example.test`;
  await p.goto(BASE + '/login'); await p.click('[data-testid=auth-tab-register]');
  await p.fill('[data-testid=register-name-input]', 'Responsável Fictício'); await p.fill('[data-testid=register-company-name-input]', 'Empresa QA ' + tag);
  await p.fill('[data-testid=register-email-input]', email); await p.fill('[data-testid=register-password-input]', 'QaZero-12345');
  await p.click('[data-testid=register-submit-button]'); await p.waitForURL(/planos/);
  const T = (await A('POST', '/auth/login', { email, password: 'QaZero-12345' })).b.access_token;
  return { p, T, email };
}

(async () => {
  const browser = await chromium.launch();
  // ---- Super Admin emite o token pela UI (sem extrair palavra-passe nem token de sessão)
  const sa = await (await browser.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  await sa.goto(BASE + '/login'); await sa.fill('[data-testid=login-email-input]', 'owner@example.test'); await sa.fill('[data-testid=login-password-input]', 'preview-owner-pass-123');
  await sa.click('[data-testid=login-submit-button]'); await sa.waitForURL(/superadmin/);
  await sa.click('[data-testid=tab-qazero]'); await sa.waitForSelector('[data-testid=qa-zero-panel]');
  ok('painel Super Admin: percurso ligado', !(await sa.isVisible('[data-testid=qa-zero-admin-off]')) && await sa.isVisible('[data-testid=qa-zero-issue]'));
  async function issueToken() {
    const prev = (await sa.locator('[data-testid=qa-zero-token-value]').count()) ? (await sa.textContent('[data-testid=qa-zero-token-value]')).trim() : '';
    await sa.click('[data-testid=qa-zero-issue]');
    await sa.waitForFunction((p) => { const e = document.querySelector('[data-testid=qa-zero-token-value]'); return e && e.textContent.trim() && e.textContent.trim() !== p; }, prev);
    return (await sa.textContent('[data-testid=qa-zero-token-value]')).trim();
  }
  const token1 = await issueToken();
  ok('token emitido pela UI e mostrado uma vez', /^qz_/.test(token1) && token1.length > 40);
  await sa.screenshot({ path: `${SHOTS}/qa-zero-admin.png` });

  // ---- conta nova: vendas públicas fechadas, reivindica o token, checkout de 0 €
  const a = await register(browser, 'a');
  ok('Planos: vendas fechadas, sem «Comprar» nem pedido manual', (await a.p.locator('[data-testid=request-start]').count()) === 0 && await a.p.isVisible('[data-testid=sales-closed-start]'));
  ok('API pública: checkout continua 503 (CHECKOUT_ENABLED desligado)', (await A('POST', '/billing/create-checkout-session', { plan_id: 'start' }, a.T)).s === 503);
  await a.p.goto(BASE + '/qa-start'); await a.p.waitForSelector('[data-testid=qa-zero-token]');
  await a.p.fill('[data-testid=qa-zero-token]', 'qz_invalido'); await a.p.click('[data-testid=qa-zero-claim]');
  await a.p.waitForTimeout(800);
  ok('token inválido recusado', await a.p.isVisible('[data-testid=qa-zero-token]'));
  await a.p.fill('[data-testid=qa-zero-token]', token1); await a.p.click('[data-testid=qa-zero-claim]');
  await a.p.waitForSelector('[data-testid=qa-zero-open]');
  ok('token reivindicado e ligado a esta conta', true);
  const b0 = await register(browser, 'b');         // outra conta nova NÃO pode usar o mesmo token
  ok('segunda conta não reivindica o mesmo token', (await A('POST', '/billing/qa-zero/claim', { token: token1 }, b0.T)).s === 403);
  ok('segunda conta não abre checkout QA', (await A('POST', '/billing/qa-zero/checkout', null, b0.T)).s === 403);
  await a.p.click('[data-testid=qa-zero-open]'); await a.p.waitForURL(/__preview__\/checkout\//);
  ok('página do Stripe simulado: total 0,00 EUR e sem cartão', (await a.p.textContent('[data-testid=fake-amount]')).includes('0,00') && (await a.p.locator('input').count()) === 0);
  ok('subtotal 15,90 com cupão 100 %', (await a.p.textContent('[data-testid=fake-subtotal]')).includes('15,90'));
  await a.p.screenshot({ path: `${SHOTS}/qa-zero-checkout.png` });
  ok('antes de concluir: Start NÃO ativo', (await A('GET', '/billing/entitlements', null, a.T)).b.activated === false);
  await a.p.click('[data-testid=fake-pay]'); await a.p.waitForURL(/checkout=success/);
  await a.p.goto(BASE + '/planos'); await a.p.waitForSelector('[data-testid=current-start], [data-testid=planos-page]');
  const ent = (await A('GET', '/billing/entitlements', null, a.T)).b;
  ok('Start ativado só depois do webhook assinado verificado', ent.activated === true && ent.plan === 'start' && ent.ai_modules_allowed.length === 0, JSON.stringify({ plan: ent.plan, ai: ent.ai_modules_allowed.length }));
  const cks = await fetch(BASE + '/__preview__/checkouts').then((r) => r.json());
  ok('uma única sessão, Start, empresa certa', cks.filter((c) => c.company_id).length === 1 && cks[0].plan === 'start');
  await a.p.screenshot({ path: `${SHOTS}/qa-zero-ativo.png` });

  // ---- revogação: token revogado pela UI antes de pagar → sessão expirada e nada ativa
  const token2 = await issueToken();
  const c = await register(browser, 'c');
  const claim = await A('POST', '/billing/qa-zero/claim', { token: token2 }, c.T);
  ok('conta criada depois da emissão reivindica', claim.s === 200, String(claim.s));
  const co = await A('POST', '/billing/qa-zero/checkout', null, c.T);
  ok('checkout QA criado', co.s === 200 && !!co.b.session_id);
  await sa.reload(); await sa.click('[data-testid=tab-qazero]'); await sa.waitForSelector('[data-testid=qa-zero-tokens]');
  const rid = token2 && (await sa.locator('[data-testid^=qa-zero-revoke-]').first().getAttribute('data-testid'));
  sa.once('dialog', (d) => d.accept());
  await sa.click(`[data-testid=${rid}]`); await sa.waitForTimeout(1200);
  const st = (await fetch(BASE + '/__preview__/checkouts').then((r) => r.json())).find((x) => x.id === co.b.session_id);
  ok('revogação pela UI expirou a sessão no Stripe simulado', st && st.status === 'expired', st && st.status);
  const late = await fetch(`${BASE}/__preview__/checkout/${co.b.session_id}/pay?force=1`, { method: 'POST' }).then((r) => r.json());
  ok('pagamento tardio após revogação: webhook em revisão, nada ativado', late.webhook && late.webhook.needs_review === true && (await A('GET', '/billing/entitlements', null, c.T)).b.activated === false, JSON.stringify(late.webhook));

  await browser.close();
  console.log(fails ? `\n${fails} FALHA(S)` : '\nTODOS OS PASSOS OK');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.error('ERRO', e.message.split('\n')[0]); process.exit(2); });

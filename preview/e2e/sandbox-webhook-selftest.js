// Auto-teste LOCAL da rota real do webhook em modo sandbox (não fala com o Stripe): assina eventos com o MESMO
// segredo da prévia (STRIPE_WEBHOOK_SECRET, que a prévia já tem) e confirma assinatura, ativação, idempotência e eventos ignorados.
// Uso: STRIPE_WEBHOOK_SECRET=whsec_… BASE=http://127.0.0.1:8001 node sandbox-webhook-selftest.js   (empresa fictícia nova)
const crypto = require('crypto');
const BASE = process.env.BASE || 'http://127.0.0.1:8001';
const WH = process.env.STRIPE_WEBHOOK_SECRET || '';
if (!WH.startsWith('whsec_')) { console.error('Defina STRIPE_WEBHOOK_SECRET (o mesmo da prévia).'); process.exit(2); }
let fails = 0; const ok = (n, c, x = '') => { if (!c) fails++; console.log(`${c ? 'PASS' : 'FAIL'} ${n}${x ? ' — ' + x : ''}`); };
const J = async (m, p, b, t, h = {}) => { const r = await fetch(BASE + p, { method: m, headers: { 'Content-Type': 'application/json', ...(t ? { Authorization: 'Bearer ' + t } : {}), ...h }, body: typeof b === 'string' ? b : b ? JSON.stringify(b) : undefined }); let j = null; try { j = await r.json(); } catch {} return { s: r.status, b: j }; };
const sign = (payload, secret = WH) => { const t = Math.floor(Date.now() / 1000); return `t=${t},v1=${crypto.createHmac('sha256', secret).update(`${t}.${payload}`).digest('hex')}`; };
const hook = (ev, secret) => { const body = JSON.stringify(ev); return J('POST', '/api/billing/webhook', body, null, { 'stripe-signature': sign(body, secret) }); };
(async () => {
  const email = `selftest.${Date.now()}@example.test`;
  const reg = await J('POST', '/api/auth/register', { name: 'Fictício', email, password: 'Selftest-12345', company_name: 'Empresa Selftest' });
  const T = reg.b.access_token, CID = reg.b.company_id;
  const sid = 'cs_test_selftest_' + Date.now();
  const ev = (type, plan, amount, extra = {}) => ({ id: 'evt_' + sid + type, object: 'event', type, livemode: false, data: { object: { id: sid, object: 'checkout.session', livemode: false, payment_status: 'paid', amount_total: amount, currency: 'eur', metadata: { company_id: CID, plan }, ...extra } } });
  ok('sem assinatura → 400', (await J('POST', '/api/billing/webhook', JSON.stringify(ev('checkout.session.completed', 'start', 1590)))).s === 400);
  ok('assinatura de outro segredo → 400', (await hook(ev('checkout.session.completed', 'start', 1590), 'whsec_outro')).s === 400);
  ok('evento não suportado → 200 ignorado', (await hook({ id: 'evt_x', object: 'event', type: 'customer.created', livemode: false, data: { object: { id: 'cus_x' } } })).b.ignored === 'customer.created');
  ok('valor errado → needs_review, nada ativado', (await hook(ev('checkout.session.completed', 'start', 100))).b.needs_review === true && (await J('GET', '/api/billing/entitlements', null, T)).b.activated !== true);
  const sid3 = sid + '_ok'; const good = { id: 'evt_' + sid3, object: 'event', type: 'checkout.session.completed', livemode: false, data: { object: { id: sid3, object: 'checkout.session', livemode: false, payment_status: 'paid', amount_total: 1590, currency: 'eur', metadata: { company_id: CID, plan: 'start' } } } };
  ok('Start 15,90 € pago e assinado → ativado', (await hook(good)).b.activated === 'start' && (await J('GET', '/api/billing/entitlements', null, T)).b.activated === true);
  ok('reentrega do mesmo evento → idempotente', (await hook(good)).b.duplicate === true);
  const late = { ...good, id: 'evt_dup', data: { object: { ...good.data.object, id: sid3 + '_2' } } };
  ok('2.º pagamento de Start (outra sessão) → needs_review, sem dupla ativação', (await hook(late)).b.needs_review === true);
  console.log(fails ? `\n${fails} falha(s)` : '\nTudo OK'); process.exit(fails ? 1 : 0);
})();

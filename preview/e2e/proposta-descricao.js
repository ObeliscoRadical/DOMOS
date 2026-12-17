// Descrição da proposta (PDF + cartão + página pública de assinatura) para pintura, eletricidade e demo. Nada é enviado (só se lê a OUTBOX local).
// Uso: BASE=http://127.0.0.1:8012 node proposta-descricao.js     (precisa de pdftotext)
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const BASE = process.env.BASE || 'http://127.0.0.1:8001';
const NEUTRAL = 'Proposta de serviços. Valores em euros, IVA não incluído.';
let fails = 0; const ok = (n, c, x = '') => { if (!c) fails++; console.log(`${c ? 'PASS' : 'FAIL'} ${n}${x ? ' — ' + x : ''}`); };
const H = () => ({ 'x-forwarded-for': `10.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}` });
const A = async (m, p, b, t) => { const r = await fetch(BASE + '/api' + p, { method: m, headers: { 'Content-Type': 'application/json', ...H(), ...(t ? { Authorization: 'Bearer ' + t } : {}) }, body: b ? JSON.stringify(b) : undefined }); let j = null; try { j = await r.json(); } catch {} return { s: r.status, b: j }; };
const outbox = async () => JSON.stringify(await (await fetch(BASE + '/__preview__/outbox')).json());
const pdfText = (file) => execFileSync('pdftotext', ['-layout', file, '-'], { encoding: 'utf8' }).replace(/\s+/g, ' ');
(async () => {
  const owner = (await A('POST', '/auth/login', { email: 'owner@example.test', password: 'preview-owner-pass-123' })).b.access_token;
  const mk = async (tag, activities, item) => {
    const email = `${tag}-${Math.random().toString(36).slice(2, 7)}@example.test`;
    const r = (await A('POST', '/auth/register', { name: 'Resp Ficticio', email, password: 'segredo123', company_name: `Empresa ${tag}`, activities })).b;
    await A('PUT', `/superadmin/companies/${r.company_id}/plan`, { plan: 'start' }, owner);
    const b = (await A('POST', '/budgets', { title: item.title, client_name: 'Cliente Fictício', items: [item.row] }, r.access_token)).b;
    const props = (await A('POST', `/budgets/${b.id}/generate-proposals`, {}, r.access_token)).b;
    return { email, password: 'segredo123', tok: r.access_token, props };
  };
  const paint = await mk('pintura', ['pintura'], { title: 'TESTE — Pintura de sala', row: { category: 'Pintura', name: 'Pintura de sala', unit: 'm²', quantity: 20, unit_cost: 4, margin: 1.0 } });
  const elec = await mk('eletrica', ['eletricidade'], { title: 'TESTE — Quadro elétrico', row: { category: 'Quadros & Proteções', name: 'Quadro elétrico DIN', unit: 'un', quantity: 1, unit_cost: 80, margin: 0.5 } });
  const demoC = (await A('POST', '/superadmin/demos', {}, owner)).b;
  const dtok = (await A('POST', '/auth/login', { email: demoC.email, password: demoC.password })).b.access_token;
  const db = (await A('POST', '/budgets', { title: 'TESTE DEMO — Pintura de sala', client_name: 'Cliente Fictício', items: [{ category: 'Pintura', name: 'Pintura de sala', unit: 'm²', quantity: 20, unit_cost: 4, margin: 1.0 }] }, dtok)).b;
  const demo = { email: demoC.email, password: demoC.password, props: (await A('POST', `/budgets/${db.id}/generate-proposals`, {}, dtok)).b, tok: dtok };
  ok('API: pintura, elétrica e demo — descrições certas', paint.props.every((p) => p.description === NEUTRAL) && elec.props.every((p) => /elétricos e de telecomunicações/.test(p.description)) && demo.props.every((p) => p.description === NEUTRAL));
  const before = await outbox();
  const browser = await chromium.launch();
  for (const [name, who, expectNeutral] of [['pintura', paint, true], ['eletricidade', elec, false], ['demo (pintura)', demo, true]]) {
    const p = await (await browser.newContext({ viewport: { width: 1280, height: 1000 }, acceptDownloads: true })).newPage();
    await p.goto(BASE + '/login'); await p.fill('[data-testid=login-email-input]', who.email); await p.fill('[data-testid=login-password-input]', who.password);
    await p.click('[data-testid=login-submit-button]'); await p.waitForURL((u) => !/login/.test(u.pathname), { timeout: 20000 });
    await p.goto(BASE + '/propostas'); await p.waitForTimeout(2000);
    const basic = who.props.find((x) => x.tier === 'basico');
    const card = await p.textContent('body');
    ok(`${name}: cartão da proposta`, expectNeutral ? !/serviços elétricos/.test(card) && card.includes('Proposta de serviços. Valores em euros') : /serviços elétricos e de telecomunicações/.test(card));
    const btn = p.locator(`[data-testid="export-pdf-${basic.id}"]`);
    const [dl] = await Promise.all([p.waitForEvent('download', { timeout: 25000 }).catch(() => null), btn.first().click()]);
    let t = ''; if (dl) { const f = await dl.path(); ok(`${name}: PDF válido`, fs.readFileSync(f).slice(0, 4).toString() === '%PDF'); t = pdfText(f); }
    ok(`${name}: PDF com a descrição correta`, !!dl && (expectNeutral ? !/serviços elétricos/.test(t) && !/Garantia de 2 anos/.test(t) && t.includes('Proposta de serviços. Valores em euros') : /serviços elétricos e de telecomunicações/.test(t)), t.slice(0, 0));
    ok(`${name}: PDF inclui o item e o valor`, expectNeutral ? /Pintura de sala/.test(t) && /160,00/.test(t) : /Quadro/.test(t));
    // página pública de assinatura (só leitura; não se assina nem se envia)
    const tok = (await A('POST', `/proposals/${basic.id}/sign-link`, {}, who.tok)).b.token;
    const sp = await (await browser.newContext()).newPage();
    await sp.goto(`${BASE}/public/sign/${tok}`); await sp.waitForTimeout(2500);
    const sign = await sp.textContent('body');
    ok(`${name}: página de assinatura`, expectNeutral ? !/serviços elétricos/.test(sign) && sign.includes('Proposta de serviços. Valores em euros') : /serviços elétricos e de telecomunicações/.test(sign));
    await sp.close(); await p.close();
  }
  ok('nada foi enviado (OUTBOX local inalterada)', (await outbox()) === before);
  await browser.close();
  console.log(fails ? `FALHAS: ${fails}` : 'Tudo OK'); process.exit(fails ? 1 : 0);
})();

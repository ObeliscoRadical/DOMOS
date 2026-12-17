import { useCallback, useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';
import { Check, Sparkles, Lock, Loader2, CalendarClock, ShieldCheck, Info } from 'lucide-react';
import { toast } from 'sonner';
import api from '../lib/api';
import { useEntitlements } from '../contexts/EntitlementsContext';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';

export const DEMO_PLANS_NOTICE = 'Esta conta é apenas de demonstração. Para aderir ao Domus, crie uma conta nova com o seu e-mail e escolha o plano pretendido. Os dados da demonstração não são transferidos.';

// Funcionalidades do Start: todas existentes no código e que funcionam sem chamar IA.
const START_FEATURES = [
  'Orçamento manual com catálogo de materiais, mão de obra e cálculo automático de preços e margens',
  'Propostas com assinatura digital e exportação/importação de orçamentos em Excel',
  'Clientes, agenda, obras e pedidos de serviço',
  'Despesas e faturas com registo manual',
  'Materiais, stock e movimentos de armazém',
  'Importação de extratos bancários em CSV, Excel ou OFX, sem IA',
];

const PLAN_ORDER = ['start', 'pro', 'complete'];

const fmtDate = (iso) => {
  if (!iso) return '—';
  try { return new Date(iso).toLocaleDateString('pt-PT'); } catch { return iso; }
};

function ModuleRow({ module, locked }) {
  const Icon = locked ? Lock : Check;
  return (
    <li className="flex gap-3" data-testid={`module-${module.key}`}>
      <span className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full ${locked ? 'bg-zinc-800 text-zinc-500' : 'bg-yellow-400/15 text-yellow-400'}`}>
        <Icon size={12} />
      </span>
      <div>
        <p className={`text-sm font-semibold ${locked ? 'text-zinc-400' : 'text-white'}`}>
          {module.name} <span className="ml-1 text-[10px] font-black uppercase tracking-wider text-yellow-400/90">IA</span>
        </p>
        {module.benefit && <p className="text-xs text-zinc-400 leading-relaxed mt-0.5">{module.benefit}</p>}
      </div>
    </li>
  );
}

export default function PlanosPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { user, logout } = useAuth();
  const isDemo = Boolean(user && user.is_demo);      // o servidor também recusa qualquer compra de uma demonstração
  const [leaveOpen, setLeaveOpen] = useState(false);
  const demoExpiry = (() => {
    const d = isDemo && user.demo_expires_at ? new Date(user.demo_expires_at) : null;
    if (!d || Number.isNaN(d.getTime())) return null;
    return { local: d.toLocaleString('pt-PT', { dateStyle: 'full', timeStyle: 'short' }), utc: d.toISOString().slice(0, 16).replace('T', ' ') };
  })();
  const { refreshEntitlements, trackEvent } = useEntitlements();
  const [plans, setPlans] = useState([]);
  const [subData, setSubData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(null);
  const [payOn, setPayOn] = useState(false);          // há compra NOVA (CHECKOUT_ENABLED no servidor)
  const [sbxCoupons, setSbxCoupons] = useState(false);   // SÓ sandbox local de testes (o servidor só o anuncia aí)
  const [couponCode, setCouponCode] = useState('');
  const [reconOn, setReconOn] = useState(false);        // verificar/cancelar compras já iniciadas (independente da flag)
  const [pending, setPending] = useState([]);   // compras em aberto (retomar / cancelar / a confirmar)

  const fetchData = useCallback(async () => {
    try {
      const [plansRes, subRes] = await Promise.all([api.get('/billing/plans'), api.get('/billing/subscription')]);
      setPlans(plansRes.data?.plans || []);
      setPayOn(Boolean(plansRes.data?.online_payments_enabled));
      setReconOn(Boolean(plansRes.data?.payments_reconciliation_enabled));
      setSbxCoupons(Boolean(plansRes.data?.sandbox_coupons));
      setSubData(subRes.data);
      setPending(subRes.data?.pending_checkouts || []);
      if (!isDemo) trackEvent('plan_viewed', subRes.data?.subscription?.plan, null);
    } catch {
      toast.error('Não foi possível carregar os planos.');
    } finally {
      setLoading(false);
    }
  }, [trackEvent, isDemo]);

  useEffect(() => { fetchData(); }, [fetchData]);

  // Regresso do Stripe: o webhook pode demorar alguns segundos a ativar o plano.
  const checkout = searchParams.get('checkout');
  useEffect(() => {
    if (isDemo) return undefined;      // numa demonstração nunca se tratam regressos de pagamento
    if (checkout === 'cancel') {
      // regresso sem pagar: fecha a sessão no Stripe para que a nova tentativa seja limpa (se falhar, fica retomável)
      toast.info('Pagamento cancelado. Nada foi cobrado.');
      api.post('/billing/cancel-checkout', {}).catch(() => {}).finally(() => fetchData());
      return undefined;
    }
    if (checkout !== 'success') return undefined;
    toast.success('Pagamento recebido. A ativar o seu plano…');
    let tries = 0;
    const t = setInterval(async () => {
      tries += 1;
      await fetchData();
      await refreshEntitlements?.();
      if (tries >= 10) clearInterval(t);
    }, 3000);
    return () => clearInterval(t);
  }, [checkout, isDemo]); // eslint-disable-line react-hooks/exhaustive-deps

  const sub = subData?.subscription || {};
  const activated = Boolean(sub.activated);
  const currentPlan = activated ? sub.plan : null;       // plano efetivo (Start após expirar)
  const expired = Boolean(sub.expired) && !isDemo;
  const requestedPlan = sub.activation_requested_plan;
  const required = searchParams.get('required') === 'true' && !activated && !isDemo;

  const errText = (err, fallback) => {
    const d = err?.response?.data?.detail;
    return (d && typeof d === 'object' ? d.message : d) || fallback;
  };

  // «Criar conta para aderir»: termina só a sessão deste dispositivo (a demonstração NÃO é revogada) e abre o registo.
  const leaveToRegister = async () => {
    setLeaveOpen(false);
    await logout();
    // a rota protegida redireciona para /login ao perder a sessão; o destino com registo é aplicado logo a seguir
    setTimeout(() => navigate('/login?modo=registo&origem=demo', { replace: true }), 0);
  };

  const requestActivation = async (planId) => {
    if (busy || isDemo) return;   // impede cliques/ações simultâneas: o servidor também retoma a mesma sessão
    setBusy(planId);
    try {
      if (payOn) {
        const code = sbxCoupons ? couponCode.trim() : '';
        const { data: co } = await api.post('/billing/create-checkout-session', code ? { plan_id: planId, coupon_code: code } : { plan_id: planId });
        if (co?.url) { window.location.assign(co.url); return; }
      }
      const { data } = await api.post('/billing/request-activation', { plan_id: planId });
      toast.success(data?.message || 'Pedido registado.');
      await fetchData();
    } catch (err) {
      toast.error(errText(err, 'Não foi possível registar o pedido.'));
      await fetchData();   // o estado da compra em aberto pode ter mudado
    } finally {
      setBusy(null);
    }
  };

  // «Verificar de novo»: reconcilia a compra em aberto SEM abrir outra (o servidor audita cada verificação)
  const verifyPending = async (planId) => {
    if (busy) return;
    setBusy(planId);
    try {
      const { data } = await api.post('/billing/verify-checkout', { plan_id: planId });
      const out = (data?.results || [])[0]?.outcome;
      if (out === 'released') toast.success('Verificado: a compra anterior não foi concluída. Pode comprar de novo.');
      else if (out === 'ready') toast.success('Compra encontrada. Pode retomar o pagamento.');
      else if (out === 'paid') toast.info('O pagamento já foi concluído e está a ser confirmado. Não será cobrado outra vez.');
      else toast.info('Ainda não foi possível confirmar. Nada foi cobrado de novo; volte a verificar daqui a pouco.');
    } catch (err) {
      toast.error(errText(err, 'Não foi possível verificar agora. Nada foi cobrado de novo.'));
    } finally {
      await fetchData();
      setBusy(null);
    }
  };

  const cancelPending = async (planId) => {
    if (busy) return;
    setBusy(`cancel-${planId}`);
    try {
      await api.post('/billing/cancel-checkout', { plan_id: planId });
      toast.success('Compra cancelada. Nada foi cobrado.');
    } catch (err) {
      toast.error(errText(err, 'Não foi possível confirmar o cancelamento. Nada foi cobrado de novo.'));
    } finally {
      await fetchData();
      setBusy(null);
    }
  };

  const backToStart = async () => {
    if (!window.confirm('Voltar ao Domus Start? Os módulos de IA ficam bloqueados; os seus dados mantêm-se.')) return;
    setBusy('downgrade');
    try {
      const { data } = await api.post('/billing/downgrade', { target_plan: 'start', reason: 'Pedido na página de planos' });
      toast.success(data?.message || 'Plano atualizado.');
      await fetchData();
      await refreshEntitlements();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Não foi possível alterar o plano.');
    } finally {
      setBusy(null);
    }
  };

  if (loading) {
    return <div className="flex h-96 items-center justify-center"><Loader2 className="h-8 w-8 animate-spin text-yellow-400" /></div>;
  }

  const byId = Object.fromEntries(plans.map((p) => [p.id, p]));
  const allAiModules = (byId.complete?.ai_module_details || []);
  const proKeys = new Set((byId.pro?.ai_module_details || []).map((m) => m.key));

  const pendingUI = (plan) => {
    const isStartBase = plan.id === 'start';
    const mine = pending.find((p) => p.plan === plan.id);
    const otherExtra = !isStartBase ? pending.find((p) => p.plan !== plan.id && p.plan !== 'start') : null;
    if (reconOn && mine && ['paid_pending', 'uncertain', 'creating'].includes(mine.state)) {
      return (
        <div data-testid={`pending-${plan.id}`} className="space-y-2">
          <Button data-testid={`recheck-${plan.id}`} variant="outline" disabled={!!busy} onClick={() => verifyPending(plan.id)} className="w-full h-12 rounded-xl border-zinc-700 text-zinc-200">
            {busy === plan.id ? <Loader2 className="h-4 w-4 animate-spin" /> : (mine.state === 'paid_pending' ? 'A confirmar o pagamento…' : 'Verificar de novo')}
          </Button>
          <p data-testid={`pending-note-${plan.id}`} className="text-center text-xs text-amber-300">
            {mine.state === 'paid_pending'
              ? 'O pagamento já foi concluído e está a ser confirmado. Não será cobrado outra vez.'
              : mine.state === 'creating'
                ? 'Não foi possível confirmar se o pagamento chegou a ser criado. Nenhuma nova cobrança foi iniciada: carregue em «Verificar de novo».'
                : 'Não foi possível confirmar o estado da compra anterior. Nenhuma nova cobrança foi iniciada.'}
          </p>
          {mine.last_check?.at && (
            <p data-testid={`pending-audit-${plan.id}`} className="text-center text-[11px] text-zinc-500">
              Última verificação: {new Date(mine.last_check.at).toLocaleTimeString('pt-PT', { hour: '2-digit', minute: '2-digit' })} · {mine.checks || 1} {Number(mine.checks) === 1 ? 'verificação' : 'verificações'}
            </p>
          )}
        </div>
      );
    }
    if (reconOn && mine) {
      return (
        <div data-testid={`pending-${plan.id}`} className="space-y-2">
          <Button data-testid={`resume-${plan.id}`} disabled={!!busy} onClick={() => requestActivation(plan.id)}
            className={`w-full h-12 rounded-xl font-black text-sm ${plan.is_popular ? 'bg-yellow-400 text-zinc-950 hover:bg-yellow-500' : 'bg-zinc-800 text-white hover:bg-zinc-700'}`}>
            {busy === plan.id ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Retomar pagamento'}
          </Button>
          <button data-testid={`cancel-pending-${plan.id}`} disabled={!!busy} onClick={() => cancelPending(plan.id)} className="block w-full text-center text-xs text-zinc-400 underline hover:text-zinc-200">
            Cancelar esta compra
          </button>
        </div>
      );
    }
    if (reconOn && otherExtra) {
      return (
        <div data-testid={`blocked-by-pending-${plan.id}`} className="space-y-2">
          <Button disabled className="w-full h-12 rounded-xl font-black text-sm bg-zinc-800 text-zinc-500">Comprar</Button>
          <p className="text-center text-xs text-zinc-400">Tem uma compra do Domus {otherExtra.plan === 'pro' ? 'Pro' : 'Complete'} em aberto. Retome-a ou cancele-a primeiro.</p>
        </div>
      );
    }
    return null;
  };

  const ctaFor = (plan) => {
    if (isDemo) {
      return (
        <div data-testid={`demo-cta-${plan.id}`} className="rounded-xl border border-zinc-700 bg-zinc-800/60 py-3 text-center text-sm font-bold text-zinc-400" aria-disabled="true">
          Indisponível na demonstração
        </div>
      );
    }
    const isCurrent = currentPlan === plan.id && !expired;
    const isStartBase = plan.id === 'start';
    if (isCurrent && !isStartBase) {
      return (
        <div className="space-y-2">
          <div data-testid={`current-${plan.id}`} className="flex items-center justify-center gap-2 rounded-xl border border-emerald-500/40 bg-emerald-500/10 py-3 text-sm font-bold text-emerald-300">
            <ShieldCheck size={16} /> Plano atual · termina a {fmtDate(sub.current_period_end)}
          </div>
          {pendingUI(plan) || (
            <Button data-testid={`renew-${plan.id}`} variant="outline" disabled={!!busy} onClick={() => requestActivation(plan.id)} className="w-full rounded-xl border-zinc-700 text-zinc-200">
              {busy === plan.id ? <Loader2 className="h-4 w-4 animate-spin" /> : (payOn ? 'Renovar por 30 dias' : 'Pedir renovação (manual)')}
            </Button>
          )}
        </div>
      );
    }
    if (isCurrent && isStartBase) {
      return (
        <div data-testid="current-start" className="flex items-center justify-center gap-2 rounded-xl border border-emerald-500/40 bg-emerald-500/10 py-3 text-sm font-bold text-emerald-300">
          <ShieldCheck size={16} /> {sub.stored_plan && sub.stored_plan !== 'start' ? 'Acesso Start ativo' : 'Plano atual'}
        </div>
      );
    }
    if (isStartBase && activated) {
      return (
        <div data-testid="current-start" className="flex items-center justify-center gap-2 rounded-xl border border-emerald-500/40 bg-emerald-500/10 py-3 text-sm font-bold text-emerald-300">
          <ShieldCheck size={16} /> Start ativo (pagamento único)
        </div>
      );
    }
    if (!isStartBase && !activated) {
      // Pro/Complete são extras do Start: sem o Start pago não há ação possível, só cadeado e motivo.
      return (
        <div data-testid={`locked-${plan.id}`} className="space-y-2">
          <div className="flex items-center justify-center gap-2 rounded-xl border border-zinc-700 bg-zinc-800/60 py-3 text-sm font-bold text-zinc-400" aria-disabled="true">
            <Lock size={16} /> Bloqueado
          </div>
          <p data-testid={`locked-reason-${plan.id}`} className="text-center text-xs text-zinc-400">
            Disponível depois de ativar o Domus Start (15,90 €, pagamento único).
          </p>
        </div>
      );
    }
    const pendingNode = pendingUI(plan);
    if (pendingNode) return pendingNode;
    const alreadyAsked = !payOn && requestedPlan === plan.id;
    return (
      <Button
        data-testid={`request-${plan.id}`}
        disabled={!!busy || alreadyAsked}
        onClick={() => requestActivation(plan.id)}
        className={`w-full h-12 rounded-xl font-black text-sm ${plan.is_popular ? 'bg-yellow-400 text-zinc-950 hover:bg-yellow-500' : 'bg-zinc-800 text-white hover:bg-zinc-700'}`}
      >
        {busy === plan.id ? <Loader2 className="h-4 w-4 animate-spin" /> : alreadyAsked ? 'Pedido registado' : expired && plan.id === sub.stored_plan ? (payOn ? 'Renovar' : 'Pedir renovação') : (payOn ? 'Comprar' : 'Pedir ativação')}
      </Button>
    );
  };

  return (
    <div data-testid="planos-page" className="min-h-screen bg-zinc-950 p-4 sm:p-8 text-zinc-100 max-w-7xl mx-auto space-y-10">
      {sbxCoupons && !isDemo && (
        <div data-testid="sandbox-coupon-box" className="rounded-2xl border border-sky-400/40 bg-sky-400/10 p-4 text-sm text-sky-100">
          <p className="font-bold">Ambiente de testes (sandbox) — sem dinheiro real</p>
          <p className="mt-1 text-xs text-sky-200">Cole o código de teste do plano que vai comprar (um código por plano, de uso único) e carregue em «Comprar». Deixe vazio para pagar com o cartão de teste do Stripe.</p>
          <input data-testid="sandbox-coupon-input" value={couponCode} onChange={(e) => setCouponCode(e.target.value)} placeholder="SBX-START-…"
                 autoComplete="off" spellCheck={false} className="mt-2 w-full max-w-md rounded-lg border border-sky-400/40 bg-zinc-950 px-3 py-2 font-mono text-sm text-zinc-100" />
        </div>
      )}
      {isDemo && (
        <div data-testid="demo-plans-notice" role="alert" className="rounded-3xl border border-yellow-400/50 bg-yellow-400/10 p-5 text-center space-y-3">
          <p data-testid="demo-plans-notice-text" className="text-sm font-semibold text-yellow-100">{DEMO_PLANS_NOTICE}</p>
          <div data-testid="demo-expiry" className="text-sm text-yellow-100">
            {demoExpiry ? (
              <p>Esta demonstração termina a <strong data-testid="demo-expiry-local">{demoExpiry.local}</strong> (hora do seu dispositivo; {demoExpiry.utc} UTC).
                Nessa altura esta conta e todos os dados criados nela serão apagados.</p>
            ) : (
              <p>Esta demonstração termina 24 horas depois de criada e, nessa altura, esta conta e todos os dados criados nela serão apagados.</p>
            )}
          </div>
          <div data-testid="demo-tutorial" className="mx-auto max-w-xl rounded-2xl border border-yellow-400/30 bg-zinc-950/50 p-4 text-left">
            <p className="mb-2 text-xs font-black uppercase tracking-wider text-yellow-400">Como aderir ao Domus</p>
            <ol className="list-decimal space-y-1.5 pl-5 text-sm text-zinc-200">
              <li data-testid="demo-step-1">Criar uma conta nova com o seu e-mail e dados reais.</li>
              <li data-testid="demo-step-2">Registar a sua própria empresa.</li>
              <li data-testid="demo-step-3">Escolher o Start.</li>
              <li data-testid="demo-step-4">Opcionalmente, acrescentar o Pro (4 módulos de IA) ou o Complete (8 módulos de IA).</li>
            </ol>
            <p data-testid="demo-sales-note" className="mt-3 text-xs text-zinc-400">
              {payOn
                ? 'O pagamento é feito em segurança depois de escolher o plano, na conta nova.'
                : 'De momento as vendas online estão fechadas: pode criar a conta, mas ainda não é possível pagar nem ativar um plano.'}
            </p>
          </div>
          <Button data-testid="demo-create-account" onClick={() => setLeaveOpen(true)} className="h-11 rounded-xl bg-yellow-400 px-6 font-black text-zinc-950 hover:bg-yellow-500">
            Criar conta para aderir
          </Button>
        </div>
      )}
      <Dialog open={leaveOpen} onOpenChange={setLeaveOpen}>
        <DialogContent data-testid="demo-leave-dialog" className="border-zinc-800 bg-zinc-900 text-zinc-100">
          <DialogHeader>
            <DialogTitle>Sair da demonstração para criar conta?</DialogTitle>
            <DialogDescription className="text-zinc-400">
              Vai terminar a sessão da demonstração neste dispositivo e abrir o registo de uma conta nova. A demonstração não é revogada: continua válida
              até ao fim das 24 horas e pode voltar a entrar com as mesmas credenciais, se as tiver guardado. Os dados da demonstração não são
              transferidos e nenhuma conta é criada automaticamente.
            </DialogDescription>
          </DialogHeader>
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button data-testid="demo-leave-cancel" variant="outline" onClick={() => setLeaveOpen(false)} className="border-zinc-700 text-zinc-200">Ficar na demonstração</Button>
            <Button data-testid="demo-leave-confirm" onClick={leaveToRegister} className="bg-yellow-400 font-black text-zinc-950 hover:bg-yellow-500">Sair e criar conta</Button>
          </div>
        </DialogContent>
      </Dialog>
      {required && (
        <div data-testid="plan-required-banner" className="rounded-3xl border border-yellow-400/40 bg-yellow-400/5 p-5 text-center">
          <p className="text-xs font-black uppercase tracking-wider text-yellow-400">Conta criada</p>
          <p className="mt-1 text-sm text-zinc-300">
            Ainda falta ativar o Domus Start (15,90 €, pagamento único) para aceder ao Dashboard e às ferramentas. Pro e Complete ficam disponíveis depois de o Start estar ativo.
          </p>
        </div>
      )}

      {expired && (
        <div data-testid="plan-expired-banner" className="rounded-3xl border border-amber-400/40 bg-amber-400/5 p-5 text-center">
          <p className="text-sm text-amber-200">
            O período do <strong>Domus {sub.stored_plan === 'complete' ? 'Complete' : 'Pro'}</strong> terminou a {fmtDate(sub.current_period_end)}.
            Mantém o acesso Start e todos os seus dados; os módulos de IA ficam bloqueados até renovar.
          </p>
        </div>
      )}

      <div className="text-center space-y-4 max-w-3xl mx-auto pt-4">
        <Badge variant="outline" className="border-yellow-400/40 text-yellow-400 bg-yellow-400/10 px-3 py-1 font-mono uppercase tracking-widest text-xs">
          Planos Domus
        </Badge>
        <h1 data-testid="planos-title" className="text-3xl sm:text-5xl font-black tracking-tight text-white">
          Evolua a sua gestão com o <span className="text-yellow-400">Domus</span>
        </h1>
        <p className="text-zinc-400 text-sm sm:text-base leading-relaxed">
          Comece com o Start, sem IA, e acrescente módulos de inteligência artificial quando fizerem sentido. Sem renovação automática: só renova se quiser.
        </p>
      </div>

      <div className="grid gap-6 lg:grid-cols-3 items-stretch">
        {PLAN_ORDER.map((id) => {
          const plan = byId[id];
          if (!plan) return null;
          const isStartPlan = id === 'start';
          const modules = plan.ai_module_details || [];
          return (
            <div
              key={id}
              data-testid={`plan-card-${id}`}
              className={`relative flex flex-col rounded-3xl border p-6 sm:p-7 ${plan.is_popular ? 'border-yellow-400/60 bg-zinc-900 shadow-[0_0_40px_rgba(250,204,21,0.08)]' : 'border-zinc-800 bg-zinc-900/60'}`}
            >
              {plan.is_popular && (
                <span className="absolute -top-3 left-1/2 -translate-x-1/2 rounded-full bg-yellow-400 px-3 py-1 text-[10px] font-black uppercase tracking-wider text-zinc-950">Recomendado</span>
              )}
              <div className="flex items-center gap-2">
                <h2 className="text-2xl font-black text-white">{plan.name}</h2>
                {!isStartPlan && (
                  <span className="inline-flex items-center gap-1 rounded-full border border-yellow-400/40 bg-yellow-400/10 px-2 py-0.5 text-[10px] font-black uppercase tracking-wider text-yellow-400">
                    <Sparkles size={10} /> IA · {plan.ai_modules_count} módulos
                  </span>
                )}
              </div>
              <p className="mt-1 text-sm text-zinc-400">{plan.tagline}</p>

              <div className="mt-5 flex items-end gap-2" data-testid={`price-${id}`}>
                <span className="text-4xl font-black text-white">{isStartPlan ? plan.price_label : `+${plan.price_label}`}</span>
                <span className="pb-1 text-sm text-zinc-400">{plan.billing_label}</span>
              </div>
              <p className="mt-1 flex items-center gap-1.5 text-[11px] text-zinc-500">
                <CalendarClock size={12} />
                {isStartPlan ? 'Pagamento único, sem expiração' : 'Renovação manual, sem renovação automática'}
              </p>

              <div className="my-5 h-px bg-zinc-800" />

              {isStartPlan ? (
                <>
                  <ul className="space-y-2.5">
                    {START_FEATURES.map((f) => (
                      <li key={f} className="flex gap-3 text-sm text-zinc-200">
                        <Check size={16} className="mt-0.5 shrink-0 text-yellow-400" /> <span>{f}</span>
                      </li>
                    ))}
                  </ul>
                  <p className="mt-4 rounded-xl border border-zinc-800 bg-zinc-950/60 p-3 text-xs text-zinc-400">
                    Nenhuma ação do Start consome IA. Os módulos de IA aparecem com cadeado e o fluxo manual nunca fica bloqueado.
                  </p>
                  <p className="mt-4 text-[11px] font-bold uppercase tracking-wider text-zinc-500">Módulos de IA (bloqueados no Start)</p>
                  <ul className="mt-2 space-y-1.5" data-testid="start-locked-modules">
                    {allAiModules.map((m) => (
                      <li key={m.key} className="flex items-center gap-2 text-xs text-zinc-500">
                        <Lock size={12} className="shrink-0" /> {m.name}
                      </li>
                    ))}
                  </ul>
                </>
              ) : (
                <>
                  {id === 'complete' && (
                    <p className="mb-3 text-xs font-bold text-yellow-400">Inclui os 4 módulos do Pro e mais 4: 8 módulos de IA no total.</p>
                  )}
                  <ul className="space-y-3.5">
                    {modules.map((m) => (
                      <ModuleRow key={m.key} module={m} locked={!activated} />
                    ))}
                  </ul>
                  {id === 'pro' && (
                    <p className="mt-4 rounded-xl border border-zinc-800 bg-zinc-950/60 p-3 text-xs text-zinc-400 flex gap-2">
                      <Info size={14} className="mt-0.5 shrink-0" />
                      As estimativas de preço são geradas por IA; não consultam lojas nem trazem preços reais de fornecedores.
                    </p>
                  )}
                  {id === 'complete' && (
                    <ul className="mt-3 text-[11px] text-zinc-500 space-y-0.5">
                      {modules.filter((m) => proKeys.has(m.key)).length > 0 && <li>Do Pro: {modules.filter((m) => proKeys.has(m.key)).map((m) => m.name).join(', ')}.</li>}
                    </ul>
                  )}
                </>
              )}

              <div className="mt-auto pt-6">{ctaFor(plan)}</div>
            </div>
          );
        })}
      </div>

      <div className="mx-auto max-w-3xl space-y-2 text-center text-xs text-zinc-500" data-testid="plans-footnotes">
        <p>O Pro e o Complete são alternativas adicionais ao Start: não se acumulam entre si. Pode escolher um deles por período de 30 dias.</p>
        <p>Ao fim dos 30 dias, mantém o acesso Start e todos os seus dados. A renovação é sempre manual.</p>
        <p>{isDemo ? 'Nesta demonstração não há compras nem pedidos de ativação.' : payOn ? 'O pagamento é feito em segurança no Stripe e o plano é ativado automaticamente. Não há renovação automática.' : 'Nesta versão não há pagamentos online: o pedido regista o seu interesse e a ativação é feita pela equipa Domus.'}</p>
        {!isDemo && activated && currentPlan !== 'start' && !expired && (
          <p>
            <button data-testid="back-to-start" onClick={backToStart} disabled={busy === 'downgrade'} className="underline hover:text-zinc-300">
              Voltar ao Start
            </button>
          </p>
        )}
      </div>
    </div>
  );
}

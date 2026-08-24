import { useCallback, useEffect, useState } from 'react';
import { useSearchParams, useNavigate } from 'react-router-dom';
import { Check, Zap, Sparkles, Shield, Building, CreditCard, ChevronRight, HelpCircle, ExternalLink, Loader2, ArrowRight, Lock, CheckCircle2 } from 'lucide-react';
import { toast } from 'sonner';
import api from '../lib/api';
import { useAuth } from '../contexts/AuthContext';
import { useEntitlements } from '../contexts/EntitlementsContext';
import { useCountry } from '../contexts/CountryContext';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Progress } from '@/components/ui/progress';

export default function PlanosPage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const { refreshEntitlements, trackEvent } = useEntitlements();
  const { country, countryConfig, formatCurrency, currencySymbol } = useCountry();
  const [billingInterval, setBillingInterval] = useState('month'); // 'month' | 'year'
  const [plans, setPlans] = useState([]);
  const [subscriptionData, setSubscriptionData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [actionLoading, setActionLoading] = useState(null);
  const [showDowngradeModal, setShowDowngradeModal] = useState(false);
  const [downgradeTarget, setDowngradeTarget] = useState(null);

  const fetchBillingData = useCallback(async () => {
    try {
      const [plansRes, subRes] = await Promise.all([
        api.get('/billing/plans'),
        api.get('/billing/subscription'),
      ]);
      setPlans(plansRes.data?.plans || []);
      setSubscriptionData(subRes.data);
      trackEvent('plan_viewed', subRes.data?.subscription?.plan, null);
    } catch (err) {
      toast.error('Não foi possível carregar os dados de faturação');
    } finally {
      setLoading(false);
    }
  }, [trackEvent]);

  useEffect(() => {
    fetchBillingData();
  }, [fetchBillingData]);

  useEffect(() => {
    if (searchParams.get('success')) {
      toast.success('Assinatura atualizada com sucesso! Bem-vindo ao novo patamar do DOMOS.');
      refreshEntitlements();
    }
    if (searchParams.get('canceled')) {
      toast.info('O processo de checkout foi cancelado.');
    }
  }, [searchParams, refreshEntitlements]);

  const isRequired = searchParams.get('required') === 'true' || subscriptionData?.subscription?.status === 'pending_plan' || !subscriptionData?.subscription?.plan;

  const handleCheckout = async (planId) => {
    setActionLoading(planId);
    try {
      const { data } = await api.post('/billing/create-checkout-session', {
        plan_id: planId,
        interval: billingInterval,
        source_feature: searchParams.get('feature') || 'planos_page',
      });
      if (data.url) {
        if (data.simulated) {
          toast.success(data.message || 'Plano ativado com sucesso!');
          await fetchBillingData();
          await refreshEntitlements();
          if (isRequired) {
            setTimeout(() => { navigate('/'); }, 1200);
          }
        } else {
          window.location.href = data.url;
        }
      }
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Erro ao iniciar checkout');
    } finally {
      setActionLoading(null);
    }
  };

  const handleDowngrade = async (planId) => {
    setDowngradeTarget(planId);
    setShowDowngradeModal(true);
  };

  const confirmDowngrade = async () => {
    if (!downgradeTarget) return;
    setActionLoading('downgrade');
    try {
      const { data } = await api.post('/billing/downgrade', {
        target_plan: downgradeTarget,
        reason: 'Alteração solicitada pelo utilizador na página de planos',
      });
      toast.success(data.message || 'Plano atualizado com sucesso.');
      setShowDowngradeModal(false);
      await fetchBillingData();
      await refreshEntitlements();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Erro ao processar downgrade');
    } finally {
      setActionLoading(null);
    }
  };

  const handleOpenPortal = async () => {
    setActionLoading('portal');
    try {
      const { data } = await api.post('/billing/create-portal-session', {});
      if (data.url) {
        if (data.simulated) {
          toast.info(data.message || 'Portal Stripe em modo de demonstração.');
        } else {
          window.location.href = data.url;
        }
      }
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Erro ao abrir portal do cliente');
    } finally {
      setActionLoading(null);
    }
  };

  const hasRealSubscription = subscriptionData?.subscription?.status === 'active' && Boolean(subscriptionData?.subscription?.plan);
  const currentPlanId = hasRealSubscription ? subscriptionData.subscription.plan : null;
  const currentStatus = subscriptionData?.subscription?.status || (isRequired ? 'pending_plan' : 'active');
  const usage = subscriptionData?.usage || {};

  const getPlanRank = (pId) => {
    if (pId === 'start') return 1;
    if (pId === 'pro') return 2;
    if (pId === 'complete') return 3;
    return 1;
  };

  if (loading) {
    return (
      <div className="flex h-96 items-center justify-center">
        <Loader2 className="h-8 w-8 animate-spin text-yellow-400" />
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-zinc-950 p-4 sm:p-8 text-zinc-100 max-w-7xl mx-auto space-y-12">
      
      {/* Onboarding Paywall Activation Banner */}
      {isRequired && (
        <div className="bg-gradient-to-r from-yellow-500/20 via-zinc-900 to-yellow-500/20 border-2 border-yellow-400/60 rounded-3xl p-6 sm:p-8 text-center space-y-3">
          <div className="flex items-center justify-center gap-2 text-yellow-400 font-black uppercase text-xs tracking-wider">
            <Sparkles size={18} />
            <span>Passo Inicial: Selecione o seu Plano de Entrada</span>
          </div>
          <h2 className="text-xl sm:text-3xl font-black uppercase tracking-tight text-white">
            Ative o DOMOS e comece a operar a sua empresa agora
          </h2>
          <p className="text-xs sm:text-sm text-zinc-300 max-w-2xl mx-auto">
            Comece no <strong>DOMOS Start por apenas €9,90/mês</strong> com baixo risco ou escolha <strong>Pro (€29,90/mês)</strong> para gestão avançada de obras e campo. O acesso é imediato.
          </p>
        </div>
      )}

      {/* Header & Hero */}
      <div className="text-center space-y-4 max-w-3xl mx-auto pt-4">
        <Badge variant="outline" className="border-yellow-400/40 text-yellow-400 bg-yellow-400/10 px-3 py-1 font-mono uppercase tracking-widest text-xs">
          Planos & Subscrição SaaS 2026
        </Badge>
        <h1 className="text-3xl sm:text-5xl font-black uppercase tracking-tight text-white">
          Evolua a sua gestão com o <span className="text-yellow-400">DOMOS</span>
        </h1>
        <p className="text-zinc-400 text-sm sm:text-base leading-relaxed">
          Desde o profissional independente que precisa de orçamentos e intervenções rápidas, até empresas consolidadas com frotas, obras, equipas e CFO Virtual com IA.
        </p>

        {/* Toggle Mensal / Anual */}
        <div className="pt-6 flex items-center justify-center">
          <div className="bg-zinc-900 border border-zinc-800 p-1.5 rounded-full inline-flex items-center gap-2">
            <button
              onClick={() => setBillingInterval('month')}
              className={`px-5 py-2 rounded-full text-xs sm:text-sm font-bold transition ${
                billingInterval === 'month'
                  ? 'bg-yellow-400 text-zinc-950 shadow-md'
                  : 'text-zinc-400 hover:text-white'
              }`}
            >
              Faturação Mensal
            </button>
            <button
              onClick={() => setBillingInterval('year')}
              className={`px-5 py-2 rounded-full text-xs sm:text-sm font-bold transition flex items-center gap-2 ${
                billingInterval === 'year'
                  ? 'bg-yellow-400 text-zinc-950 shadow-md'
                  : 'text-zinc-400 hover:text-white'
              }`}
            >
              Faturação Anual
              <span className="bg-emerald-500/20 text-emerald-400 text-[10px] font-black px-2 py-0.5 rounded-full border border-emerald-500/30">
                2 Meses Grátis
              </span>
            </button>
          </div>
        </div>
      </div>

      {/* Subscription Usage Dashboard (Se tiver plano ativo) */}
      {subscriptionData && !isRequired && (
        <Card className="bg-zinc-900/70 border-zinc-800 backdrop-blur rounded-3xl">
          <CardContent className="p-6 sm:p-8">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-6 pb-6 border-b border-zinc-800">
              <div>
                <p className="text-xs font-mono uppercase tracking-wider text-zinc-400">Subscrição Ativa</p>
                <div className="flex items-center gap-3 mt-1">
                  <h3 className="text-2xl font-black text-white uppercase">{subscriptionData?.plan?.name || 'DOMOS Start'}</h3>
                  <Badge className={currentStatus === 'active' ? 'bg-emerald-500/20 text-emerald-400 border-emerald-500/40' : 'bg-yellow-500/20 text-yellow-400'}>
                    {currentStatus === 'active' ? 'Ativo' : 'Em Avaliação'}
                  </Badge>
                </div>
                <p className="text-xs text-zinc-400 mt-1">
                  {user?.company_name || 'A sua empresa'} · Renovação {billingInterval === 'year' ? 'Anual' : 'Mensal'}
                </p>
              </div>

              <div className="flex items-center gap-3">
                <Button
                  onClick={handleOpenPortal}
                  disabled={actionLoading === 'portal'}
                  variant="outline"
                  className="border-zinc-700 bg-zinc-800/60 hover:bg-zinc-800 text-zinc-200 rounded-full text-xs font-semibold"
                >
                  <CreditCard size={14} className="mr-2" />
                  Gerir Faturação no Stripe
                </Button>
              </div>
            </div>

            {/* Consumo de limites */}
            <div className="grid grid-cols-1 md:grid-cols-4 gap-6 pt-6">
              <div className="space-y-2">
                <div className="flex justify-between text-xs">
                  <span className="text-zinc-400">Atividades Profissionais</span>
                  <span className="font-semibold text-white">
                    {usage.activities?.current || 1} / {usage.activities?.limit >= 99 ? 'Ilimitadas' : usage.activities?.limit}
                  </span>
                </div>
                <Progress value={Math.min(100, ((usage.activities?.current || 1) / (usage.activities?.limit || 1)) * 100)} className="h-2 bg-zinc-800" />
              </div>

              <div className="space-y-2">
                <div className="flex justify-between text-xs">
                  <span className="text-zinc-400">Utilizadores / Técnicos</span>
                  <span className="font-semibold text-white">
                    {usage.users?.current || 1} / {usage.users?.limit >= 9999 ? 'Ilimitados' : usage.users?.limit}
                  </span>
                </div>
                <Progress value={Math.min(100, ((usage.users?.current || 1) / (usage.users?.limit || 1)) * 100)} className="h-2 bg-zinc-800" />
              </div>

              <div className="space-y-2">
                <div className="flex justify-between text-xs">
                  <span className="text-zinc-400">Obras Ativas em Simultâneo</span>
                  <span className="font-semibold text-white">
                    {usage.active_works?.current || 0} / {usage.active_works?.limit >= 9999 ? 'Ilimitadas' : usage.active_works?.limit}
                  </span>
                </div>
                <Progress value={Math.min(100, ((usage.active_works?.current || 0) / (usage.active_works?.limit || 1)) * 100)} className="h-2 bg-zinc-800" />
              </div>

              <div className="space-y-2">
                <div className="flex justify-between text-xs">
                  <span className="text-zinc-400">Faturas lidas por IA este mês</span>
                  <span className="font-semibold text-white">
                    {usage.ai_invoices_this_month?.current || 0} / {usage.ai_invoices_this_month?.limit >= 9999 ? 'Ilimitadas' : usage.ai_invoices_this_month?.limit}
                  </span>
                </div>
                <Progress value={Math.min(100, ((usage.ai_invoices_this_month?.current || 0) / (usage.ai_invoices_this_month?.limit || 1)) * 100)} className="h-2 bg-zinc-800" />
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Plan Cards Grid (3 Tiers: Start, Pro, Complete) */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-8">
        {plans.map((plan) => {
          const isCurrent = currentPlanId === plan.id;
          const isPopular = plan.is_popular;
          const countryPricing = countryConfig?.pricing?.[plan.id];
          const monthlyPrice = countryPricing ? countryPricing.monthly : plan.price_monthly;
          const yearlyPrice = countryPricing ? countryPricing.yearly : plan.price_yearly;
          const price = billingInterval === 'year' ? yearlyPrice / 12 : monthlyPrice;
          const totalYearly = yearlyPrice;
          const currentRank = getPlanRank(currentPlanId);
          const targetRank = getPlanRank(plan.id);
          const isUpgrade = targetRank > currentRank;
          const isDowngrade = targetRank < currentRank;

          return (
            <div
              key={plan.id}
              className={`relative rounded-3xl p-8 transition-all duration-300 flex flex-col justify-between ${
                isPopular
                  ? 'bg-zinc-900 border-2 border-yellow-400 shadow-[0_0_50px_rgba(250,204,21,0.18)] ring-1 ring-yellow-400/50 scale-105 z-10'
                  : 'bg-zinc-900/60 border border-zinc-800 hover:border-zinc-700'
              }`}
            >
              {isPopular && (
                <div className="absolute -top-4 left-1/2 -translate-x-1/2 bg-yellow-400 text-zinc-950 px-4 py-1 rounded-full text-xs font-black uppercase tracking-wider shadow-md">
                  ★ Recomendado / Melhor Custo-Benefício
                </div>
              )}

              <div>
                <div className="flex justify-between items-start">
                  <div>
                    <h3 className="text-2xl font-black text-white">{plan.name}</h3>
                    <p className="text-xs text-zinc-400 mt-1 min-h-[32px]">{plan.tagline}</p>
                  </div>
                  {isCurrent && (
                    <Badge className="bg-emerald-500/20 text-emerald-400 border-emerald-500/40 text-[10px] font-bold">
                      Plano Atual
                    </Badge>
                  )}
                </div>

                {/* Price Display */}
                <div className="my-6">
                  <div className="flex items-baseline gap-1">
                    <span className="text-4xl sm:text-5xl font-black text-white tracking-tight">
                      {formatCurrency(price)}
                    </span>
                    <span className="text-xs text-zinc-400">/mês</span>
                  </div>
                  {billingInterval === 'year' && (
                    <p className="text-[11px] text-yellow-400/90 mt-1 font-mono">
                      Faturado anualmente ({formatCurrency(totalYearly)}/ano)
                    </p>
                  )}
                </div>

                {/* Highlights List */}
                <div className="space-y-3 pt-4 border-t border-zinc-800">
                  <p className="text-xs font-bold uppercase tracking-wider text-zinc-400">Funcionalidades incluídas:</p>
                  <ul className="space-y-2.5 text-xs text-zinc-300">
                    {(plan.features || []).map((feat, i) => (
                      <li key={i} className="flex items-start gap-2.5">
                        <CheckCircle2 size={16} className="text-yellow-400 shrink-0 mt-0.5" />
                        <span className="leading-snug">{feat}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>

              {/* Action Button */}
              <div className="pt-8">
                {isCurrent && !isRequired ? (
                  <Button
                    disabled
                    className="w-full h-12 rounded-2xl bg-zinc-800 text-zinc-400 font-bold text-xs cursor-default"
                  >
                    ✓ O Seu Plano Atual
                  </Button>
                ) : isUpgrade || isRequired ? (
                  <Button
                    onClick={() => handleCheckout(plan.id)}
                    disabled={actionLoading === plan.id}
                    className={`w-full h-12 rounded-2xl font-black text-xs transition flex items-center justify-center gap-2 ${
                      isPopular
                        ? 'bg-yellow-400 hover:bg-yellow-500 text-zinc-950 shadow-[0_0_25px_rgba(250,204,21,0.3)]'
                        : 'bg-white hover:bg-zinc-200 text-zinc-950 shadow-md'
                    }`}
                  >
                    {actionLoading === plan.id ? (
                      <Loader2 size={16} className="animate-spin" />
                    ) : (
                      <>
                        <span>{isRequired ? `Começar no ${plan.name}` : `Evoluir para ${plan.name}`}</span>
                        <ArrowRight size={14} />
                      </>
                    )}
                  </Button>
                ) : (
                  <Button
                    onClick={() => handleDowngrade(plan.id)}
                    disabled={actionLoading === 'downgrade'}
                    variant="outline"
                    className="w-full h-12 rounded-2xl border-zinc-700 bg-zinc-950/40 hover:bg-zinc-800 text-zinc-400 hover:text-white font-semibold text-xs transition"
                  >
                    Alterar para {plan.name}
                  </Button>
                )}
              </div>

            </div>
          );
        })}
      </div>

      {/* Comparison Feature Matrix */}
      <div className="bg-zinc-900/60 border border-zinc-800 rounded-3xl p-6 sm:p-10 space-y-6">
        <div className="text-center space-y-2 max-w-2xl mx-auto pb-4">
          <h2 className="text-xl sm:text-2xl font-black uppercase text-white">Comparativo Detalhado de Funcionalidades</h2>
          <p className="text-xs text-zinc-400">Entenda a evolução de capacidades entre Operar (Start), Administrar (Pro) e Controlar (Complete).</p>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs border-collapse">
            <thead>
              <tr className="border-b border-zinc-800 text-zinc-400">
                <th className="py-4 px-4 font-bold uppercase tracking-wider">Capacidade</th>
                <th className="py-4 px-4 font-bold uppercase tracking-wider text-center">DOMOS Start (€9,90)</th>
                <th className="py-4 px-4 font-bold uppercase tracking-wider text-center text-yellow-400">DOMOS Pro (€29,90)</th>
                <th className="py-4 px-4 font-bold uppercase tracking-wider text-center text-white">DOMOS Complete (€59,90)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/60 text-zinc-300">
              <tr>
                <td className="py-3 px-4 font-semibold">Atividades Profissionais Simultâneas</td>
                <td className="py-3 px-4 text-center">1 Setor</td>
                <td className="py-3 px-4 text-center text-yellow-400 font-bold">Até 3 Setores</td>
                <td className="py-3 px-4 text-center font-bold">Ilimitadas</td>
              </tr>
              <tr>
                <td className="py-3 px-4 font-semibold">Utilizadores / Técnicos na Conta</td>
                <td className="py-3 px-4 text-center">Até 2</td>
                <td className="py-3 px-4 text-center text-yellow-400 font-bold">Até 10</td>
                <td className="py-3 px-4 text-center font-bold">Ilimitados</td>
              </tr>
              <tr>
                <td className="py-3 px-4 font-semibold">Gestão de Clientes, Agenda e Pedidos</td>
                <td className="py-3 px-4 text-center text-emerald-400 font-bold">✓ Básico</td>
                <td className="py-3 px-4 text-center text-emerald-400 font-bold">✓ Completo</td>
                <td className="py-3 px-4 text-center text-emerald-400 font-bold">✓ Completo</td>
              </tr>
              <tr>
                <td className="py-3 px-4 font-semibold">Orçamentos com IVA PT e Assinatura Digital</td>
                <td className="py-3 px-4 text-center text-emerald-400 font-bold">✓</td>
                <td className="py-3 px-4 text-center text-emerald-400 font-bold">✓</td>
                <td className="py-3 px-4 text-center text-emerald-400 font-bold">✓</td>
              </tr>
              <tr>
                <td className="py-3 px-4 font-semibold">Gestão de Obras e Caixa da Obra em Tempo Real</td>
                <td className="py-3 px-4 text-center text-zinc-600">🔒 Pro</td>
                <td className="py-3 px-4 text-center text-emerald-400 font-bold">✓</td>
                <td className="py-3 px-4 text-center text-emerald-400 font-bold">✓</td>
              </tr>
              <tr>
                <td className="py-3 px-4 font-semibold">Catálogo de Materiais, Stock e Importação OCR</td>
                <td className="py-3 px-4 text-center text-zinc-600">🔒 Pro</td>
                <td className="py-3 px-4 text-center text-emerald-400 font-bold">✓</td>
                <td className="py-3 px-4 text-center text-emerald-400 font-bold">✓</td>
              </tr>
              <tr>
                <td className="py-3 px-4 font-semibold">Portal do Técnico de Campo &amp; Ponto com GPS</td>
                <td className="py-3 px-4 text-center text-zinc-600">🔒 Pro</td>
                <td className="py-3 px-4 text-center text-emerald-400 font-bold">✓</td>
                <td className="py-3 px-4 text-center text-emerald-400 font-bold">✓</td>
              </tr>
              <tr>
                <td className="py-3 px-4 font-semibold">Manutenção Preventiva, Checklists e Ativos</td>
                <td className="py-3 px-4 text-center text-zinc-600">🔒 Pro</td>
                <td className="py-3 px-4 text-center text-emerald-400 font-bold">✓</td>
                <td className="py-3 px-4 text-center text-emerald-400 font-bold">✓</td>
              </tr>
              <tr>
                <td className="py-3 px-4 font-semibold">CFO Virtual com IA Preditiva de Fluxo de Caixa</td>
                <td className="py-3 px-4 text-center text-zinc-600">🔒 Complete</td>
                <td className="py-3 px-4 text-center text-zinc-600">🔒 Complete</td>
                <td className="py-3 px-4 text-center text-emerald-400 font-bold">✓</td>
              </tr>
              <tr>
                <td className="py-3 px-4 font-semibold">Contabilista IA &amp; Conformidade Fiscal</td>
                <td className="py-3 px-4 text-center text-zinc-600">🔒 Complete</td>
                <td className="py-3 px-4 text-center text-zinc-600">🔒 Complete</td>
                <td className="py-3 px-4 text-center text-emerald-400 font-bold">✓</td>
              </tr>
              <tr>
                <td className="py-3 px-4 font-semibold">Reconciliação e Análise Bancária Automatizada</td>
                <td className="py-3 px-4 text-center text-zinc-600">🔒 Complete</td>
                <td className="py-3 px-4 text-center text-zinc-600">🔒 Complete</td>
                <td className="py-3 px-4 text-center text-emerald-400 font-bold">✓</td>
              </tr>
              <tr>
                <td className="py-3 px-4 font-semibold">Processamento Salarial, Créditos e Ponto de Equilíbrio</td>
                <td className="py-3 px-4 text-center text-zinc-600">🔒 Complete</td>
                <td className="py-3 px-4 text-center text-zinc-600">🔒 Complete</td>
                <td className="py-3 px-4 text-center text-emerald-400 font-bold">✓</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      {/* Downgrade Confirmation Modal (Preservação de Dados) */}
      {showDowngradeModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-3xl border border-zinc-800 bg-zinc-950 p-6 sm:p-8 space-y-4 shadow-2xl">
            <h3 className="text-lg font-bold text-white">Alterar Plano</h3>
            <p className="text-xs text-zinc-300 leading-relaxed">
              Tem a certeza de que pretende alterar para o plano <strong>{plans.find(p => p.id === downgradeTarget)?.name}</strong>?
            </p>
            <div className="p-3.5 rounded-2xl bg-yellow-400/5 border border-yellow-400/20 text-xs text-yellow-300/90 space-y-1">
              <p className="font-bold">🛡️ O seu património de dados está 100% protegido</p>
              <p className="text-[11px] opacity-80">Nenhum dado, obra ou histórico será apagado. Se voltar a fazer upgrade no futuro, todas as suas configurações estarão intactas.</p>
            </div>
            <div className="flex items-center justify-end gap-3 pt-2">
              <Button
                variant="outline"
                onClick={() => setShowDowngradeModal(false)}
                className="border-zinc-700 bg-zinc-900 text-zinc-300 rounded-xl text-xs"
              >
                Cancelar
              </Button>
              <Button
                onClick={confirmDowngrade}
                disabled={actionLoading === 'downgrade'}
                className="bg-yellow-400 hover:bg-yellow-500 text-zinc-950 font-bold rounded-xl text-xs"
              >
                {actionLoading === 'downgrade' ? <Loader2 size={14} className="animate-spin" /> : 'Confirmar Alteração'}
              </Button>
            </div>
          </div>
        </div>
      )}

    </div>
  );
}

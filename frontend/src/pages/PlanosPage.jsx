import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Check, Zap, Sparkles, Shield, Building, CreditCard, ChevronRight, HelpCircle, ExternalLink, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import api from '../lib/api';
import { useAuth } from '../contexts/AuthContext';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Progress } from '@/components/ui/progress';

const formatEuro = (v) => new Intl.NumberFormat('pt-PT', { style: 'currency', currency: 'EUR' }).format(v || 0);

export default function PlanosPage() {
  const { user } = useAuth();
  const [searchParams] = useSearchParams();
  const [billingInterval, setBillingInterval] = useState('month'); // 'month' | 'year'
  const [plans, setPlans] = useState([]);
  const [subscriptionData, setSubscriptionData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [actionLoading, setActionLoading] = useState(null);

  const fetchBillingData = useCallback(async () => {
    try {
      const [plansRes, subRes] = await Promise.all([
        api.get('/billing/plans'),
        api.get('/billing/subscription'),
      ]);
      setPlans(plansRes.data?.plans || []);
      setSubscriptionData(subRes.data);
    } catch (err) {
      toast.error('Não foi possível carregar os dados de faturação');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchBillingData();
  }, [fetchBillingData]);

  useEffect(() => {
    if (searchParams.get('success')) {
      toast.success('Assinatura ativada com sucesso! Bem-vindo ao novo plano.');
    }
    if (searchParams.get('canceled')) {
      toast.info('O processo de checkout foi cancelado.');
    }
  }, [searchParams]);

  const isRequired = searchParams.get('required') === 'true' || subscriptionData?.subscription?.status === 'pending_plan' || !subscriptionData?.subscription?.plan;

  const handleCheckout = async (planId) => {
    setActionLoading(planId);
    try {
      const { data } = await api.post('/billing/create-checkout-session', {
        plan_id: planId,
        interval: billingInterval,
      });
      if (data.url) {
        if (data.simulated) {
          toast.success(data.message || 'Plano ativado com sucesso! A entrar na plataforma...');
          setTimeout(() => {
            window.location.href = '/';
          }, 1000);
        } else {
          window.location.href = data.url;
        }
      }
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Erro ao iniciar checkout do Stripe');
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
          toast.info(data.message || 'Portal Stripe disponível em ambiente de produção');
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

  const currentPlanId = subscriptionData?.subscription?.plan || 'starter';
  const currentStatus = subscriptionData?.subscription?.status || 'active';
  const usage = subscriptionData?.usage || {};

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
        <div className="bg-gradient-to-r from-yellow-500/20 via-purple-500/20 to-yellow-500/20 border-2 border-yellow-400/60 rounded-3xl p-6 text-center space-y-2 animate-pulse">
          <div className="flex items-center justify-center gap-2 text-yellow-400 font-black uppercase text-sm">
            <Sparkles size={20} />
            <span>Passo Obrigatório: Ativação da Conta</span>
          </div>
          <h2 className="text-xl sm:text-2xl font-black uppercase tracking-tight text-white">
            Para desbloquear e começar a utilizar o DOMOS, selecione um dos planos abaixo
          </h2>
          <p className="text-xs sm:text-sm text-zinc-300 max-w-2xl mx-auto">
            Escolha entre o plano <strong>Starter (€29/mês)</strong>, <strong>Pro (€79/mês)</strong> ou <strong>Enterprise (€199/mês)</strong>. O acesso total à plataforma será libertado imediatamente após a confirmação.
          </p>
        </div>
      )}

      {/* Header & Hero */}
      <div className="text-center space-y-4 max-w-3xl mx-auto pt-4">
        <Badge variant="outline" className="border-yellow-400/40 text-yellow-400 bg-yellow-400/10 px-3 py-1 font-mono uppercase tracking-widest text-xs">
          Planos & Subscrição SaaS
        </Badge>
        <h1 className="text-3xl sm:text-5xl font-black uppercase tracking-tight text-white">
          Acelere a gestão da sua empresa com o <span className="text-yellow-400">DOMOS</span>
        </h1>
        <p className="text-zinc-400 text-base sm:text-lg">
          Escolha o plano ideal para a sua equipa. Poupe horas semanais em orçamentos, obras, técnicos no terreno e tenha um CFO Virtual a vigiar a sua tesouraria.
        </p>

        {/* Toggle Mensal / Anual */}
        <div className="pt-6 flex items-center justify-center">
          <div className="bg-zinc-900 border border-zinc-800 p-1 rounded-full inline-flex items-center gap-2">
            <button
              onClick={() => setBillingInterval('month')}
              className={`px-5 py-2 rounded-full text-sm font-semibold transition ${
                billingInterval === 'month'
                  ? 'bg-yellow-400 text-zinc-950 shadow-md'
                  : 'text-zinc-400 hover:text-white'
              }`}
            >
              Faturação Mensal
            </button>
            <button
              onClick={() => setBillingInterval('year')}
              className={`px-5 py-2 rounded-full text-sm font-semibold transition flex items-center gap-2 ${
                billingInterval === 'year'
                  ? 'bg-yellow-400 text-zinc-950 shadow-md'
                  : 'text-zinc-400 hover:text-white'
              }`}
            >
              Faturação Anual
              <span className="bg-emerald-500/20 text-emerald-400 text-xs px-2 py-0.5 rounded-full border border-emerald-500/30">
                2 Meses Grátis
              </span>
            </button>
          </div>
        </div>
      </div>

      {/* Subscription Usage Dashboard (Se tiver plano ativo) */}
      {subscriptionData && (
        <Card className="bg-zinc-900/60 border-zinc-800 backdrop-blur">
          <CardContent className="p-6">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-6 pb-6 border-b border-zinc-800">
              <div>
                <p className="text-xs font-mono uppercase tracking-wider text-zinc-400">Subscrição Atual</p>
                <div className="flex items-center gap-3 mt-1">
                  <h3 className="text-2xl font-black text-white uppercase">{subscriptionData?.plan?.name}</h3>
                  <Badge className={currentStatus === 'active' ? 'bg-emerald-500/20 text-emerald-400 border-emerald-500/40' : 'bg-yellow-500/20 text-yellow-400'}>
                    {currentStatus === 'active' ? 'Ativo' : 'Em Avaliação'}
                  </Badge>
                </div>
                <p className="text-xs text-zinc-400 mt-1">
                  {user?.company_name || 'A sua empresa'} · Renovação periódica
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
                  Gerir Cartão & Faturas no Stripe
                </Button>
              </div>
            </div>

            {/* Consumo de limites */}
            <div className="grid grid-cols-1 md:grid-cols-3 gap-6 pt-6">
              <div className="space-y-2">
                <div className="flex justify-between text-xs">
                  <span className="text-zinc-400">Utilizadores / Técnicos</span>
                  <span className="font-semibold text-white">
                    {usage.users?.current || 0} / {usage.users?.limit >= 9999 ? 'Ilimitado' : usage.users?.limit}
                  </span>
                </div>
                <Progress value={Math.min(100, ((usage.users?.current || 0) / (usage.users?.limit || 1)) * 100)} className="h-2 bg-zinc-800" />
              </div>

              <div className="space-y-2">
                <div className="flex justify-between text-xs">
                  <span className="text-zinc-400">Obras Ativas em Simultâneo</span>
                  <span className="font-semibold text-white">
                    {usage.active_works?.current || 0} / {usage.active_works?.limit >= 9999 ? 'Ilimitado' : usage.active_works?.limit}
                  </span>
                </div>
                <Progress value={Math.min(100, ((usage.active_works?.current || 0) / (usage.active_works?.limit || 1)) * 100)} className="h-2 bg-zinc-800" />
              </div>

              <div className="space-y-2">
                <div className="flex justify-between text-xs">
                  <span className="text-zinc-400">Faturas lidas por IA este mês</span>
                  <span className="font-semibold text-white">
                    {usage.ai_invoices_this_month?.current || 0} / {usage.ai_invoices_this_month?.limit >= 9999 ? 'Ilimitado' : usage.ai_invoices_this_month?.limit}
                  </span>
                </div>
                <Progress value={Math.min(100, ((usage.ai_invoices_this_month?.current || 0) / (usage.ai_invoices_this_month?.limit || 1)) * 100)} className="h-2 bg-zinc-800" />
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Plan Cards Grid */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-8">
        {plans.map((plan) => {
          const isCurrent = currentPlanId === plan.id;
          const isPopular = plan.is_popular;
          const price = billingInterval === 'year' ? plan.price_yearly / 12 : plan.price_monthly;
          const totalYearly = plan.price_yearly;

          return (
            <div
              key={plan.id}
              className={`relative rounded-3xl p-8 transition-all duration-300 flex flex-col justify-between ${
                isPopular
                  ? 'bg-zinc-900 border-2 border-yellow-400 shadow-[0_0_40px_rgba(250,204,21,0.15)] ring-1 ring-yellow-400/50'
                  : 'bg-zinc-900/60 border border-zinc-800 hover:border-zinc-700'
              }`}
            >
              {isPopular && (
                <div className="absolute -top-3.5 left-1/2 -translate-x-1/2 bg-yellow-400 text-zinc-950 font-black text-xs uppercase px-4 py-1 rounded-full tracking-wider shadow-lg flex items-center gap-1.5">
                  <Sparkles size={13} /> Mais Escolhido
                </div>
              )}

              <div>
                <div className="flex justify-between items-start">
                  <div>
                    <h3 className="text-2xl font-black uppercase tracking-tight text-white">{plan.name}</h3>
                    <p className="text-xs text-zinc-400 mt-1 min-h-[32px]">{plan.tagline}</p>
                  </div>
                  {isCurrent && (
                    <Badge variant="outline" className="border-yellow-400 text-yellow-400 text-[10px]">
                      Plano Atual
                    </Badge>
                  )}
                </div>

                <div className="mt-6 mb-6">
                  <div className="flex items-baseline gap-1">
                    <span className="text-4xl sm:text-5xl font-black text-white">{formatEuro(price)}</span>
                    <span className="text-zinc-400 text-sm">/mês</span>
                  </div>
                  {billingInterval === 'year' && (
                    <p className="text-xs text-emerald-400 mt-1 font-medium">
                      Faturado anualmente ({formatEuro(totalYearly)} / ano)
                    </p>
                  )}
                </div>

                <div className="space-y-3 pt-4 border-t border-zinc-800">
                  <p className="text-xs font-bold uppercase tracking-wider text-zinc-400">O que está incluído:</p>
                  {plan.features.map((feature, idx) => (
                    <div key={idx} className="flex items-start gap-2 text-sm text-zinc-300">
                      <div className="rounded-full p-0.5 bg-yellow-400/10 text-yellow-400 mt-0.5 shrink-0">
                        <Check size={14} />
                      </div>
                      <span>{feature}</span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="mt-8 pt-6 border-t border-zinc-800">
                <Button
                  onClick={() => handleCheckout(plan.id)}
                  disabled={actionLoading === plan.id || isCurrent}
                  className={`w-full h-12 rounded-full font-bold uppercase tracking-wider text-xs transition ${
                    isPopular
                      ? 'bg-yellow-400 hover:bg-yellow-500 text-zinc-950 shadow-md'
                      : 'bg-zinc-800 hover:bg-zinc-700 text-white'
                  } disabled:opacity-50`}
                >
                  {actionLoading === plan.id ? (
                    <Loader2 className="animate-spin h-4 w-4" />
                  ) : isCurrent ? (
                    'Plano Ativo'
                  ) : (
                    `Escolher Plano ${plan.name}`
                  )}
                </Button>
              </div>
            </div>
          );
        })}
      </div>

      {/* FAQ Section */}
      <div className="pt-12 border-t border-zinc-900 max-w-4xl mx-auto space-y-6">
        <div className="text-center space-y-2">
          <h2 className="text-2xl font-black uppercase tracking-tight text-white">Perguntas Frequentes</h2>
          <p className="text-sm text-zinc-400">Tudo o que precisa de saber sobre as assinaturas do DOMOS</p>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-6 pt-4">
          <div className="bg-zinc-900/40 border border-zinc-800/80 p-5 rounded-2xl space-y-2">
            <h4 className="font-bold text-white text-sm flex items-center gap-2">
              <HelpCircle size={16} className="text-yellow-400" />
              Posso mudar de plano a qualquer momento?
            </h4>
            <p className="text-xs text-zinc-400 leading-relaxed">
              Sim. Pode fazer upgrade ou downgrade a qualquer instante. A Stripe calcula automaticamente o valor proporcional (pro-rata) para que pague apenas a diferença.
            </p>
          </div>

          <div className="bg-zinc-900/40 border border-zinc-800/80 p-5 rounded-2xl space-y-2">
            <h4 className="font-bold text-white text-sm flex items-center gap-2">
              <HelpCircle size={16} className="text-yellow-400" />
              Como funciona a emissão de faturas?
            </h4>
            <p className="text-xs text-zinc-400 leading-relaxed">
              Todas as faturas com NIF da sua empresa são emitidas automaticamente pela Stripe no momento do pagamento e ficam acessíveis no Portal do Cliente.
            </p>
          </div>

          <div className="bg-zinc-900/40 border border-zinc-800/80 p-5 rounded-2xl space-y-2">
            <h4 className="font-bold text-white text-sm flex items-center gap-2">
              <HelpCircle size={16} className="text-yellow-400" />
              Existe período de fidelização?
            </h4>
            <p className="text-xs text-zinc-400 leading-relaxed">
              Não. Pode cancelar a qualquer momento sem custos adicionais. A sua assinatura continuará ativa até ao fim do período já pago.
            </p>
          </div>

          <div className="bg-zinc-900/40 border border-zinc-800/80 p-5 rounded-2xl space-y-2">
            <h4 className="font-bold text-white text-sm flex items-center gap-2">
              <HelpCircle size={16} className="text-yellow-400" />
              Quais são os métodos de pagamento aceites?
            </h4>
            <p className="text-xs text-zinc-400 leading-relaxed">
              Aceitamos cartões de crédito/débito (Visa, Mastercard, American Express), Apple Pay, Google Pay e métodos locais suportados pelo Stripe Checkout.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}

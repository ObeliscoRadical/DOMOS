import { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Crown,
  Building2,
  Users2,
  CreditCard,
  KeyRound,
  Search,
  CheckCircle2,
  TrendingUp,
  DollarSign,
  Briefcase,
  Cpu,
  BrainCircuit,
  Zap,
  ShieldAlert,
  ArrowUpRight,
  Sparkles,
  Lock,
  LogOut,
  RefreshCw,
  ExternalLink,
  ChevronRight,
  Eye,
  SlidersHorizontal,
  Loader2,
  AlertTriangle
} from 'lucide-react';
import { toast } from 'sonner';
import api from '../lib/api';
import { useAuth } from '../contexts/AuthContext';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import OpsOverviewPanel from '../components/superadmin/OpsOverviewPanel';
import DemosPanel from '../components/superadmin/DemosPanel';
import QaZeroPanel from '../components/superadmin/QaZeroPanel';

const formatEuro = (v) => new Intl.NumberFormat('pt-PT', { style: 'currency', currency: 'EUR' }).format(v || 0);
const formatNumber = (v) => new Intl.NumberFormat('pt-PT').format(v || 0);

export default function SuperAdminPage() {
  const navigate = useNavigate();
  const { user, logout } = useAuth();
  const [metrics, setMetrics] = useState(null);
  const [companies, setCompanies] = useState([]);
  const [usersList, setUsersList] = useState([]);
  const [aiCosts, setAiCosts] = useState(null);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [planFilter, setPlanFilter] = useState('all');

  // Modals
  const [planModal, setPlanModal] = useState({ open: false, company: null, plan: 'start', days: 30, loading: false });
  const [passwordModal, setPasswordModal] = useState({ open: false, company: null, newPassword: '', loading: false });
  const [activeTab, setActiveTab] = useState('companies');

  const fetchDashboardData = useCallback(async () => {
    try {
      const [metricsRes, companiesRes, aiCostsRes] = await Promise.all([
        api.get('/superadmin/metrics'),
        api.get('/superadmin/companies'),
        api.get('/superadmin/ai-costs'),
      ]);
      setMetrics(metricsRes.data);
      setCompanies(companiesRes.data?.companies || []);
      setAiCosts(aiCostsRes.data);
    } catch (err) {
      toast.error('Erro ao carregar dados do painel Super Admin');
    } finally {
      setLoading(false);
    }
  }, []);

  const fetchUsers = useCallback(async () => {
    try {
      const { data } = await api.get('/superadmin/users');
      setUsersList(data?.users || []);
    } catch (err) {
      toast.error('Erro ao carregar utilizadores');
    }
  }, []);

  useEffect(() => {
    fetchDashboardData();
  }, [fetchDashboardData]);

  useEffect(() => {
    if (activeTab === 'users' && usersList.length === 0) {
      fetchUsers();
    }
  }, [activeTab, fetchUsers, usersList.length]);

  const filteredCompanies = useMemo(() => {
    return companies.filter((c) => {
      const matchesSearch =
        search === '' ||
        (c.name || '').toLowerCase().includes(search.toLowerCase()) ||
        (c.email || '').toLowerCase().includes(search.toLowerCase()) ||
        (c.owner?.name || '').toLowerCase().includes(search.toLowerCase()) ||
        (c.owner?.email || '').toLowerCase().includes(search.toLowerCase()) ||
        (c.nif || '').includes(search);

      const matchesPlan =
        planFilter === 'all' || (c.subscription?.plan || 'pendente') === planFilter;

      return matchesSearch && matchesPlan;
    });
  }, [companies, search, planFilter]);

  const handleOpenPlanModal = (company) => {
    const sub = company.subscription || {};
    setPlanModal({
      open: true,
      company,
      plan: sub.plan && sub.status !== 'pending_plan' ? (sub.plan === 'start' ? 'pro' : sub.plan) : 'start',
      days: 30,
      loading: false,
    });
  };

  const handleSavePlan = async () => {
    if (!planModal.company) return;
    setPlanModal((prev) => ({ ...prev, loading: true }));
    try {
      await api.put(`/superadmin/companies/${planModal.company.id}/plan`, {
        plan: planModal.plan,
        days: planModal.plan === 'start' ? undefined : Number(planModal.days) || 30,
      });
      toast.success(`Plano da empresa "${planModal.company.name}" ativado: ${planModal.plan.toUpperCase()} (sem cobrança)`);
      setPlanModal({ open: false, company: null, plan: 'start', days: 30, loading: false });
      fetchDashboardData();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Erro ao atualizar plano');
      setPlanModal((prev) => ({ ...prev, loading: false }));
    }
  };

  const handleOpenPasswordModal = (company) => {
    setPasswordModal({
      open: true,
      company,
      newPassword: '',
      loading: false,
    });
  };

  const handleSavePassword = async () => {
    if (!passwordModal.company || !passwordModal.newPassword) return;
    if (passwordModal.newPassword.length < 8) {
      toast.error('A password deve ter pelo menos 8 caracteres');
      return;
    }
    setPasswordModal((prev) => ({ ...prev, loading: true }));
    try {
      const { data } = await api.post(`/superadmin/companies/${passwordModal.company.id}/reset-password`, {
        new_password: passwordModal.newPassword,
      });
      toast.success(data?.message || 'Password redefinida com sucesso');
      setPasswordModal({ open: false, company: null, newPassword: '', loading: false });
    } catch (err) {
      const det = err?.response?.data?.detail;
      toast.error((typeof det === 'string' ? det : det?.message) || 'Erro ao redefinir password');
      setPasswordModal((prev) => ({ ...prev, loading: false }));
    }
  };

  const handleToggleStatus = async (company) => {
    const newStatus = company.status === 'suspended' ? 'active' : 'suspended';
    try {
      await api.put(`/superadmin/companies/${company.id}/status`, { status: newStatus });
      toast.success(`Empresa marcada como ${newStatus === 'active' ? 'Ativa' : 'Suspensa'}`);
      fetchDashboardData();
    } catch (err) {
      toast.error('Erro ao alterar status da empresa');
    }
  };

  if (loading) {
    return (
      <div className="flex h-screen bg-zinc-950 items-center justify-center">
        <Loader2 className="h-10 w-10 animate-spin text-yellow-400" />
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100 p-4 sm:p-8 space-y-8 max-w-7xl mx-auto">
      {/* Top SuperAdmin Bar */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-6 border-b border-zinc-800/80">
        <div className="flex items-center gap-3">
          <div className="h-12 w-12 rounded-2xl bg-gradient-to-tr from-yellow-500/20 to-purple-500/20 border border-yellow-400/30 flex items-center justify-center text-yellow-400">
            <Crown size={24} />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-2xl sm:text-3xl font-black uppercase tracking-tight text-white">
                DOMOS <span className="text-yellow-400">Master Backoffice</span>
              </h1>
              <Badge className="bg-purple-500/20 text-purple-300 border border-purple-500/40 text-[10px] font-mono uppercase">
                Super Admin
              </Badge>
            </div>
            <p className="text-xs text-zinc-400">
              Painel de Controlo SaaS · Faturação, Custos de IA, Planos e Gestão de Clientes
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <Button
            onClick={() => navigate('/')}
            variant="outline"
            className="rounded-full border-zinc-700 bg-zinc-900 hover:bg-zinc-800 text-zinc-200 text-xs font-semibold"
          >
            <ExternalLink size={14} className="mr-1.5" /> Entrar no App DOMOS
          </Button>
          <Button
            onClick={logout}
            variant="ghost"
            className="rounded-full text-zinc-400 hover:text-red-400 text-xs font-semibold"
          >
            <LogOut size={14} className="mr-1.5" /> Sair
          </Button>
        </div>
      </div>

      {/* KPI Cards Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <Card className="bg-zinc-900/80 border-zinc-800 rounded-3xl relative overflow-hidden">
          <div className="absolute top-0 right-0 h-24 w-24 bg-emerald-500/5 rounded-full blur-2xl pointer-events-none" />
          <CardContent className="p-5">
            <div className="flex items-center justify-between">
              <p className="text-[11px] uppercase tracking-wider font-mono text-zinc-400">MRR Recorrente</p>
              <div className="p-2 rounded-xl bg-emerald-500/10 text-emerald-400">
                <DollarSign size={18} />
              </div>
            </div>
            <h3 className="text-3xl font-black text-white mt-2">{formatEuro(metrics?.mrr)}</h3>
            <p className="text-xs text-emerald-400 mt-1 flex items-center gap-1">
              <TrendingUp size={12} /> ARR: {formatEuro(metrics?.arr)}
            </p>
          </CardContent>
        </Card>

        <Card className="bg-zinc-900/80 border-zinc-800 rounded-3xl relative overflow-hidden">
          <div className="absolute top-0 right-0 h-24 w-24 bg-cyan-500/5 rounded-full blur-2xl pointer-events-none" />
          <CardContent className="p-5">
            <div className="flex items-center justify-between">
              <p className="text-[11px] uppercase tracking-wider font-mono text-zinc-400">Custo Total IA (Tokens)</p>
              <div className="p-2 rounded-xl bg-cyan-500/10 text-cyan-400">
                <BrainCircuit size={18} />
              </div>
            </div>
            <h3 className="text-3xl font-black text-cyan-300 mt-2">{formatEuro(aiCosts?.summary?.total_cost_eur || 0)}</h3>
            <p className="text-xs text-zinc-400 mt-1">
              {formatNumber(aiCosts?.summary?.total_tokens || 0)} tokens processados
            </p>
          </CardContent>
        </Card>

        <Card className="bg-zinc-900/80 border-zinc-800 rounded-3xl relative overflow-hidden">
          <div className="absolute top-0 right-0 h-24 w-24 bg-yellow-500/5 rounded-full blur-2xl pointer-events-none" />
          <CardContent className="p-5">
            <div className="flex items-center justify-between">
              <p className="text-[11px] uppercase tracking-wider font-mono text-zinc-400">Margem Líquida SaaS</p>
              <div className="p-2 rounded-xl bg-yellow-500/10 text-yellow-400">
                <Sparkles size={18} />
              </div>
            </div>
            <h3 className="text-3xl font-black text-white mt-2">
              {aiCosts?.summary?.gross_profit_percent || 99}%
            </h3>
            <p className="text-xs text-yellow-400 mt-1">
              Lucro: {formatEuro(aiCosts?.summary?.gross_profit_eur || metrics?.mrr)} /mês
            </p>
          </CardContent>
        </Card>

        <Card className="bg-zinc-900/80 border-zinc-800 rounded-3xl relative overflow-hidden">
          <div className="absolute top-0 right-0 h-24 w-24 bg-purple-500/5 rounded-full blur-2xl pointer-events-none" />
          <CardContent className="p-5">
            <div className="flex items-center justify-between">
              <p className="text-[11px] uppercase tracking-wider font-mono text-zinc-400">Empresas & Utilizadores</p>
              <div className="p-2 rounded-xl bg-purple-500/10 text-purple-400">
                <Building2 size={18} />
              </div>
            </div>
            <h3 className="text-3xl font-black text-white mt-2">{metrics?.total_companies || 0}</h3>
            <p className="text-xs text-zinc-400 mt-1">
              {metrics?.total_users || 0} utilizadores ativos
            </p>
          </CardContent>
        </Card>
      </div>

      {/* Main Tabs */}
      <Tabs value={activeTab} onValueChange={setActiveTab} className="space-y-6">
        <TabsList className="bg-zinc-900 border border-zinc-800 rounded-full p-1">
          <TabsTrigger value="companies" className="rounded-full px-6 py-2 text-xs font-semibold">
            <Building2 size={14} className="mr-2" /> Gestão de Empresas ({filteredCompanies.length})
          </TabsTrigger>
          <TabsTrigger value="ai_costs" className="rounded-full px-6 py-2 text-xs font-semibold">
            <BrainCircuit size={14} className="mr-2 text-cyan-400" /> Custos de Tokens IA ({formatEuro(aiCosts?.summary?.total_cost_eur || 0)})
          </TabsTrigger>
          <TabsTrigger value="users" className="rounded-full px-6 py-2 text-xs font-semibold">
            <Users2 size={14} className="mr-2" /> Todos os Utilizadores ({usersList.length || '...'})
          </TabsTrigger>
          <TabsTrigger value="ops" data-testid="tab-ops" className="rounded-full px-6 py-2 text-xs font-semibold">
            Operação e IA
          </TabsTrigger>
          <TabsTrigger value="demos" data-testid="tab-demos" className="rounded-full px-6 py-2 text-xs font-semibold">
            <Zap size={14} className="mr-2 text-amber-400" /> Demonstrações
          </TabsTrigger>
          <TabsTrigger value="qazero" data-testid="tab-qazero" className="rounded-full px-6 py-2 text-xs font-semibold">
            Checkout QA 0 €
          </TabsTrigger>
        </TabsList>

        <TabsContent value="ops" className="space-y-4">
          <OpsOverviewPanel />
        </TabsContent>

        <TabsContent value="demos" className="space-y-4">
          <DemosPanel />
        </TabsContent>

        <TabsContent value="qazero" className="space-y-4">
          <QaZeroPanel />
        </TabsContent>

        {/* Tab 1: Gestão de Empresas */}
        <TabsContent value="companies" className="space-y-4">
          <div className="flex flex-col sm:flex-row items-center justify-between gap-4">
            <div className="relative flex-1 w-full max-w-md">
              <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 text-zinc-500" size={16} />
              <Input
                placeholder="Pesquisar por empresa, responsável, email ou NIF..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                className="pl-10 bg-zinc-900 border-zinc-800 text-white rounded-full h-11 text-xs"
              />
            </div>

            <div className="flex items-center gap-2 w-full sm:w-auto">
              <select
                value={planFilter}
                onChange={(e) => setPlanFilter(e.target.value)}
                className="bg-zinc-900 border border-zinc-800 text-zinc-200 text-xs rounded-full px-4 h-11 focus:outline-none"
              >
                <option value="all">Todos os Planos</option>
                <option value="start">Domus Start</option>
                <option value="pro">Domus Pro</option>
                <option value="complete">Domus Complete</option>
                <option value="pendente">Sem plano ativado</option>
              </select>

              <Button
                onClick={fetchDashboardData}
                variant="outline"
                className="rounded-full border-zinc-800 bg-zinc-900 hover:bg-zinc-800 h-11 px-4"
              >
                <RefreshCw size={14} />
              </Button>
            </div>
          </div>

          <div className="rounded-3xl border border-zinc-800 bg-zinc-900/60 overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-zinc-950/80 text-zinc-400 uppercase tracking-wider font-mono border-b border-zinc-800">
                  <tr>
                    <th className="p-4">Empresa / Tenant</th>
                    <th className="p-4">Responsável</th>
                    <th className="p-4">Plano & Status</th>
                    <th className="p-4">Uso (Users / Obras)</th>
                    <th className="p-4 text-right">Ações de Gestão</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-800/60">
                  {filteredCompanies.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="p-8 text-center text-zinc-500">
                        Nenhuma empresa encontrada com os filtros selecionados.
                      </td>
                    </tr>
                  ) : (
                    filteredCompanies.map((c) => {
                      const plan = c.subscription?.plan || 'pendente';
                      const isSuspended = c.status === 'suspended';

                      return (
                        <tr key={c.id} className="hover:bg-zinc-800/30 transition">
                          <td className="p-4">
                            <p className="font-bold text-white text-sm">{c.name}</p>
                            <p className="text-zinc-500 text-[11px] font-mono">{c.slug || c.id}</p>
                            {c.nif && <p className="text-zinc-500 text-[10px]">NIF: {c.nif}</p>}
                          </td>

                          <td className="p-4">
                            <p className="font-medium text-zinc-200">{c.owner?.name || '—'}</p>
                            <p className="text-zinc-400 text-[11px]">{c.owner?.email || c.email || '—'}</p>
                          </td>

                          <td className="p-4">
                            <div className="flex items-center gap-2">
                              <Badge
                                className={
                                  plan === 'complete'
                                    ? 'bg-purple-500/20 text-purple-300 border-purple-500/40 uppercase'
                                    : plan === 'pro'
                                    ? 'bg-yellow-500/20 text-yellow-300 border-yellow-500/40 uppercase'
                                    : 'bg-blue-500/20 text-blue-300 border-blue-500/40 uppercase'
                                }
                              >
                                {plan}
                              </Badge>
                              {isSuspended ? (
                                <Badge variant="destructive" className="text-[10px]">Suspensa</Badge>
                              ) : (
                                <Badge variant="outline" className="text-[10px] border-emerald-500/40 text-emerald-400">Ativa</Badge>
                              )}
                            </div>
                            {c.subscription?.is_manual_override && (
                              <p className="text-[10px] text-zinc-500 mt-1">Manual: {c.subscription.manual_override_by}</p>
                            )}
                          </td>

                          <td className="p-4">
                            <p className="text-zinc-300 font-semibold">{c.stats?.users_count || 0} users · {c.stats?.works_count || 0} obras</p>
                            <p className="text-zinc-500 text-[10px]">{c.stats?.invoices_count || 0} faturas geridas</p>
                          </td>

                          <td className="p-4 text-right">
                            <div className="flex items-center justify-end gap-2">
                              <Button
                                size="sm"
                                onClick={() => handleOpenPlanModal(c)}
                                className="h-8 rounded-full bg-yellow-400/15 hover:bg-yellow-400/25 text-yellow-300 border border-yellow-400/30 text-xs font-semibold"
                              >
                                <Crown size={13} className="mr-1" /> Mudar Plano
                              </Button>

                              <Button
                                size="sm"
                                variant="outline"
                                onClick={() => handleOpenPasswordModal(c)}
                                className="h-8 rounded-full border-zinc-700 hover:bg-zinc-800 text-zinc-300 text-xs"
                              >
                                <KeyRound size={13} className="mr-1" /> Reset Senha
                              </Button>

                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => handleToggleStatus(c)}
                                className={`h-8 rounded-full text-xs ${isSuspended ? 'text-emerald-400 hover:text-emerald-300' : 'text-zinc-500 hover:text-red-400'}`}
                              >
                                {isSuspended ? 'Reativar' : 'Suspender'}
                              </Button>
                            </div>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </TabsContent>

        {/* Tab 2: Custos de Tokens IA */}
        <TabsContent value="ai_costs" className="space-y-6">
          {/* Summary Box */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <Card className="bg-zinc-900/70 border-zinc-800 rounded-3xl p-5">
              <p className="text-[11px] uppercase tracking-wider font-mono text-zinc-400">Total Gasto em IA</p>
              <h3 className="text-2xl font-black text-cyan-400 mt-1">
                {formatEuro(aiCosts?.summary?.total_cost_eur || 0)} <span className="text-xs text-zinc-400">(${aiCosts?.summary?.total_cost_usd || 0})</span>
              </h3>
              <p className="text-xs text-zinc-500 mt-1">Custo médio por cliente: {formatEuro(aiCosts?.summary?.avg_cost_per_company_eur || 0)}/mês</p>
            </Card>

            <Card className="bg-zinc-900/70 border-zinc-800 rounded-3xl p-5">
              <p className="text-[11px] uppercase tracking-wider font-mono text-zinc-400">Volume de Processamento</p>
              <h3 className="text-2xl font-black text-white mt-1">{formatNumber(aiCosts?.summary?.total_tokens || 0)} Tokens</h3>
              <p className="text-xs text-zinc-500 mt-1">{formatNumber(aiCosts?.summary?.total_calls || 0)} chamadas ao Google Gemini</p>
            </Card>

            <Card className="bg-zinc-900/70 border-zinc-800 rounded-3xl p-5">
              <p className="text-[11px] uppercase tracking-wider font-mono text-zinc-400">Margem de Lucro SaaS</p>
              <h3 className="text-2xl font-black text-emerald-400 mt-1">{aiCosts?.summary?.gross_profit_percent || 99}%</h3>
              <p className="text-xs text-emerald-500 mt-1">Receita {formatEuro(aiCosts?.summary?.total_mrr || 0)} vs Custo {formatEuro(aiCosts?.summary?.total_cost_eur || 0)}</p>
            </Card>
          </div>

          {/* Consumo por Módulo */}
          <Card className="bg-zinc-900/50 border-zinc-800/80 rounded-3xl p-6">
            <CardHeader className="p-0 pb-4">
              <CardTitle className="text-sm font-bold uppercase tracking-wider text-zinc-300 flex items-center gap-2">
                <Cpu size={16} className="text-cyan-400" /> Consumo por Módulo de Inteligência Artificial
              </CardTitle>
            </CardHeader>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
              {(aiCosts?.by_module || []).map((m) => (
                <div key={m.module} className="bg-zinc-950/80 border border-zinc-800/80 rounded-2xl p-4 space-y-1.5">
                  <p className="font-bold text-xs text-zinc-200">{m.name}</p>
                  <div className="flex items-center justify-between text-xs">
                    <span className="text-zinc-500">{formatNumber(m.calls)} chamadas</span>
                    <span className="font-mono text-cyan-400 font-bold">{formatEuro(m.cost_eur)}</span>
                  </div>
                  <p className="text-[10px] text-zinc-500 font-mono">{formatNumber(m.tokens)} tokens</p>
                </div>
              ))}
            </div>
          </Card>

          {/* Tabela de Consumo por Empresa */}
          <div className="space-y-2">
            <h3 className="text-xs font-mono uppercase tracking-wider text-zinc-400">Consumo de IA & Margem de Lucro por Empresa Cliente</h3>
            <div className="rounded-3xl border border-zinc-800 bg-zinc-900/60 overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-zinc-950/80 text-zinc-400 uppercase tracking-wider font-mono border-b border-zinc-800">
                    <tr>
                      <th className="p-4">Empresa Cliente</th>
                      <th className="p-4">Plano Atual</th>
                      <th className="p-4">Chamadas IA</th>
                      <th className="p-4">Tokens Consumidos</th>
                      <th className="p-4">Custo IA (€)</th>
                      <th className="p-4">Mensalidade</th>
                      <th className="p-4 text-right">Margem Líquida (%)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-800/60">
                    {(aiCosts?.by_company || []).map((c) => (
                      <tr key={c.company_id} className="hover:bg-zinc-800/30 transition">
                        <td className="p-4 font-bold text-white">{c.company_name}</td>
                        <td className="p-4">
                          <Badge variant="outline" className="uppercase text-[10px]">{c.plan}</Badge>
                        </td>
                        <td className="p-4 text-zinc-300 font-semibold">{formatNumber(c.total_calls)}</td>
                        <td className="p-4 text-zinc-400 font-mono">{formatNumber(c.total_tokens)}</td>
                        <td className="p-4 text-cyan-400 font-mono font-bold">{formatEuro(c.cost_eur)}</td>
                        <td className="p-4 text-zinc-300 font-mono">{formatEuro(c.monthly_revenue_eur)}</td>
                        <td className="p-4 text-right">
                          <span className="font-bold text-emerald-400">{c.margin_percent}%</span>
                          <span className="text-[10px] text-zinc-500 block">Lucro: {formatEuro(c.margin_eur)}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </TabsContent>

        {/* Tab 3: Todos os Utilizadores */}
        <TabsContent value="users" className="space-y-4">
          <div className="rounded-3xl border border-zinc-800 bg-zinc-900/60 overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-zinc-950/80 text-zinc-400 uppercase tracking-wider font-mono border-b border-zinc-800">
                  <tr>
                    <th className="p-4">Utilizador</th>
                    <th className="p-4">Email</th>
                    <th className="p-4">Empresa Associada</th>
                    <th className="p-4">Cargo / Função</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-800/60">
                  {usersList.map((u) => (
                    <tr key={u.id} className="hover:bg-zinc-800/30 transition">
                      <td className="p-4 font-bold text-white">{u.name}</td>
                      <td className="p-4 text-zinc-300 font-mono">{u.email}</td>
                      <td className="p-4 text-zinc-400">{u.company_name || '—'}</td>
                      <td className="p-4">
                        <Badge className={u.is_superadmin ? 'bg-purple-500/20 text-purple-300 border-purple-500/40' : 'bg-zinc-800 text-zinc-300'}>
                          {u.is_superadmin ? 'Super Admin' : u.role}
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </TabsContent>
      </Tabs>

      {/* Modal: Mudar Plano Manualmente */}
      <Dialog open={planModal.open} onOpenChange={(open) => !open && setPlanModal((p) => ({ ...p, open: false }))}>
        <DialogContent className="bg-zinc-950 border-zinc-800 rounded-3xl max-w-lg text-white">
          <DialogHeader>
            <DialogTitle className="text-xl font-black uppercase tracking-tight flex items-center gap-2">
              <Crown size={20} className="text-yellow-400" />
              Ativar Plano (administrativo)
            </DialogTitle>
            <DialogDescription className="text-zinc-400 text-xs">
              Ativação manual, sem Stripe e sem cobrança, para <span className="text-white font-bold">{planModal.company?.name}</span>. O Start (15,90 €, pagamento único) tem de estar ativo antes do Pro/Complete (30 dias, renovação manual).
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 pt-2">
            <div>
              <Label className="text-xs text-zinc-400 uppercase">Selecionar Plano</Label>
              <select
                value={planModal.plan}
                onChange={(e) => setPlanModal((p) => ({ ...p, plan: e.target.value }))}
                className="w-full mt-1.5 bg-zinc-900 border border-zinc-800 text-white rounded-xl p-3 text-sm focus:outline-none"
              >
                <option value="start">Domus Start — 15,90 € (uma vez, sem IA)</option>
                <option value="pro">Domus Pro — 14,90 € / 30 dias (4 módulos de IA)</option>
                <option value="complete">Domus Complete — 29,90 € / 30 dias (8 módulos de IA)</option>
              </select>
            </div>

            {planModal.plan !== 'start' && (
              <div>
                <Label className="text-xs text-zinc-400 uppercase">Duração (dias, máx. 31)</Label>
                <input
                  type="number" min="1" max="31"
                  value={planModal.days}
                  onChange={(e) => setPlanModal((p) => ({ ...p, days: e.target.value }))}
                  className="w-full mt-1.5 bg-zinc-900 border border-zinc-800 text-white rounded-xl p-3 text-sm focus:outline-none"
                />
                <p className="text-[11px] text-zinc-500 mt-1">Repetir o mesmo plano ainda válido prolonga a partir do fim atual (renovação manual).</p>
              </div>
            )}

            <Button
              onClick={handleSavePlan}
              disabled={planModal.loading}
              className="w-full mt-4 h-12 rounded-full bg-yellow-400 hover:bg-yellow-500 text-zinc-950 font-bold uppercase tracking-wider text-xs"
            >
              {planModal.loading ? <Loader2 className="animate-spin" size={16} /> : 'Ativar plano'}
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* Modal: Redefinir Password do Gestor */}
      <Dialog open={passwordModal.open} onOpenChange={(open) => !open && setPasswordModal((p) => ({ ...p, open: false }))}>
        <DialogContent className="bg-zinc-950 border-zinc-800 rounded-3xl max-w-md text-white">
          <DialogHeader>
            <DialogTitle className="text-xl font-black uppercase tracking-tight flex items-center gap-2">
              <KeyRound size={20} className="text-yellow-400" />
              Redefinir Password
            </DialogTitle>
            <DialogDescription className="text-zinc-400 text-xs">
              Defina uma nova senha para o responsável da empresa <span className="text-white font-bold">{passwordModal.company?.name}</span> ({passwordModal.company?.owner?.email}).
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 pt-2">
            <div>
              <Label className="text-xs text-zinc-400 uppercase">Nova Password</Label>
              <Input
                type="text"
                placeholder="Insira a nova senha (mínimo 6 caracteres)"
                value={passwordModal.newPassword}
                onChange={(e) => setPasswordModal((p) => ({ ...p, newPassword: e.target.value }))}
                className="mt-1.5 bg-zinc-900 border-zinc-800 text-white rounded-xl h-11 text-sm"
              />
            </div>

            <Button
              onClick={handleSavePassword}
              disabled={passwordModal.loading || !passwordModal.newPassword}
              className="w-full h-12 rounded-full bg-yellow-400 hover:bg-yellow-500 text-zinc-950 font-bold uppercase tracking-wider text-xs"
            >
              {passwordModal.loading ? <Loader2 className="animate-spin" size={16} /> : 'Guardar Nova Senha'}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

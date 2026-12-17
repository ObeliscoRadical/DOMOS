import React from "react";
import { checkoutReturnTarget, rememberCheckoutReturn } from "./lib/checkoutReturn";
import { BrowserRouter, Routes, Route, Navigate, useLocation } from "react-router-dom";
import { AuthProvider, useAuth } from "./contexts/AuthContext";
import { BrandingProvider } from "./contexts/BrandingContext";
import { IndustryProvider } from "./contexts/IndustryContext";
import { CountryProvider } from "./contexts/CountryContext";
import { EntitlementsProvider } from "./contexts/EntitlementsContext";
import { UpsellModal } from "./components/monetization/UpsellModal";
import { Toaster } from "sonner";
import ErrorBoundary from "./components/ErrorBoundary";
import Sidebar from "./components/Sidebar";
import NotificationsBell from "./components/NotificationsBell";
import LoginPage from "./pages/LoginPage";
import DashboardPage from "./pages/DashboardPage";
import OrcamentosPage from "./pages/OrcamentosPage";
import PropostasPage from "./pages/PropostasPage";
import ObrasPage from "./pages/ObrasPage";
import AgendaPage from "./pages/AgendaPage";
import MateriaisPage from "./pages/MateriaisPage";
import MaoDeObraPage from "./pages/MaoDeObraPage";
import ProdutividadesPage from "./pages/ProdutividadesPage";
import DefinicoesPage from "./pages/DefinicoesPage";
import NegociacaoPage from "./pages/NegociacaoPage";
import LegendaQuadroPage from "./pages/LegendaQuadroPage";
import MascaraDinPage from "./pages/MascaraDinPage";
import UtilizadoresPage from "./pages/UtilizadoresPage";
import EmpresasPage from "./pages/EmpresasPage";
import BibliotecaPage from "./pages/BibliotecaPage";
import FuncionariosPage from "./pages/FuncionariosPage";
import AssiduidadePage from "./pages/AssiduidadePage";
import ProcessamentoSalarialPage from "./pages/ProcessamentoSalarialPage";
import CreditosPage from "./pages/CreditosPage";
import CustosFixosPage from "./pages/CustosFixosPage";
import ConfiguracoesSalariaisPage from "./pages/ConfiguracoesSalariaisPage";
import PublicSignPage from "./pages/PublicSignPage";
import DespesasPage from "./pages/DespesasPage";
import FaturasPage from "./pages/FaturasPage";
import DashboardFinanceiroPage from "./pages/DashboardFinanceiroPage";
import RelatoriosPage from "./pages/RelatoriosPage";
import GuiasPage from "./pages/GuiasPage";
import PipelinePage from "./pages/PipelinePage";
import PontoEquilibrioPage from "./pages/PontoEquilibrioPage";
import ContabilistaPage from "./pages/ContabilistaPage";
import TechDashboardPage from "./pages/TechDashboardPage";
import TechExecucaoPage from "./pages/TechExecucaoPage";
import TechObraDetailPage from "./pages/TechObraDetailPage";
import TechGuideDetailPage from "./pages/TechGuideDetailPage";
import TechAgendaPage from "./pages/TechAgendaPage";
import TechPontoPage from "./pages/TechPontoPage";
import TechChatPage from "./pages/TechChatPage";
import TechPerfilPage from "./pages/TechPerfilPage";
import AdminMensagensTecnicosPage from "./pages/AdminMensagensTecnicosPage";
import CaixaObraPage from "./pages/CaixaObraPage";
import PedidosServicoPage from "./pages/PedidosServicoPage";
import WidgetPedidoPage from "./pages/WidgetPedidoPage";
import RelatoriosPontoPage from "./pages/RelatoriosPontoPage";
import PontoGPSPage from "./pages/PontoGPSPage";
import TechPedidosPage from "./pages/TechPedidosPage";
import PerfilClientePage from "./pages/PerfilClientePage";
import AnaliseBancariaPage from "./pages/AnaliseBancariaPage";
import ContasPrevistasPage from "./pages/ContasPrevistasPage";
import CustosRecorrentesPage from "./pages/CustosRecorrentesPage";
import CfoVirtualPage from "./pages/CfoVirtualPage";
import PlanosPage from "./pages/PlanosPage";
import QaZeroPage from "./pages/QaZeroPage";
import SuperAdminPage from "./pages/SuperAdminPage";
import PrivacidadePage from "./pages/PrivacidadePage";
import TechLayout from "./components/TechLayout";

const LoadingScreen = () => (
  <div
    className="min-h-screen flex items-center justify-center"
    style={{
      background: 'radial-gradient(circle at top, rgba(var(--brand-primary-rgb), 0.12), transparent 28%), linear-gradient(180deg, var(--brand-surface-alt) 0%, #09090b 100%)',
    }}
  >
    <div className="flex flex-col items-center gap-4">
      <div
        className="h-8 w-8 rounded-full animate-spin"
        style={{
          borderWidth: '2px',
          borderStyle: 'solid',
          borderColor: 'var(--brand-primary)',
          borderTopColor: 'transparent',
        }}
      />
      <p className="text-zinc-400 text-sm font-medium">A carregar...</p>
    </div>
  </div>
);

function Layout({ children }) {
  const { user } = useAuth();
  // Em ecrãs pequenos (< lg) o menu lateral é uma gaveta aberta por um botão; em ecrãs grandes fica fixo.
  const [navOpen, setNavOpen] = React.useState(false);
  const { pathname } = useLocation();
  React.useEffect(() => { setNavOpen(false); }, [pathname]);
  return (
    <div
      className="flex min-h-screen"
      style={{
        background: 'radial-gradient(circle at top right, rgba(var(--brand-primary-rgb), 0.08), transparent 24%), linear-gradient(180deg, var(--brand-surface-alt) 0%, #09090b 100%)',
      }}
    >
      <button
        type="button"
        data-testid="mobile-menu-toggle"
        aria-label={navOpen ? 'Fechar menu' : 'Abrir menu'}
        aria-expanded={navOpen}
        onClick={() => setNavOpen((v) => !v)}
        className="fixed left-3 top-3 z-[60] flex h-11 w-11 items-center justify-center rounded-xl border border-zinc-700 bg-zinc-900/95 text-zinc-100 lg:hidden"
      >
        <span className="text-xl leading-none">{navOpen ? '✕' : '☰'}</span>
      </button>
      {navOpen && <div data-testid="mobile-menu-overlay" className="fixed inset-0 z-40 bg-black/60 lg:hidden" onClick={() => setNavOpen(false)} />}
      <Sidebar open={navOpen} />
      <main className="min-w-0 flex-1 ml-0 lg:ml-72 p-4 pt-16 md:p-8 md:pt-16 lg:p-10 lg:pt-10 relative">
        <div className="absolute top-4 right-4 md:right-8 lg:right-10 z-40">
          <NotificationsBell />
        </div>
        {user?.is_demo && (
          <div data-testid="demo-banner" className="mb-4 rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-2 text-xs text-amber-200">
            Demonstração · termina às {new Date(user.demo_expires_at).toLocaleString('pt-PT')} · sem compras nem cobranças · integrações externas desligadas
          </div>
        )}
        {children}
      </main>
    </div>
  );
}

function ProtectedRoute({ children, module: moduleKey }) {
  const { user, loading } = useAuth();
  if (loading) return <LoadingScreen />;
  if (!user) return <Navigate to="/login" replace />;
  // Se for técnico, redireciona-o para o portal técnico
  if (user.__kind === 'tech') return <Navigate to="/tech" replace />;

  // Super Admin tem acesso irrestrito
  if (isUserSuperAdmin(user)) return <Layout>{children}</Layout>;

  // Verificar se a empresa tem plano ativo contratado
  const hasActivePlan = user.company_has_plan === true;
  if (!hasActivePlan) {
    return <Navigate to="/planos?required=true" replace />;
  }

  // Verificação granular de módulo (se o Route especificou uma chave)
  if (moduleKey && user.role !== 'admin') {
    const perms = user.module_permissions;
    if (perms && perms[moduleKey] !== true) {
      return <Layout><div className="p-8 text-center text-zinc-400" data-testid="no-permission-msg">
        <p className="text-2xl font-bold text-yellow-400 mb-2">Sem permissão</p>
        <p className="text-sm">Não tem acesso a este módulo. Contacte o administrador.</p>
      </div></Layout>;
    }
  }
  return <Layout>{children}</Layout>;
}

function TechProtectedRoute({ children }) {
  const { user, loading } = useAuth();
  if (loading) return <LoadingScreen />;
  if (!user) return <Navigate to="/login" replace />;
  // Permite: técnico (employees), admin (supervisor), OU user com permissão tech_portal
  const isTech = user.__kind === 'tech';
  const isAdmin = user.role === 'admin';
  const hasTechPerm = user.module_permissions?.tech_portal === true;
  if (!isTech && !isAdmin && !hasTechPerm) return <Navigate to="/" replace />;
  return <TechLayout>{children}</TechLayout>;
}

function PlanosProtectedRoute({ children }) {
  const { user, loading } = useAuth();
  if (loading) return <LoadingScreen />;
  if (!user) return <Navigate to="/login" replace />;
  if (user.__kind === 'tech') return <Navigate to="/tech" replace />;
  return <Layout>{children}</Layout>;
}

function isUserSuperAdmin(user) {
  if (!user) return false;
  // Privilégio decidido pelo servidor (persistido); nunca deduzido do e-mail.
  return user.is_superadmin === true || user.role === 'superadmin';
}

function SuperAdminProtectedRoute({ children }) {
  const { user, loading } = useAuth();
  if (loading) return <LoadingScreen />;
  if (!user) return <Navigate to="/login" replace />;
  if (!isUserSuperAdmin(user)) return <Navigate to="/" replace />;
  return children;
}

function LoginRoute() {
  const { user, loading } = useAuth();
  if (loading) return <LoadingScreen />;
  if (user) {
    if (isUserSuperAdmin(user)) {
      return <Navigate to="/superadmin" replace />;
    }
    return <Navigate to={user.__kind === 'tech' ? '/tech' : '/'} replace />;
  }
  return <LoginPage />;
}

function CatchAllRoute() {
  const { user, loading } = useAuth();
  if (loading) return <LoadingScreen />;
  if (user?.__kind === 'tech') return <Navigate to="/tech" replace />;
  return <Navigate to="/" replace />;
}

// «/» é também o destino do regresso do Stripe (/?checkout=success|cancel): redireciona no cliente para /planos,
// sem pedir nada ao servidor estático. Sem sessão, guarda o destino e passa pelo login. Sem o parâmetro, é a raiz normal.
function RootRoute() {
  const { user, loading } = useAuth();
  const { search } = useLocation();
  const target = checkoutReturnTarget(search);
  if (!target) return <ProtectedRoute module="dashboard"><DashboardPage /></ProtectedRoute>;
  if (loading) return <LoadingScreen />;
  if (!user) {
    rememberCheckoutReturn(target);
    return <Navigate to="/login" replace />;
  }
  return <Navigate to={target} replace />;
}

function RouteBoundary({ children }) {
  const { pathname } = useLocation();
  return <ErrorBoundary resetKey={pathname}>{children}</ErrorBoundary>;
}

function App() {
  return (
    <AuthProvider>
      <BrandingProvider>
        <IndustryProvider>
          <CountryProvider>
            <EntitlementsProvider>
              <Toaster richColors position="top-right" />
              <BrowserRouter>
                <UpsellModal />
                <RouteBoundary>
                <Routes>
                <Route path="/login" element={<LoginPage />} />
                <Route path="/privacidade" element={<PrivacidadePage />} />
                <Route path="/public/sign/:token" element={<PublicSignPage />} />
                <Route path="/superadmin" element={<SuperAdminProtectedRoute><SuperAdminPage /></SuperAdminProtectedRoute>} />
                <Route path="/" element={<RootRoute />} />
                <Route path="/orcamentos" element={<ProtectedRoute module="orcamentos"><OrcamentosPage /></ProtectedRoute>} />
                <Route path="/propostas" element={<ProtectedRoute module="propostas"><PropostasPage /></ProtectedRoute>} />
                <Route path="/negociacao" element={<ProtectedRoute module="propostas"><NegociacaoPage /></ProtectedRoute>} />
                <Route path="/legenda-quadro" element={<ProtectedRoute module="propostas"><LegendaQuadroPage /></ProtectedRoute>} />
                <Route path="/mascara-din" element={<ProtectedRoute module="propostas"><MascaraDinPage /></ProtectedRoute>} />
                <Route path="/obras" element={<ProtectedRoute module="obras"><ObrasPage /></ProtectedRoute>} />
                <Route path="/agenda" element={<ProtectedRoute module="agenda"><AgendaPage /></ProtectedRoute>} />
                <Route path="/materiais" element={<ProtectedRoute module="materiais"><MateriaisPage /></ProtectedRoute>} />
                <Route path="/mao-de-obra" element={<ProtectedRoute module="materiais"><MaoDeObraPage /></ProtectedRoute>} />
                <Route path="/produtividades" element={<ProtectedRoute module="materiais"><ProdutividadesPage /></ProtectedRoute>} />
                <Route path="/utilizadores" element={<ProtectedRoute module="utilizadores"><UtilizadoresPage /></ProtectedRoute>} />
                <Route path="/empresas" element={<ProtectedRoute module="utilizadores"><EmpresasPage /></ProtectedRoute>} />
                <Route path="/biblioteca" element={<ProtectedRoute module="biblioteca"><BibliotecaPage /></ProtectedRoute>} />
                <Route path="/funcionarios" element={<ProtectedRoute module="funcionarios"><FuncionariosPage /></ProtectedRoute>} />
                <Route path="/assiduidade" element={<ProtectedRoute module="assiduidade"><AssiduidadePage /></ProtectedRoute>} />
                <Route path="/processamento-salarial" element={<ProtectedRoute module="salarios"><ProcessamentoSalarialPage /></ProtectedRoute>} />
                <Route path="/creditos" element={<ProtectedRoute module="salarios"><CreditosPage /></ProtectedRoute>} />
                <Route path="/custos-fixos" element={<ProtectedRoute module="custos_fixos"><CustosFixosPage /></ProtectedRoute>} />
                <Route path="/config-salariais" element={<ProtectedRoute module="salarios"><ConfiguracoesSalariaisPage /></ProtectedRoute>} />
                <Route path="/despesas" element={<ProtectedRoute module="despesas"><DespesasPage /></ProtectedRoute>} />
                <Route path="/faturas" element={<ProtectedRoute module="faturas"><FaturasPage /></ProtectedRoute>} />
                <Route path="/financeiro" element={<ProtectedRoute module="financeiro"><DashboardFinanceiroPage /></ProtectedRoute>} />
                <Route path="/relatorios" element={<ProtectedRoute module="relatorios"><RelatoriosPage /></ProtectedRoute>} />
                <Route path="/guias" element={<ProtectedRoute module="transporte_guias"><GuiasPage /></ProtectedRoute>} />
                <Route path="/pipeline" element={<ProtectedRoute module="obras"><PipelinePage /></ProtectedRoute>} />
                <Route path="/ponto-equilibrio" element={<ProtectedRoute module="ponto_equilibrio"><PontoEquilibrioPage /></ProtectedRoute>} />
                <Route path="/contabilista" element={<ProtectedRoute module="contabilista"><ContabilistaPage /></ProtectedRoute>} />
                <Route path="/qa-start" element={<PlanosProtectedRoute><QaZeroPage /></PlanosProtectedRoute>} />
                <Route path="/planos" element={<PlanosProtectedRoute><PlanosPage /></PlanosProtectedRoute>} />
                <Route path="/faturacao" element={<PlanosProtectedRoute><PlanosPage /></PlanosProtectedRoute>} />
                <Route path="/definicoes" element={<ProtectedRoute module="configuracoes"><DefinicoesPage /></ProtectedRoute>} />
                <Route path="/mensagens-tecnicos" element={<ProtectedRoute module="funcionarios"><AdminMensagensTecnicosPage /></ProtectedRoute>} />
                <Route path="/caixa-obra" element={<ProtectedRoute module="obras"><CaixaObraPage /></ProtectedRoute>} />
                <Route path="/pedidos-servico" element={<ProtectedRoute module="obras"><PedidosServicoPage /></ProtectedRoute>} />
                <Route path="/ponto-gps" element={<ProtectedRoute module="assiduidade"><PontoGPSPage /></ProtectedRoute>} />
                <Route path="/relatorios-ponto" element={<ProtectedRoute module="assiduidade"><RelatoriosPontoPage /></ProtectedRoute>} />
                <Route path="/pedido-servico" element={<WidgetPedidoPage />} />
                <Route path="/perfil-cliente" element={<ProtectedRoute module="obras"><PerfilClientePage /></ProtectedRoute>} />
                <Route path="/analise-bancaria" element={<ProtectedRoute module="financeiro"><AnaliseBancariaPage /></ProtectedRoute>} />
                <Route path="/contas-previstas" element={<ProtectedRoute module="financeiro"><ContasPrevistasPage /></ProtectedRoute>} />
                <Route path="/custos-recorrentes" element={<ProtectedRoute module="financeiro"><CustosRecorrentesPage /></ProtectedRoute>} />
                <Route path="/cfo-virtual" element={<ProtectedRoute module="financeiro"><CfoVirtualPage /></ProtectedRoute>} />
                <Route path="/tech" element={<TechProtectedRoute><TechDashboardPage /></TechProtectedRoute>} />
                <Route path="/tech/pedidos" element={<TechProtectedRoute><TechPedidosPage /></TechProtectedRoute>} />
                <Route path="/tech/execucao" element={<TechProtectedRoute><TechExecucaoPage /></TechProtectedRoute>} />
                <Route path="/tech/execucao/:workId" element={<TechProtectedRoute><TechExecucaoPage /></TechProtectedRoute>} />
                <Route path="/tech/obra/:workId" element={<TechProtectedRoute><TechObraDetailPage /></TechProtectedRoute>} />
                <Route path="/tech/guias/:id" element={<TechProtectedRoute><TechGuideDetailPage /></TechProtectedRoute>} />
                <Route path="/tech/agenda" element={<TechProtectedRoute><TechAgendaPage /></TechProtectedRoute>} />
                <Route path="/tech/ponto" element={<TechProtectedRoute><TechPontoPage /></TechProtectedRoute>} />
                <Route path="/tech/chat" element={<TechProtectedRoute><TechChatPage /></TechProtectedRoute>} />
                <Route path="/tech/perfil" element={<TechProtectedRoute><TechPerfilPage /></TechProtectedRoute>} />
                <Route path="*" element={<CatchAllRoute />} />
              </Routes>
                </RouteBoundary>
            </BrowserRouter>
          </EntitlementsProvider>
        </CountryProvider>
      </IndustryProvider>
    </BrandingProvider>
  </AuthProvider>
  );
}

export default App;

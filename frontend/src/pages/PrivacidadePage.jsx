import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Shield, Lock, FileText, CheckCircle2, ArrowLeft, Building2, HelpCircle } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Badge } from '@/components/ui/badge';

export default function PrivacidadePage() {
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState('privacidade');

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100 p-4 sm:p-8 max-w-5xl mx-auto space-y-8">
      {/* Top Header */}
      <div className="flex items-center justify-between pb-6 border-b border-zinc-800">
        <Button
          onClick={() => navigate(-1)}
          variant="outline"
          className="rounded-full border-zinc-800 bg-zinc-900 hover:bg-zinc-800 text-zinc-300 text-xs"
        >
          <ArrowLeft size={14} className="mr-1.5" /> Voltar
        </Button>

        <Badge variant="outline" className="border-yellow-400/40 text-yellow-400 bg-yellow-400/10 font-mono text-xs uppercase px-3 py-1">
          RGPD / GDPR Compliant
        </Badge>
      </div>

      <div className="text-center space-y-3 max-w-2xl mx-auto">
        <h1 className="text-3xl sm:text-4xl font-black uppercase tracking-tight text-white">
          Privacidade & Termos de Serviço
        </h1>
        <p className="text-sm text-zinc-400">
          Transparência, proteção de dados e termos legais da plataforma <span className="text-yellow-400 font-bold">DOMOS SaaS</span>.
        </p>
      </div>

      {/* Tabs */}
      <Tabs value={activeTab} onValueChange={setActiveTab} className="space-y-6">
        <div className="flex justify-center">
          <TabsList className="bg-zinc-900 border border-zinc-800 rounded-full p-1">
            <TabsTrigger value="privacidade" className="rounded-full px-6 py-2 text-xs font-semibold">
              <Shield size={14} className="mr-2 text-yellow-400" /> Política de Privacidade (RGPD)
            </TabsTrigger>
            <TabsTrigger value="termos" className="rounded-full px-6 py-2 text-xs font-semibold">
              <FileText size={14} className="mr-2 text-blue-400" /> Termos de Serviço
            </TabsTrigger>
          </TabsList>
        </div>

        {/* Tab 1: Política de Privacidade */}
        <TabsContent value="privacidade" className="bg-zinc-900/50 border border-zinc-800/80 rounded-3xl p-6 sm:p-10 space-y-8 text-sm leading-relaxed text-zinc-300">
          <section className="space-y-3">
            <h2 className="text-xl font-black uppercase tracking-tight text-white flex items-center gap-2">
              <Shield size={20} className="text-yellow-400" /> 1. Responsável pelo Tratamento de Dados
            </h2>
            <p>
              A presente Política de Privacidade regula o tratamento de dados pessoais recolhidos através da plataforma de gestão <strong>DOMOS</strong>, operada em conformidade com o <strong>Regulamento Geral sobre a Proteção de Dados (RGPD — Regulamento UE 2016/679)</strong> e a Lei n.º 58/2019 de 8 de agosto (Legislação de Proteção de Dados em Portugal).
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-black uppercase tracking-tight text-white flex items-center gap-2">
              <Lock size={20} className="text-yellow-400" /> 2. Dados Recolhidos e Finalidade
            </h2>
            <p>O DOMOS recolhe e trata estritamente os dados necessários para a prestação dos serviços de gestão empresarial:</p>
            <ul className="list-disc list-inside space-y-1.5 pl-2 text-zinc-400">
              <li><strong>Dados de Conta & Empresa:</strong> Nome, email, telefone, NIF e morada fiscal para criação de tenant e faturação.</li>
              <li><strong>Dados Comerciais & Obras:</strong> Orçamentos, propostas, medições e faturas geradas pela atividade da sua empresa.</li>
              <li><strong>Dados de Assiduidade e Localização GPS:</strong> As coordenadas GPS dos funcionários são recolhidas <em>exclusivamente no momento pontual de registo de ponto (check-in/check-out)</em> ou durante o atendimento a ordens de serviço ativas, para validação de presenças e cumprimento de obrigações laborais, não existindo rastreio contínuo invasivo fora do horário de trabalho.</li>
            </ul>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-black uppercase tracking-tight text-white flex items-center gap-2">
              <CheckCircle2 size={20} className="text-yellow-400" /> 3. Inteligência Artificial e Sigilo de Documentos
            </h2>
            <p>
              O DOMOS integra capacidades avançadas de Inteligência Artificial (modelos NVIDIA Nemotron) para a extração automática de dados de faturas, recibos e orçamentos.
            </p>
            <p className="bg-zinc-950 p-4 rounded-2xl border border-zinc-800 text-xs text-zinc-400">
              <strong>Garantia de Confidencialidade:</strong> Os documentos e dados fiscais enviados para reconhecimento óptico e análise financeira via IA são processados sob ligações encriptadas e <strong>nunca são partilhados nem utilizados para treino de modelos públicos</strong> de inteligência artificial.
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-black uppercase tracking-tight text-white flex items-center gap-2">
              <Building2 size={20} className="text-yellow-400" /> 4. Pagamentos Seguros (Stripe)
            </h2>
            <p>
              O processamento de pagamentos de subscrição mensal ou anual é realizado através da infraestrutura certificada da <strong>Stripe Inc.</strong> (em conformidade com o padrão internacional de segurança PCI-DSS Nível 1).
            </p>
            <p>
              O DOMOS <strong>não guarda nem tem acesso</strong> aos números completos de cartões de crédito ou códigos CVC dos utilizadores.
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-black uppercase tracking-tight text-white flex items-center gap-2">
              <HelpCircle size={20} className="text-yellow-400" /> 5. Direitos dos Titulares dos Dados
            </h2>
            <p>
              Nos termos do RGPD, o titular dos dados tem o direito de solicitar o acesso, retificação, oposição, limitação de tratamento, portabilidade e apagamento definitivo dos seus dados pessoais (&quot;direito a ser esquecido&quot;).
            </p>
            <p className="text-xs text-zinc-500">
              Para exercer qualquer destes direitos ou apresentar questões sobre privacidade, contacte o nosso Encarregado de Proteção de Dados através do email: <strong>suporte@domos.pt</strong> ou diretamente junto da Comissão Nacional de Proteção de Dados (CNPD).
            </p>
          </section>
        </TabsContent>

        {/* Tab 2: Termos de Serviço */}
        <TabsContent value="termos" className="bg-zinc-900/50 border border-zinc-800/80 rounded-3xl p-6 sm:p-10 space-y-8 text-sm leading-relaxed text-zinc-300">
          <section className="space-y-3">
            <h2 className="text-xl font-black uppercase tracking-tight text-white flex items-center gap-2">
              <FileText size={20} className="text-blue-400" /> 1. Aceitação dos Termos
            </h2>
            <p>
              Ao registar uma conta ou subscrever um plano no DOMOS, a sua empresa concorda integralmente com os presentes Termos de Serviço. A utilização do software destina-se a fins profissionais de gestão operacional, orçamentação e finanças.
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-black uppercase tracking-tight text-white flex items-center gap-2">
              <CheckCircle2 size={20} className="text-blue-400" /> 2. Subscrições, Faturação e Cancelamento
            </h2>
            <ul className="list-disc list-inside space-y-1.5 pl-2 text-zinc-400">
              <li><strong>Planos e Preços:</strong> Os valores dos planos (Starter, Pro, Enterprise) são faturados de forma recorrente (mensal ou anual) de acordo com o intervalo selecionado.</li>
              <li><strong>Cancelamento Simples:</strong> O utilizador pode cancelar a renovação da sua subscrição a qualquer momento através do Portal do Cliente Stripe. A subscrição permanecerá ativa até ao fim do período já liquidado.</li>
              <li><strong>Emissão de Faturas:</strong> Todas as faturas com NIF são emitidas eletronicamente no momento do pagamento.</li>
            </ul>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-black uppercase tracking-tight text-white flex items-center gap-2">
              <Lock size={20} className="text-blue-400" /> 3. Segurança e Acesso
            </h2>
            <p>
              O utilizador é responsável por manter a confidencialidade das suas credenciais de acesso. O DOMOS garante o isolamento completo entre empresas clientes (Multi-Tenant) através de arquitetura de base de dados estritamente segregada.
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-xl font-black uppercase tracking-tight text-white flex items-center gap-2">
              <Building2 size={20} className="text-blue-400" /> 4. Lei Aplicável e Jurisdição
            </h2>
            <p>
              Os presentes Termos de Serviço regem-se pela lei portuguesa. Para a resolução de qualquer litígio emergente, convenciona-se a competência exclusiva do foro da Comarca de Lisboa, com renúncia expressa a qualquer outro.
            </p>
          </section>
        </TabsContent>
      </Tabs>
    </div>
  );
}

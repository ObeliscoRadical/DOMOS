import { useState, useEffect, useCallback, useMemo } from 'react';
import api from '../lib/api';
import { useAuth } from '../contexts/AuthContext';
import { useBranding } from '../contexts/BrandingContext';
import { useIndustry } from '../contexts/IndustryContext';
import { useCountry } from '../contexts/CountryContext';
import { useEntitlements } from '../contexts/EntitlementsContext';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Card, CardContent } from '@/components/ui/card';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { BrandLogo } from '@/components/branding/BrandLogo';
import { buildBrandingFromSettings } from '../lib/branding';
import { toast } from 'sonner';
import { Settings, Save, Building2, Percent, Shield, AlertTriangle, Brain, Trash2, Loader2, Wallet, Palette, Upload, RotateCcw, Briefcase, Zap, Check, Lock, Sparkles, Globe } from 'lucide-react';

const formatPct = (v) => `${v}%`;

export default function DefinicoesPage() {
  const { user } = useAuth();
  const { applyBrandingFromSettings } = useBranding();
  const { activities, availableIndustries, updateActivities, refreshProfile } = useIndustry();
  const { country, countryConfig, changeCountry, countriesList } = useCountry();
  const { maxActivities, isStart, isPro, requireFeature } = useEntitlements();
  const [settings, setSettings] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [selectedActivities, setSelectedActivities] = useState(['eletricidade']);
  const [savingActivities, setSavingActivities] = useState(false);
  const [savingCountry, setSavingCountry] = useState(false);

  const fetchSettings = useCallback(async () => {
    try {
      const { data } = await api.get('/system-settings');
      setSettings(data);
    } catch (err) { console.error(err.message); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { fetchSettings(); }, [fetchSettings]);

  useEffect(() => {
    if (activities && activities.length > 0) {
      setSelectedActivities(activities);
    }
  }, [activities]);

  const save = async () => {
    setSaving(true);
    try {
      const { data } = await api.put('/system-settings', settings);
      setSettings(data);
      applyBrandingFromSettings(data);
      toast.success('Definições guardadas');
    } catch {
      toast.error('Erro ao guardar');
    } finally {
      setSaving(false);
    }
  };

  const handleToggleActivity = (actId) => {
    setSelectedActivities(prev => {
      const exists = prev.includes(actId);
      if (exists) {
        return prev.length > 1 ? prev.filter(x => x !== actId) : prev;
      } else {
        // Verifica se ultrapassa o limite do plano atual
        if (prev.length >= maxActivities) {
          if (isStart) {
            requireFeature(
              'multi_industry_3',
              'Expanda para até 3 Atividades no DOMOS Pro',
              'O plano Start inclui 1 setor de atividade. Faça upgrade para o DOMOS Pro (€29,90/mês) para atuar em até 3 especialidades em simultâneo.'
            );
          } else if (isPro) {
            requireFeature(
              'multi_industry_unlimited',
              'Multisserviços Ilimitados no DOMOS Complete',
              'O plano Pro inclui até 3 setores de atividade. Faça upgrade para o DOMOS Complete (€59,90/mês) para desbloquear todas as especialidades sem limite.'
            );
          }
          return prev;
        }
        return [...prev, actId];
      }
    });
  };

  const handleSaveActivities = async () => {
    setSavingActivities(true);
    try {
      await updateActivities(selectedActivities);
      toast.success('Atividades profissionais atualizadas com sucesso!');
      refreshProfile();
    } catch {
      toast.error('Erro ao atualizar atividades da empresa');
    } finally {
      setSavingActivities(false);
    }
  };

  const updateField = (key, val) => setSettings({ ...settings, [key]: val });
  const updateIndirect = (key, val) => setSettings({ ...settings, indirect_costs: { ...settings.indirect_costs, [key]: parseFloat(val) || 0 } });
  const updateRisk = (key, val) => setSettings({ ...settings, risk_levels: { ...settings.risk_levels, [key]: parseFloat(val) || 0 } });
  const updateCompany = (key, val) => setSettings({ ...settings, company_info: { ...settings.company_info, [key]: val } });
  const updateBranding = (patch) => setSettings((prev) => ({
    ...prev,
    branding: {
      ...(prev?.branding || {}),
      ...patch,
    },
  }));
  const updateTreasury = (key, val) => setSettings({
    ...settings,
    treasury_settings: {
      ...(settings.treasury_settings || { anomaly_threshold_pct: 18 }),
      [key]: parseFloat(val) || 0,
    },
  });

  const brandingPreview = useMemo(() => buildBrandingFromSettings(settings || {}, user || {}), [settings, user]);

  const handleBrandLogoChange = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    if (file.size > 2_500_000) {
      toast.error('O logo deve ter no máximo 2.5MB');
      return;
    }

    const dataUrl = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = reject;
      reader.readAsDataURL(file);
    }).catch(() => null);

    if (!dataUrl || typeof dataUrl !== 'string') {
      toast.error('Não foi possível ler o ficheiro');
      return;
    }

    updateBranding({ logo_data_url: dataUrl, clear_logo: false });
    toast.success('Logo pronto — guarde para aplicar o novo tema');
    event.target.value = '';
  };

  const handleResetBranding = () => {
    updateBranding({ clear_logo: true, logo_data_url: null });
    toast.success('Branding base reposto — guarde para confirmar');
  };

  if (loading || !settings) return <div className="flex justify-center py-16"><div className="h-8 w-8 border-2 border-yellow-400 border-t-transparent rounded-full animate-spin" /></div>;

  const indirects = settings.indirect_costs || {};
  const totalIndirect = Object.values(indirects).reduce((s, v) => s + v, 0);

  return (
    <div data-testid="definicoes-page" className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-4xl font-black uppercase tracking-tight text-white sm:text-5xl">Definições</h1>
          <p className="text-zinc-400 mt-1 font-medium">Configurações do motor de orcamentacao</p>
        </div>
        <Button data-testid="save-settings" onClick={save} disabled={saving} className="rounded-full font-semibold brand-primary-button">
          {saving ? <Loader2 size={16} className="mr-2 animate-spin" /> : <Save size={16} className="mr-2" />} Guardar
        </Button>
      </div>

      <Tabs defaultValue="geral">
        <TabsList className="bg-zinc-900 border border-zinc-800 rounded-full p-1">
          <TabsTrigger value="geral" className="rounded-full data-[state=active]:bg-[var(--brand-primary)] data-[state=active]:text-[var(--brand-on-primary)] text-zinc-400 text-sm"><Settings size={14} className="mr-1" /> Geral</TabsTrigger>
          <TabsTrigger value="indiretos" className="rounded-full data-[state=active]:bg-[var(--brand-primary)] data-[state=active]:text-[var(--brand-on-primary)] text-zinc-400 text-sm"><Percent size={14} className="mr-1" /> Indiretos</TabsTrigger>
          <TabsTrigger value="risco" className="rounded-full data-[state=active]:bg-[var(--brand-primary)] data-[state=active]:text-[var(--brand-on-primary)] text-zinc-400 text-sm"><Shield size={14} className="mr-1" /> Risco</TabsTrigger>
          <TabsTrigger value="tesouraria" className="rounded-full data-[state=active]:bg-[var(--brand-primary)] data-[state=active]:text-[var(--brand-on-primary)] text-zinc-400 text-sm"><Wallet size={14} className="mr-1" /> Tesouraria</TabsTrigger>
          <TabsTrigger value="empresa" className="rounded-full data-[state=active]:bg-[var(--brand-primary)] data-[state=active]:text-[var(--brand-on-primary)] text-zinc-400 text-sm"><Building2 size={14} className="mr-1" /> Empresa</TabsTrigger>
          <TabsTrigger value="branding" className="rounded-full data-[state=active]:bg-[var(--brand-primary)] data-[state=active]:text-[var(--brand-on-primary)] text-zinc-400 text-sm"><Palette size={14} className="mr-1" /> Branding</TabsTrigger>
          <TabsTrigger value="ia" className="rounded-full data-[state=active]:bg-[var(--brand-primary)] data-[state=active]:text-[var(--brand-on-primary)] text-zinc-400 text-sm"><Brain size={14} className="mr-1" /> Regras IA</TabsTrigger>
        </TabsList>

        <TabsContent value="geral" className="mt-6">
          <Card className="bg-zinc-900 border-zinc-800 rounded-3xl">
            <CardContent className="p-6 space-y-6">
              <h3 className="text-lg font-bold text-white">Parametros Gerais</h3>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-6">
                <div>
                  <Label className="text-zinc-300 text-sm">Taxa IVA (%)</Label>
                  <Input data-testid="iva-rate" type="number" value={settings.iva_rate || 23} onChange={e => updateField('iva_rate', parseFloat(e.target.value) || 0)} className="mt-1 bg-zinc-800 border-zinc-700 text-white rounded-xl" />
                </div>
                <div>
                  <Label className="text-zinc-300 text-sm">Margem Minima (%)</Label>
                  <Input data-testid="min-margin" type="number" value={settings.min_margin || 15} onChange={e => updateField('min_margin', parseFloat(e.target.value) || 0)} className="mt-1 bg-zinc-800 border-zinc-700 text-white rounded-xl" />
                  <p className="text-xs text-red-400 mt-1">Alerta abaixo deste valor</p>
                </div>
                <div>
                  <Label className="text-zinc-300 text-sm">Margem Alvo (%)</Label>
                  <Input data-testid="target-margin" type="number" value={settings.target_margin || 30} onChange={e => updateField('target_margin', parseFloat(e.target.value) || 0)} className="mt-1 bg-zinc-800 border-zinc-700 text-white rounded-xl" />
                </div>
              </div>
              <div className="p-4 rounded-xl bg-zinc-800/50 border border-zinc-700">
                <h4 className="text-sm font-semibold text-yellow-400 mb-2">Modos de Proposta</h4>
                <div className="grid grid-cols-3 gap-3 text-sm text-zinc-300">
                  <div className="p-3 rounded-lg bg-zinc-800 border border-zinc-700">
                    <p className="font-bold text-white">Basico</p>
                    <p>Margem reduzida (x0.85)</p>
                    <p>Risco baixo</p>
                  </div>
                  <div className="p-3 rounded-lg bg-zinc-800 border border-yellow-400/30">
                    <p className="font-bold text-yellow-400">Profissional</p>
                    <p>Margem equilibrada (x1.0)</p>
                    <p>Risco medio</p>
                  </div>
                  <div className="p-3 rounded-lg bg-zinc-800 border border-green-400/30">
                    <p className="font-bold text-green-400">Premium</p>
                    <p>Margem alta (x1.20)</p>
                    <p>Risco alto + protecao</p>
                  </div>
                </div>
              </div>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="indiretos" className="mt-6">
          <Card className="bg-zinc-900 border-zinc-800 rounded-3xl">
            <CardContent className="p-6 space-y-4">
              <div className="flex items-center justify-between">
                <h3 className="text-lg font-bold text-white">Custos Indiretos</h3>
                <div className="bg-yellow-400/20 text-yellow-400 rounded-full px-3 py-1 text-sm font-bold">Total: {formatPct(totalIndirect.toFixed(1))}</div>
              </div>
              <p className="text-zinc-400 text-sm">Percentagem aplicada sobre o custo direto (material + mão de obra)</p>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
                {Object.entries(indirects).map(([key, val]) => (
                  <div key={key}>
                    <Label className="text-zinc-400 text-xs capitalize">{key.replace(/_/g, ' ')}</Label>
                    <div className="flex items-center gap-1 mt-1">
                      <Input type="number" step="0.1" value={val} onChange={e => updateIndirect(key, e.target.value)} className="bg-zinc-800 border-zinc-700 text-white rounded-xl text-sm" />
                      <span className="text-zinc-500 text-sm">%</span>
                    </div>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="risco" className="mt-6">
          <Card className="bg-zinc-900 border-zinc-800 rounded-3xl">
            <CardContent className="p-6 space-y-4">
              <h3 className="text-lg font-bold text-white flex items-center gap-2"><AlertTriangle size={18} className="text-yellow-400" /> Niveis de Risco</h3>
              <p className="text-zinc-400 text-sm">Percentagem aplicada sobre (custo direto + indiretos) como provisao para imprevistos</p>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
                {Object.entries(settings.risk_levels || {}).map(([key, val]) => (
                  <div key={key} className="p-4 rounded-xl bg-zinc-800 border border-zinc-700">
                    <Label className="text-zinc-300 text-sm capitalize font-semibold">{key.replace(/_/g, ' ')}</Label>
                    <div className="flex items-center gap-1 mt-2">
                      <Input type="number" step="0.5" value={val} onChange={e => updateRisk(key, e.target.value)} className="bg-zinc-900 border-zinc-700 text-white rounded-xl text-lg font-bold" />
                      <span className="text-zinc-500 text-lg">%</span>
                    </div>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="tesouraria" className="mt-6">
          <Card className="bg-zinc-900 border-zinc-800 rounded-3xl">
            <CardContent className="p-6 space-y-5">
              <div>
                <h3 className="text-lg font-bold text-white flex items-center gap-2"><Wallet size={18} className="text-yellow-400" /> Tesouraria Preditiva</h3>
                <p className="text-zinc-400 text-sm mt-1">Parâmetros dos alertas visuais de fluxo de caixa, desvios e pressão financeira.</p>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
                <div>
                  <Label className="text-zinc-300 text-sm">Limiar de anomalia (%)</Label>
                  <Input
                    data-testid="treasury-anomaly-threshold"
                    type="number"
                    min="1"
                    step="1"
                    value={settings.treasury_settings?.anomaly_threshold_pct ?? 18}
                    onChange={e => updateTreasury('anomaly_threshold_pct', e.target.value)}
                    className="mt-1 bg-zinc-800 border-zinc-700 text-white rounded-xl"
                  />
                  <p className="text-xs text-zinc-500 mt-1">Ex.: com 18%, qualquer débito recorrente acima de 18% da média anterior gera alerta.</p>
                </div>

                <div className="p-4 rounded-2xl border border-zinc-800 bg-zinc-950/60">
                  <p className="text-xs uppercase tracking-wider text-zinc-500">Como afeta o painel</p>
                  <ul className="mt-3 space-y-2 text-sm text-zinc-300">
                    <li>• Sinaliza subidas anormais em débitos recorrentes</li>
                    <li>• Atualiza badges no Dashboard e Financeiro</li>
                    <li>• Mantém o fluxo de caixa focado apenas em saídas previstas</li>
                  </ul>
                </div>
              </div>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="empresa" className="mt-6">
          <Card className="bg-zinc-900 border-zinc-800 rounded-3xl">
            <CardContent className="p-6 space-y-6">
              <div>
                <h3 className="text-lg font-bold text-white">Dados da Empresa</h3>
                <div className="rounded-2xl border border-yellow-400/20 bg-yellow-400/5 px-4 py-3 mt-3" data-testid="tenant-scope-note">
                  <p className="text-xs uppercase tracking-[0.2em] text-yellow-300">Escopo multiempresa</p>
                  <p className="mt-1 text-sm text-zinc-300">Estas definições aplicam-se apenas à empresa actual: <span className="font-semibold text-white">{user?.company_name || 'Empresa actual'}</span>.</p>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                {['name', 'subtitle', 'phone', 'email', 'website', 'address', 'nif'].map(field => (
                  <div key={field}>
                    <Label className="text-zinc-400 text-xs capitalize">{field === 'nif' ? (countryConfig?.tax_identification?.label || 'NIF') : field}</Label>
                    <Input value={settings.company_info?.[field] || ''} onChange={e => updateCompany(field, e.target.value)} className="mt-1 bg-zinc-800 border-zinc-700 text-white rounded-xl" />
                  </div>
                ))}
              </div>

              {/* País de Operação (Country Engine) */}
              <div className="pt-6 border-t border-zinc-800/80 space-y-4">
                <div>
                  <div className="flex items-center gap-2">
                    <h4 className="text-base font-bold text-white flex items-center gap-2">
                      <Globe size={18} className="text-yellow-400" /> País de Operação & Região Fiscal
                    </h4>
                    <span className="text-[10px] uppercase font-bold px-2 py-0.5 rounded-full bg-zinc-800 border border-zinc-700 text-zinc-300">
                      {countryConfig?.name || country}
                    </span>
                  </div>
                  <p className="text-xs text-zinc-400 mt-1 max-w-xl">
                    Adapta automaticamente as regras fiscais (IVA/ISS), moeda ({countryConfig?.currency?.symbol || '€'}), formatos de documento ({countryConfig?.tax_identification?.label || 'NIF'}) e referências a normas técnicas de cada país.
                  </p>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-1">
                  {countriesList.map((c) => {
                    const isSelected = country === c.code;
                    return (
                      <button
                        key={c.code}
                        type="button"
                        onClick={async () => {
                          setSavingCountry(true);
                          try {
                            await changeCountry(c.code);
                            toast.success(`País alterado para ${c.name} com sucesso!`);
                          } catch {
                            toast.error('Erro ao atualizar país de operação');
                          } finally {
                            setSavingCountry(false);
                          }
                        }}
                        disabled={savingCountry}
                        className={`p-4 rounded-2xl border text-left transition-all flex items-center justify-between gap-3 ${
                          isSelected
                            ? 'border-yellow-400 bg-yellow-400/10 text-white shadow-[0_0_15px_rgba(250,204,21,0.12)]'
                            : 'border-zinc-800 bg-zinc-950/60 text-zinc-400 hover:border-zinc-700 hover:bg-zinc-900/60'
                        }`}
                      >
                        <div className="flex items-center gap-3">
                          <span className="text-2xl">{c.flag}</span>
                          <div>
                            <p className="text-sm font-bold text-white">{c.name}</p>
                            <p className="text-xs text-zinc-400">{c.currency} ({c.symbol})</p>
                          </div>
                        </div>
                        <span className={`h-3 w-3 rounded-full ${isSelected ? 'bg-yellow-400 shadow-[0_0_8px_#facc15]' : 'bg-zinc-700'}`} />
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Atividades Profissionais & Presets */}
              <div className="pt-6 border-t border-zinc-800/80 space-y-4">
                <div className="flex items-start justify-between gap-4 flex-wrap">
                  <div>
                    <div className="flex items-center gap-2">
                      <h4 className="text-base font-bold text-white flex items-center gap-2">
                        <Briefcase size={18} className="text-yellow-400" /> Atividades Profissionais (Industry Profile)
                      </h4>
                      <span className="text-[10px] uppercase font-bold px-2 py-0.5 rounded-full bg-yellow-400/10 border border-yellow-400/30 text-yellow-400">
                        {maxActivities >= 99 ? 'Ilimitadas (Complete)' : `Máx. ${maxActivities} (${maxActivities === 1 ? 'Start' : 'Pro'})`}
                      </span>
                    </div>
                    <p className="text-xs text-zinc-400 mt-1 max-w-xl">
                      Selecione as suas áreas de atuação. O plano <strong>Start</strong> inclui 1 setor, o <strong>Pro</strong> até 3 setores e o <strong>Complete</strong> setores ilimitados.
                    </p>
                  </div>
                  <Button
                    data-testid="save-activities-btn"
                    type="button"
                    onClick={handleSaveActivities}
                    disabled={savingActivities}
                    className="bg-yellow-400 text-zinc-950 hover:bg-yellow-500 rounded-full font-semibold"
                  >
                    {savingActivities ? <Loader2 size={16} className="mr-2 animate-spin" /> : <Check size={16} className="mr-2" />}
                    Guardar Atividades
                  </Button>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 pt-2" data-testid="settings-activities-grid">
                  {availableIndustries.map(ind => {
                    const isSelected = selectedActivities.includes(ind.id);
                    return (
                      <button
                        key={ind.id}
                        type="button"
                        data-testid={`settings-activity-${ind.id}`}
                        onClick={() => handleToggleActivity(ind.id)}
                        className={`p-4 rounded-2xl border text-left transition-all flex flex-col justify-between gap-2.5 ${
                          isSelected
                            ? 'border-yellow-400 bg-yellow-400/10 text-white shadow-[0_0_15px_rgba(250,204,21,0.12)]'
                            : 'border-zinc-800 bg-zinc-950/60 text-zinc-400 hover:border-zinc-700 hover:bg-zinc-900/60'
                        }`}
                      >
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-black uppercase tracking-wider text-zinc-300">{ind.name}</span>
                          <span className={`h-2.5 w-2.5 rounded-full ${isSelected ? 'bg-yellow-400 shadow-[0_0_8px_#facc15]' : 'bg-zinc-700'}`} />
                        </div>
                        <p className="text-[11px] text-zinc-400 leading-snug line-clamp-2">{ind.description}</p>
                        <div className="pt-2 border-t border-white/5 flex items-center justify-between text-[10px] text-zinc-500">
                          <span>{isSelected ? '✓ Ativo nesta conta' : 'Clique para ativar'}</span>
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="branding" className="mt-6">
          <Card className="bg-zinc-900 border-zinc-800 rounded-3xl">
            <CardContent className="p-6 space-y-6">
              <div className="flex items-start justify-between gap-4 flex-wrap">
                <div>
                  <h3 className="text-lg font-bold text-white flex items-center gap-2">
                    <Palette size={18} style={{ color: 'var(--brand-primary)' }} /> White Label por empresa
                  </h3>
                  <p className="text-sm text-zinc-400 mt-1 max-w-2xl">
                    Carregue o logótipo desta empresa. O sistema extrai automaticamente as cores principais e aplica-as no login, dashboard, navegação e relatórios PDF.
                  </p>
                </div>
                <Button data-testid="save-branding-settings" onClick={save} disabled={saving} className="rounded-full font-semibold brand-primary-button">
                  {saving ? <Loader2 size={16} className="mr-2 animate-spin" /> : <Save size={16} className="mr-2" />} Guardar branding
                </Button>
              </div>

              <div className="grid gap-6 xl:grid-cols-[1.05fr,0.95fr]">
                <div className="space-y-5">
                  <div className="rounded-[2rem] p-5 brand-soft-panel" data-testid="branding-preview-card">
                    <BrandLogo
                      branding={brandingPreview}
                      size="lg"
                      showText
                      logoTestId="branding-preview-logo"
                      titleTestId="branding-preview-title"
                      subtitleTestId="branding-preview-subtitle"
                      title={brandingPreview?.company_info?.name || user?.company_name || 'Empresa atual'}
                      subtitle={brandingPreview?.company_info?.subtitle || 'Identidade ativa'}
                    />

                    <div className="mt-5 grid grid-cols-2 sm:grid-cols-3 gap-3" data-testid="branding-color-swatches">
                      {[
                        ['Primária', brandingPreview?.branding?.palette?.primary],
                        ['Secundária', brandingPreview?.branding?.palette?.secondary],
                        ['Accent', brandingPreview?.branding?.palette?.accent],
                        ['Superfície', brandingPreview?.branding?.palette?.surface],
                        ['Borda', brandingPreview?.branding?.palette?.border],
                        ['Texto', brandingPreview?.branding?.palette?.text],
                      ].map(([label, color]) => (
                        <div key={label} className="rounded-2xl border border-white/10 bg-zinc-950/45 p-3">
                          <div className="h-8 rounded-xl border border-white/10" style={{ background: color || '#18181b' }} />
                          <p className="mt-2 text-[11px] uppercase tracking-[0.22em] text-zinc-500">{label}</p>
                          <p className="mt-1 text-sm font-semibold text-white">{color || '—'}</p>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="rounded-2xl border border-zinc-800 bg-zinc-950/50 p-4">
                    <p className="text-sm font-semibold text-white">Onde este branding é aplicado</p>
                    <ul className="mt-3 space-y-2 text-sm text-zinc-400">
                      <li>• ecrã de login e onboarding desta empresa</li>
                      <li>• dashboard, sidebar e identidade visual principal</li>
                      <li>• relatórios PDF e documentos emitidos com logo</li>
                    </ul>
                  </div>
                </div>

                <div className="space-y-4">
                  <div className="rounded-2xl border border-zinc-800 bg-zinc-950/55 p-5 space-y-4">
                    <div>
                      <Label htmlFor="branding-logo-input" className="text-zinc-300 text-sm font-medium">Logo da empresa</Label>
                      <p className="mt-1 text-xs text-zinc-500">Recomendado: PNG transparente ou WEBP até 2.5MB.</p>
                    </div>
                    <Input
                      id="branding-logo-input"
                      data-testid="branding-logo-input"
                      type="file"
                      accept="image/png,image/jpeg,image/jpg,image/webp"
                      onChange={handleBrandLogoChange}
                      className="bg-zinc-900 border-zinc-800 text-white rounded-xl brand-field"
                    />
                    <div className="flex flex-wrap gap-3">
                      <Button data-testid="branding-upload-button" type="button" className="rounded-full font-semibold brand-primary-button" onClick={() => document.getElementById('branding-logo-input')?.click()}>
                        <Upload size={16} className="mr-2" /> Escolher logo
                      </Button>
                      <Button data-testid="branding-reset-button" type="button" variant="outline" className="rounded-full brand-outline-button" onClick={handleResetBranding}>
                        <RotateCcw size={16} className="mr-2" /> Repor branding base
                      </Button>
                    </div>
                  </div>

                  <div className="rounded-2xl border border-zinc-800 bg-zinc-950/55 p-5">
                    <p className="text-sm font-semibold text-white">Notas rápidas</p>
                    <ul className="mt-3 space-y-2 text-sm text-zinc-400">
                      <li>• o branding é isolado por tenant / empresa ativa</li>
                      <li>• ao trocar de empresa, o tema muda automaticamente</li>
                      <li>• ao remover o logo, a app volta ao branding base</li>
                    </ul>
                  </div>
                </div>
              </div>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="ia" className="mt-6">
          <CategoryOverridesTab />
        </TabsContent>
      </Tabs>
    </div>
  );
}


const BANK_CAT_LABELS = {
  fixo: 'Custo Fixo', variavel: 'Custo Variável', obra: 'Custo de Obra',
  receita: 'Receita', imposto: 'Imposto', salario: 'Salário',
  financeiro: 'Financeiro', outro: 'Outro',
};
const BANK_CAT_COLORS = {
  fixo: '#3B82F6', variavel: '#F59E0B', obra: '#FACC15',
  receita: '#22C55E', imposto: '#EF4444', salario: '#8B5CF6',
  financeiro: '#64748B', outro: '#71717A',
};

function CategoryOverridesTab() {
  const [overrides, setOverrides] = useState([]);
  const [loading, setLoading] = useState(true);
  const [deleting, setDeleting] = useState(null);

  const fetchOverrides = useCallback(async () => {
    try {
      const { data } = await api.get('/bank-analysis/category-overrides/list');
      setOverrides(data);
    } catch (err) {
      console.debug('[category-overrides/list]', err?.message);
    }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { fetchOverrides(); }, [fetchOverrides]);

  const handleDelete = async (descKey) => {
    setDeleting(descKey);
    try {
      await api.delete(`/bank-analysis/category-overrides/${encodeURIComponent(descKey)}`);
      setOverrides(prev => prev.filter(o => o.desc_key !== descKey));
      toast.success('Regra eliminada');
    } catch { toast.error('Erro ao eliminar'); }
    finally { setDeleting(null); }
  };

  const handleCategoryChange = async (descKey, newCat) => {
    try {
      await api.patch(`/bank-analysis/category-overrides/${encodeURIComponent(descKey)}`, { category: newCat });
      setOverrides(prev => prev.map(o => o.desc_key === descKey ? { ...o, category: newCat } : o));
      toast.success(`Regra atualizada → ${BANK_CAT_LABELS[newCat] || newCat}`);
    } catch { toast.error('Erro ao atualizar'); }
  };

  if (loading) return <div className="flex justify-center py-8"><Loader2 className="w-6 h-6 text-yellow-400 animate-spin" /></div>;

  return (
    <Card className="bg-zinc-900 border-zinc-800 rounded-3xl">
      <CardContent className="p-6 space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h3 className="text-lg font-bold text-white flex items-center gap-2">
              <Brain size={18} className="text-purple-400" /> Regras de Categorização Aprendidas
            </h3>
            <p className="text-zinc-400 text-sm mt-1">
              Quando corrige a categoria de uma transação no extrato bancário, o sistema aprende e aplica automaticamente a mesma categoria a transações futuras com descrições semelhantes.
            </p>
          </div>
          <span className="text-xs text-zinc-500 bg-zinc-800 rounded-full px-3 py-1" data-testid="override-count">
            {overrides.length} {overrides.length === 1 ? 'regra' : 'regras'}
          </span>
        </div>

        {overrides.length === 0 ? (
          <div className="text-center py-8">
            <Brain className="w-10 h-10 text-zinc-700 mx-auto mb-3" />
            <p className="text-zinc-500 text-sm">Nenhuma regra aprendida ainda</p>
            <p className="text-zinc-600 text-xs mt-1">Corrija categorias nas transações do extrato bancário e o sistema vai aprender automaticamente.</p>
          </div>
        ) : (
          <div className="space-y-2" data-testid="overrides-list">
            <div className="grid grid-cols-[1fr_140px_140px_80px] gap-3 px-3 py-2 text-[10px] text-zinc-500 uppercase tracking-wider">
              <span>Padrão de descrição</span>
              <span>Exemplo original</span>
              <span>Categoria atribuída</span>
              <span className="text-right">Ações</span>
            </div>
            {overrides.map(o => {
              const catLabel = BANK_CAT_LABELS[o.category] || o.category;
              const catColor = BANK_CAT_COLORS[o.category] || '#71717A';
              return (
                <div key={o.desc_key} className="grid grid-cols-[1fr_140px_140px_80px] gap-3 items-center px-3 py-3 bg-zinc-800/40 rounded-xl border border-zinc-800 hover:border-zinc-700 transition-colors" data-testid={`override-${o.desc_key}`}>
                  <div className="min-w-0">
                    <p className="text-sm text-white font-mono truncate">{o.desc_key}</p>
                  </div>
                  <div className="min-w-0">
                    <p className="text-xs text-zinc-400 truncate" title={o.original_description}>{o.original_description?.slice(0, 30) || '—'}</p>
                  </div>
                  <div>
                    <select
                      data-testid={`cat-select-${o.desc_key}`}
                      value={o.category}
                      onChange={e => handleCategoryChange(o.desc_key, e.target.value)}
                      className="text-xs font-semibold px-2.5 py-1.5 rounded-full border-0 cursor-pointer appearance-none bg-transparent focus:outline-none focus:ring-1 focus:ring-yellow-400/50"
                      style={{ color: catColor, background: catColor + '20' }}
                    >
                      {Object.entries(BANK_CAT_LABELS).map(([k, l]) => (
                        <option key={k} value={k} style={{ background: '#18181b', color: '#fff' }}>{l}</option>
                      ))}
                    </select>
                  </div>
                  <div className="flex justify-end">
                    <button
                      data-testid={`delete-override-${o.desc_key}`}
                      onClick={() => handleDelete(o.desc_key)}
                      disabled={deleting === o.desc_key}
                      className="text-zinc-500 hover:text-red-400 p-1.5 rounded-lg hover:bg-red-500/10 transition-colors disabled:opacity-50"
                      title="Eliminar regra"
                    >
                      {deleting === o.desc_key ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}

        <div className="mt-4 p-4 rounded-xl bg-purple-500/5 border border-purple-500/20">
          <h4 className="text-xs text-purple-400 font-semibold mb-1">Como funciona?</h4>
          <ul className="text-xs text-zinc-400 space-y-1">
            <li>1. Carregue um extrato bancário na Análise Bancária</li>
            <li>2. Na tab Transações, altere a categoria de qualquer transação</li>
            <li>3. O sistema guarda a regra automaticamente</li>
            <li>4. Em futuros extratos, transações com descrições semelhantes serão categorizadas automaticamente</li>
          </ul>
        </div>
      </CardContent>
    </Card>
  );
}

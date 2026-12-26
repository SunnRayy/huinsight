import React, { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';
import {
  type BriefHistoryItem,
  type BriefResponse,
  type ContextTierConfig,
  type InvestorPhilosophy,
  type LLMSettings,
  type TokenEstimate,
  SettingsAPI,
  generateBrief,
  getBriefById,
  getBriefHistory,
  getContextPreview,
  getLatestBrief,
  getLLMSettings,
  renderAdvisorContext,
} from '../../src/services/api';
import { BriefSection, BRIEF_SECTION_ORDER } from '../../components/ai-advisor/BriefSection';
import { ContextPanel } from '../../components/ai-advisor/ContextPanel';
import { WrittenIn, ContextCurrencyNote } from '../../components/ai-advisor/WrittenIn';
import { servedOf, type Served } from '../../src/services/servedCurrency';
import { LLMDebugLog } from '../../components/ai-advisor/LLMDebugLog';
import { AssetAnalyzer } from '../../components/ai-advisor/AssetAnalyzer';
import { useLlmStatus } from '../../components/ai-advisor/useLlmStatus';
import { AdvisorPageShell, useTabParam } from '../../components/advisor/AdvisorPageShell';
import { BriefStatusLine } from '../../components/advisor/BriefStatusLine';
import { RunRecordStrip, formatRunDuration } from '../../components/advisor/RunRecordStrip';
import { useAdvisorContextConfig } from '../../components/advisor/useAdvisorContextConfig';
import { useLanguage } from '../../src/context/useLanguage';
import { formatDate, formatTime } from '../../src/utils/formatMoney';

// Program RVW / WS-2: the Brief tab of the old tabbed AI Advisor page, moved unchanged,
// with the old Analyze tab as this page's second tab.
const TAB_IDS = ['brief', 'analyze'] as const;

// Round 5 finding #5: the investor philosophy checked against every brief
// used to live only under System -> AI Prompts, several accordions down,
// where a new user would never find it. `isPhilosophyEmpty` decides whether
// the first-run callout below should point people at the Investor Profile editor.
// 2026-10-19 (owner): one home only — Settings → AI Prompts → Investor Profile;
// the duplicate "Your Profile" tab here was removed.
function isPhilosophyEmpty(phil: InvestorPhilosophy | null): boolean {
  if (!phil) return true;
  return (
    !phil.goal?.trim() &&
    !phil.horizon?.trim() &&
    !phil.risk_tolerance?.trim() &&
    !phil.core_weakness?.trim() &&
    !phil.portfolio_structure?.trim()
  );
}

const HISTORY_TIME_OPTS: Intl.DateTimeFormatOptions = { hour: '2-digit', minute: '2-digit' };

// Section order now lives beside the styling it belongs to, keyed by the stable
// ASCII section IDs (Program BIL / WS-5). It used to be a second, independent
// list of the same Chinese literals BriefSection matched on.

export const AdvisorBrief: React.FC = () => {
  const { t } = useTranslation('aiAdvisor');
  const navigate = useNavigate();
  const { lang } = useLanguage();
  const llmOff = useLlmStatus() === false;
  const [activeTab, setActiveTab] = useTabParam(TAB_IDS);
  const [contextConfig, setContextConfig] = useAdvisorContextConfig();
  const [brief, setBrief] = useState<BriefResponse | null>(null);
  const [generating, setGenerating] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<BriefHistoryItem[]>([]);
  const [historyFailed, setHistoryFailed] = useState(false);
  // The latest brief could not be loaded: "no brief yet" would be a false statement.
  const [briefLoadError, setBriefLoadError] = useState<string | null>(null);
  const [showContextPanel, setShowContextPanel] = useState(true);
  const [llmSettings, setLlmSettings] = useState<LLMSettings | null>(null);
  const [loadingInitial, setLoadingInitial] = useState(true);
  const [copied, setCopied] = useState(false);
  const [tokenEstimates, setTokenEstimates] = useState<Record<string, TokenEstimate | number>>({});
  const [contextDraft, setContextDraft] = useState('');
  const [contextServed, setContextServed] = useState<Served | null>(null);
  const [previewConfigKey, setPreviewConfigKey] = useState<string | null>(null);
  const [philosophy, setPhilosophy] = useState<InvestorPhilosophy | null>(null);
  const [philosophyChecked, setPhilosophyChecked] = useState(false);

  const contextConfigKey = JSON.stringify(contextConfig);
  const isPreviewCurrent = Boolean(contextDraft.trim()) && previewConfigKey === contextConfigKey;

  // Fetch token estimates whenever context config changes
  useEffect(() => {
    const enabled = Object.entries(contextConfig.tiers)
      .filter(([, v]) => (v as ContextTierConfig).enabled)
      .map(([k]) => k);
    if (enabled.length === 0) {
      setTokenEstimates({});
      return;
    }
    const params: Record<string, string> = { tiers: enabled.join(',') };
    // Add detail levels and timeframe for each enabled tier
    for (const [tier, cfg] of Object.entries(contextConfig.tiers)) {
      if ((cfg as any).enabled) {
        if ((cfg as any).detail) {
          params[`detail_${tier}`] = (cfg as any).detail;
        }
        if (tier === 'transactions' && (cfg as any).timeframe) {
          params.timeframe = (cfg as any).timeframe;
        }
      }
    }
    getContextPreview(params)
      .then(setTokenEstimates)
      .catch(() => setTokenEstimates({})); // Deliberate (B60): only the size hints go; the options still work.
  }, [contextConfig]);

  const loadHistory = useCallback(async () => {
    try {
      const items = await getBriefHistory(10);
      setHistory(Array.isArray(items) ? items : []);
      setHistoryFailed(false);
    } catch (e) {
      console.error('Failed to load the brief history', e);
      setHistoryFailed(true);
    }
  }, []);

  useEffect(() => {
    const init = async () => {
      try {
        const [latestBrief, settings] = await Promise.allSettled([
          getLatestBrief(),
          getLLMSettings(),
        ]);
        if (latestBrief.status === 'fulfilled' && latestBrief.value) {
          setBrief(latestBrief.value);
        } else if (latestBrief.status === 'rejected') {
          setBriefLoadError(t('page.errors.loadLatestFailed', {
            message: latestBrief.reason instanceof Error ? latestBrief.reason.message : '',
          }));
        }
        // A failed settings call only hides the model-name chip (deliberate, B60).
        if (settings.status === 'fulfilled') {
          setLlmSettings(settings.value);
        }
        await loadHistory();
      } finally {
        setLoadingInitial(false);
      }
    };
    init();
  }, [loadHistory]);

  // Separate, self-contained effect (own try/catch, not folded into the
  // Promise.allSettled above) so the profile-emptiness check never disturbs
  // brief/settings loading if SettingsAPI is unavailable.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const profile = await SettingsAPI.getProfile();
        if (cancelled) return;
        setPhilosophy(profile.philosophy ?? null);
        setPhilosophyChecked(true);
      } catch {
        // Deliberate (B60): not checked = the first-run callout stays hidden.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const showProfileCallout = philosophyChecked && isPhilosophyEmpty(philosophy);

  const handleGenerate = async () => {
    if (!isPreviewCurrent) {
      return;
    }
    setGenerating(true);
    setError(null);
    try {
      const result = await generateBrief(contextConfig, contextDraft);
      setBrief(result);
      await loadHistory();
    } catch (e) {
      setError(e instanceof Error ? e.message : t('page.errors.generationFailed'));
    } finally {
      setGenerating(false);
    }
  };

  const handlePreviewContext = async () => {
    setPreviewLoading(true);
    setError(null);
    try {
      const result = await renderAdvisorContext('brief', contextConfig);
      setContextDraft(result.context_text);
      setContextServed(servedOf(result));
      setPreviewConfigKey(JSON.stringify(contextConfig));
    } catch (e) {
      setError(e instanceof Error ? e.message : t('page.errors.contextPreviewFailed'));
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleLoadFromHistory = async (id: number) => {
    try {
      const result = await getBriefById(id);
      setBrief(result);
    } catch {
      setError(t('page.errors.loadFromHistoryFailed'));
    }
  };

  const handleCopy = async () => {
    if (!brief?.content_markdown) return;
    try {
      await navigator.clipboard.writeText(brief.content_markdown);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setError(t('page.errors.copyFailed'));
    }
  };

  // Ordered sections present in content_json
  const orderedSections = brief
    ? BRIEF_SECTION_ORDER.filter((k) => k in brief.content_json)
    : [];

  const actions = (
    <>
      {llmSettings && (
        <span className="text-xs text-slate-400 px-2 py-1 rounded-md bg-slate-100 dark:bg-slate-800">
          {llmSettings.primary_model}
        </span>
      )}
      {activeTab === 'brief' && (
        <>
          <button
            type="button"
            onClick={handlePreviewContext}
            disabled={previewLoading || generating}
            className="flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 disabled:opacity-50 transition-colors"
          >
            {previewLoading ? (
              <>
                <svg className="animate-spin h-4 w-4" viewBox="0 0 24 24" fill="none">
                  <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                  <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z" />
                </svg>
                {t('page.previewing')}
              </>
            ) : (
              <>
                <span className="material-symbols-outlined !text-[16px]">preview</span>
                {t('page.previewContext')}
              </>
            )}
          </button>
          <button
            type="button"
            onClick={handleGenerate}
            disabled={generating || !isPreviewCurrent || llmOff}
            title={llmOff ? t('llmKey.disabledTooltip') : undefined}
            className="flex items-center gap-2 px-4 py-2 bg-primary text-white rounded-lg text-sm font-medium hover:bg-primary/90 disabled:opacity-50 transition-colors"
          >
            {generating ? (
              <>
                <svg className="animate-spin h-4 w-4" viewBox="0 0 24 24" fill="none">
                  <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                  <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z" />
                </svg>
                {t('page.generating')}
              </>
            ) : (
              <>
                <span className="material-symbols-outlined !text-[16px]">auto_awesome</span>
                {t('page.generateBrief')}
              </>
            )}
          </button>
        </>
      )}
    </>
  );

  const notices = showProfileCallout && (
    <div className="mb-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 rounded-xl border border-primary/30 bg-primary/5 dark:bg-primary/10 px-4 py-3">
      <div className="flex items-start gap-2 text-sm text-slate-700 dark:text-slate-200">
        <span className="material-symbols-outlined !text-[18px] text-primary mt-0.5">person</span>
        <span>{t('profileCallout.message')}</span>
      </div>
      <button
        type="button"
        onClick={() => navigate('/ai-prompts')}
        className="flex-shrink-0 rounded-lg bg-primary px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-primary/90 transition-colors self-start sm:self-auto"
      >
        {t('profileCallout.cta')}
      </button>
    </div>
  );

  return (
    <AdvisorPageShell
      title={t('sectionPages.brief.title')}
      subtitle={t('sectionPages.brief.subtitle')}
      actions={actions}
      notices={notices}
      tabs={[
        { id: 'brief', label: t('page.tabs.brief') },
        { id: 'analyze', label: t('page.tabs.analyze') },
      ]}
      activeTab={activeTab}
      onTabChange={setActiveTab}
    >
      {activeTab === 'analyze' ? (
        <AssetAnalyzer />
      ) : (
        <>
        {/* WS-7: what is waiting on the owner (verdicts, loss reviews, alerts) */}
        <BriefStatusLine />
        {/* Brief tab — two-panel layout */}
        <div className="flex gap-5 items-start">
          {/* Left panel — context config */}
          {showContextPanel && (
            <div className="w-72 flex-shrink-0">
              <div className="rounded-xl border border-slate-200 dark:border-border-dark bg-white dark:bg-card-dark p-4 sticky top-6">
                <div className="flex items-center justify-between mb-3">
                  <h2 className="text-sm font-semibold text-slate-800 dark:text-slate-100">{t('page.contextSettings')}</h2>
                  <button
                    type="button"
                    onClick={() => setShowContextPanel(false)}
                    className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-300 transition-colors"
                  >
                    <span className="material-symbols-outlined !text-[18px]">close</span>
                  </button>
                </div>
                <ContextPanel config={contextConfig} onChange={setContextConfig} tokenEstimates={tokenEstimates} />

                {/* History */}
                {historyFailed && (
                  <p role="alert" data-testid="brief-history-error" className="mt-5 text-xs text-red-600 dark:text-red-400">
                    {t('page.errors.loadHistoryFailed')}
                  </p>
                )}
                {history.length > 0 && (
                  <div className="mt-5 pt-4 border-t border-slate-100 dark:border-slate-700">
                    <p className="text-xs text-slate-500 mb-2">{t('page.briefHistory')}</p>
                    <div className="space-y-1">
                      {history.map((item) => (
                        <button
                          key={item.id}
                          type="button"
                          onClick={() => handleLoadFromHistory(item.id)}
                          className="w-full text-left px-2 py-1.5 rounded-md hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors"
                        >
                          <p className="text-xs text-slate-700 dark:text-slate-300 truncate">
                            {item.title ?? formatDate(item.created_at, lang)}
                          </p>
                          <p className="text-[10px] text-slate-400">
                            {formatTime(item.created_at, lang, HISTORY_TIME_OPTS)}
                            {item.model_used ? ` · ${item.model_used}` : ''}
                            {formatRunDuration(item.duration_ms) ? ` · ${formatRunDuration(item.duration_ms)}` : ''}
                            {item.fallback_used === true ? ` · ${t('runRecord.fallbackShort')}` : ''}
                          </p>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Right panel — brief output */}
          <div className="flex-1 min-w-0">
            {!showContextPanel && (
              <button
                type="button"
                onClick={() => setShowContextPanel(true)}
                className="mb-4 flex items-center gap-1.5 text-xs text-slate-500 hover:text-slate-700 dark:hover:text-slate-300 transition-colors"
              >
                <span className="material-symbols-outlined !text-[14px]">settings</span>
                {t('page.showSettings')}
              </button>
            )}

            {error && (
              <div className="mb-4 flex items-center gap-2 p-3 rounded-lg bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-sm text-red-600 dark:text-red-400">
                <span className="material-symbols-outlined !text-[16px]">error</span>
                {error}
              </div>
            )}

            {loadingInitial ? (
              <div className="text-center py-20 text-slate-400 text-sm">{t('page.loading')}</div>
            ) : (
              <>
                <div className="mb-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                  <div className="flex items-start justify-between gap-3 mb-3">
                    <div>
                      <h2 className="text-sm font-semibold text-slate-800">{t('page.reviewedContext')}</h2>
                      <p className="text-xs text-slate-500 mt-1">
                        {t('page.reviewedContextHint')}
                      </p>
                    </div>
                    <span className={`rounded-full px-2.5 py-1 text-[11px] font-medium ${
                      isPreviewCurrent ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700'
                    }`}>
                      {isPreviewCurrent ? t('page.previewReady') : t('page.previewRequired')}
                    </span>
                  </div>
                  <textarea
                    value={contextDraft}
                    onChange={(e) => setContextDraft(e.target.value)}
                    placeholder={t('page.previewPlaceholder')}
                    rows={12}
                    className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-3 text-sm text-slate-800 placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-primary/50 font-mono"
                  />
                  {contextDraft.trim() && <ContextCurrencyNote served={contextServed} />}
                  {!isPreviewCurrent && contextDraft.trim() && (
                    <p className="mt-2 text-xs text-amber-600">
                      {t('page.previewStale')}
                    </p>
                  )}
                </div>

                {!brief && briefLoadError ? (
                  <p role="alert" data-testid="brief-load-error" className="py-20 text-center text-sm text-red-600 dark:text-red-400">{briefLoadError}</p>
                ) : !brief ? (
                  <div className="flex flex-col items-center justify-center py-20 text-center">
                    <span className="material-symbols-outlined !text-[48px] text-slate-300 dark:text-slate-600 mb-4">
                      smart_toy
                    </span>
                    <h2 className="text-lg font-semibold text-slate-700 dark:text-slate-300 mb-2">{t('page.noBriefYet')}</h2>
                    <p className="text-sm text-slate-400 mb-2">{t('page.noBriefYetHint')}</p>
                  </div>
                ) : (
                  <>
                {/* Brief header row */}
                <div className="flex items-center justify-between mb-4">
                  <div>
                    <div className="flex items-center gap-2">
                      <h2 className="text-sm font-semibold text-slate-800 dark:text-slate-100">
                        {t('page.investmentBrief')}
                      </h2>
                      {brief.model_used === 'demo-sample' && (
                        <span className="inline-flex items-center rounded-full bg-amber-100 dark:bg-amber-900/30 px-2 py-0.5 text-[10px] font-semibold text-amber-700 dark:text-amber-300">
                          {t('demoSample.badge')}
                        </span>
                      )}
                    </div>
                    {brief.model_used === 'demo-sample' && (
                      <p className="text-xs text-slate-400 mt-0.5">{t('demoSample.briefExplanation')}</p>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={handleCopy}
                    className="flex items-center gap-1.5 text-xs text-slate-500 hover:text-slate-700 dark:hover:text-slate-300 transition-colors px-2.5 py-1 rounded-md border border-slate-200 dark:border-border-dark"
                  >
                    <span className="material-symbols-outlined !text-[14px]">
                      {copied ? 'check' : 'content_copy'}
                    </span>
                    {copied ? t('page.copied') : t('page.copyMarkdown')}
                  </button>
                </div>

                <RunRecordStrip runMeta={brief.run_meta} modelUsed={brief.model_used} />

                {/* Sections */}
                {orderedSections.length > 0 ? (
                  orderedSections.map((key) => (
                    // Keyed Fragment: this project has no @types/react, so tsc rejects `key`
                    // on a function component's own props.
                    <React.Fragment key={key}>
                      <BriefSection
                        title={key}
                        content={brief.content_json[key] as unknown as Record<string, unknown>}
                      />
                    </React.Fragment>
                  ))
                ) : (
                  /* Fallback: render all keys */
                  Object.entries(brief.content_json).map(([key, content]) => (
                    <React.Fragment key={key}>
                      <BriefSection title={key} content={content as unknown as Record<string, unknown>} />
                    </React.Fragment>
                  ))
                )}

                {/* Footer */}
                <div className="text-xs text-slate-400 mt-3">
                  {t('page.footer', {
                    model: brief.model_used,
                    tokens: brief.usage?.total_tokens?.toLocaleString(),
                  })}{' '}
                  {new Date(brief.created_at).toLocaleString()}{' '}
                  <WrittenIn row={brief} />
                </div>

                <LLMDebugLog
                  promptText={brief.prompt_text}
                  rawResponse={brief.raw_response_text}
                  modelUsed={brief.model_used}
                  tokenCount={brief.usage?.total_tokens}
                />
                  </>
                )}
              </>
            )}
          </div>
        </div>
        </>
      )}
    </AdvisorPageShell>
  );
};

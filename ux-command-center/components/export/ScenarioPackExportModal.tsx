/** Phase 3A Scenario Pack Export 2.0 Modal (docs/api-specs/mcp-and-scenario-packs.md Section D). */
import React, { useEffect, useId, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import * as apiBarrel from '../../src/services/api';
import {
  ExportAPI as marketExportAPI,
  type ExportAiContextOptions,
  type ExportLanguage,
  type ScenarioCandidateAsset,
  type ScenarioPackDescriptor,
  type ScenarioPackId,
} from '../../src/services/api/market';
import { useCurrency } from '../../src/context/useCurrency';
import { useLanguage, type Lang } from '../../src/context/useLanguage';
import { localizedClassName } from '../../src/utils/localizedClassName';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { ActionBtn, FieldLabel, FormSelect, ModalShell, Notice, Pill } from '../operations';

export interface ScenarioPackExportModalProps {
  open: boolean;
  onClose: () => void;
  defaultPack?: ScenarioPackId;
  defaultAssetId?: string;
}

const STATIC_PACKS: ScenarioPackDescriptor[] = [
  { id: 'monthly_check', requires_asset_id: false, default_filename_prefix: 'Huinsight_Monthly_Check_Pack', section_keys: [] },
  { id: 'quarterly_north_star', requires_asset_id: false, default_filename_prefix: 'Huinsight_Quarterly_North_Star_Pack', section_keys: [] },
  { id: 'single_asset_decision', requires_asset_id: true, default_filename_prefix: 'Huinsight_Single_Asset', section_keys: [] },
  { id: 'risk_verification', requires_asset_id: false, default_filename_prefix: 'Huinsight_Risk_Verification_Pack', section_keys: [] },
  { id: 'full', requires_asset_id: false, default_filename_prefix: 'Personal_Investment_Analysis_Context', section_keys: [] },
];

const TOP_BAR_STYLE: React.CSSProperties = {
  display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between',
  gap: 12, padding: '10px 12px', borderRadius: 8,
  border: '1px solid var(--color-border-soft)', background: 'var(--color-bg)', marginBottom: 14,
};

const PACK_GRID_STYLE: React.CSSProperties = {
  display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 10,
};

const ASSET_BOX_STYLE: React.CSSProperties = {
  marginTop: 12, padding: 12, borderRadius: 8,
  border: '1px solid var(--color-border)', background: 'var(--color-bg)',
};

function packCardStyle(selected: boolean): React.CSSProperties {
  return {
    display: 'flex', alignItems: 'flex-start', gap: 10, width: '100%', padding: 12, borderRadius: 8,
    border: selected ? '1.5px solid var(--color-primary)' : '1px solid var(--color-border)',
    background: selected ? 'var(--fill-primary-soft)' : 'var(--color-bg)',
    color: 'var(--color-fg-1)', cursor: 'pointer', textAlign: 'left',
    transition: 'border-color 120ms ease, background 120ms ease',
  };
}

function radioDotStyle(selected: boolean): React.CSSProperties {
  return {
    width: 14, height: 14, borderRadius: '50%', marginTop: 2, flexShrink: 0,
    border: selected ? '4px solid var(--color-primary)' : '1.5px solid var(--color-fg-4)',
    background: 'var(--color-card)', boxSizing: 'border-box',
  };
}

function resolveExportApi(): Partial<typeof marketExportAPI> {
  const fromBarrel = (apiBarrel as { ExportAPI?: Partial<typeof marketExportAPI> }).ExportAPI;
  return fromBarrel ?? marketExportAPI;
}

function formatCandidateOptionLabel(asset: ScenarioCandidateAsset, lang: Lang, t: TFunction<'reports'>): string {
  const title = asset.display_name && asset.display_name !== asset.asset_id
    ? `${asset.asset_id} — ${asset.display_name}`
    : asset.asset_id;
  const tags: string[] = [];
  const cls = localizedClassName(asset.asset_class, asset.asset_class_cn, lang);
  if (cls) tags.push(cls);
  tags.push(asset.is_held ? t('scenarioPackExport.assetBadgeHeld') : t('scenarioPackExport.assetBadgeWatched'));
  if (asset.has_thesis) tags.push(t('scenarioPackExport.assetBadgeThesis'));
  if (asset.has_anchor) tags.push(t('scenarioPackExport.assetBadgeAnchor'));
  return t('scenarioPackExport.assetOptionFormat', { asset: title, meta: tags.join(' · ') });
}

export const ScenarioPackExportModal: React.FC<ScenarioPackExportModalProps> = ({
  open,
  onClose,
  defaultPack = 'monthly_check',
  defaultAssetId = '',
}) => {
  const { t } = useTranslation('reports');
  const { lang } = useLanguage();
  const { currency } = useCurrency();

  const langSelectId = useId();
  const assetSelectId = useId();
  const wasOpenRef = useRef(false);
  const reqIdRef = useRef(0);

  const [packs, setPacks] = useState<ScenarioPackDescriptor[]>(STATIC_PACKS);
  const [candidateAssets, setCandidateAssets] = useState<ScenarioCandidateAsset[]>([]);
  const [catalogLoading, setCatalogLoading] = useState(false);
  const [selectedPack, setSelectedPack] = useState<ScenarioPackId>(defaultPack);
  const [selectedAssetId, setSelectedAssetId] = useState<string>(defaultAssetId);
  const [outputLang, setOutputLang] = useState<ExportLanguage>(lang);
  const [busyAction, setBusyAction] = useState<'copy' | 'download' | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) {
      wasOpenRef.current = false;
      return;
    }
    if (!wasOpenRef.current) {
      wasOpenRef.current = true;
      setSelectedPack(defaultPack);
      setSelectedAssetId(defaultAssetId);
      setOutputLang(lang);
      setCopied(false);
      setError(null);
    }
  }, [open, defaultPack, defaultAssetId, lang]);

  // Strictly lazy: ExportAPI is NEVER accessed until open === true.
  useEffect(() => {
    if (!open) return;
    let active = true;
    const reqId = ++reqIdRef.current;
    const exportApi = resolveExportApi();
    const loader = exportApi.listScenarioPacks ?? exportApi.getScenarioPacks;
    if (typeof loader !== 'function') {
      setPacks(STATIC_PACKS);
      return;
    }
    setCatalogLoading(true);
    void loader
      .call(exportApi)
      .then((res) => {
        if (!active || reqId !== reqIdRef.current) return;
        setPacks(Array.isArray(res?.packs) && res.packs.length > 0 ? res.packs : STATIC_PACKS);
        setCandidateAssets(Array.isArray(res?.candidate_assets) ? res.candidate_assets : []);
      })
      .catch((err: unknown) => {
        if (!active || reqId !== reqIdRef.current) return;
        setPacks(STATIC_PACKS);
        setCandidateAssets([]);
        setError(err instanceof Error ? err.message : t('market.scenarioPacksLoad', { ns: 'errors' }));
      })
      .finally(() => {
        if (active && reqId === reqIdRef.current) setCatalogLoading(false);
      });
    return () => { active = false; };
  }, [open, t]);

  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 2500);
    return () => window.clearTimeout(timer);
  }, [copied]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const selectedDescriptor = packs.find((p) => p.id === selectedPack);
  const requiresAsset = selectedDescriptor
    ? selectedDescriptor.requires_asset_id
    : selectedPack === 'single_asset_decision';
  const trimmedAssetId = selectedAssetId.trim();
  const needsAssetSelection = requiresAsset && trimmedAssetId === '';
  const actionsDisabled = busyAction !== null || needsAssetSelection;

  const buildRequestOptions = (): ExportAiContextOptions => ({
    pack: selectedPack,
    assetId: requiresAsset ? trimmedAssetId : undefined,
    language: outputLang,
  });

  const handleCopy = async () => {
    if (actionsDisabled) return;
    setBusyAction('copy');
    setError(null);
    setCopied(false);
    try {
      const exportApi = resolveExportApi();
      const opts = buildRequestOptions();
      let markdown: string;
      if (typeof exportApi.fetchScenarioPack === 'function') {
        markdown = (await exportApi.fetchScenarioPack(opts)).markdown;
      } else if (typeof exportApi.fetchAiContextMarkdown === 'function') {
        markdown = await exportApi.fetchAiContextMarkdown(opts);
      } else {
        throw new Error(t('market.exportAiContext', { ns: 'errors' }));
      }
      if (!navigator?.clipboard?.writeText) {
        throw new Error(t('market.copyClipboardFailed', { ns: 'errors' }));
      }
      try {
        await navigator.clipboard.writeText(markdown);
      } catch {
        throw new Error(t('market.copyClipboardFailed', { ns: 'errors' }));
      }
      setCopied(true);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : t('market.exportAiContext', { ns: 'errors' }));
    } finally {
      setBusyAction(null);
    }
  };

  const handleDownload = async () => {
    if (actionsDisabled) return;
    setBusyAction('download');
    setError(null);
    try {
      const exportApi = resolveExportApi();
      const downloader = exportApi.downloadScenarioPack ?? exportApi.downloadAiContext;
      if (typeof downloader !== 'function') {
        throw new Error(t('market.exportAiContext', { ns: 'errors' }));
      }
      await downloader.call(exportApi, buildRequestOptions());
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : t('market.exportAiContext', { ns: 'errors' }));
    } finally {
      setBusyAction(null);
    }
  };

  const scenarioPacks = packs.filter((p) => p.id !== 'full');
  const fullPack = packs.find((p) => p.id === 'full') ?? STATIC_PACKS[4];
  const languageOptions = [
    { value: 'en', label: t('settings.english', { ns: 'common' }) },
    { value: 'zh-CN', label: t('settings.chinese', { ns: 'common' }) },
  ];
  const assetOptions = [
    { value: '', label: t('scenarioPackExport.selectAssetPlaceholder') },
    ...candidateAssets.map((a) => ({ value: a.asset_id, label: formatCandidateOptionLabel(a, lang, t) })),
  ];

  return (
    <ModalShell
      title={t('scenarioPackExport.modalTitle')}
      subtitle={t('scenarioPackExport.modalSubtitle')}
      width={640}
      onClose={onClose}
      closeLabel={t('scenarioPackExport.close')}
      footer={(
        <>
          <ActionBtn variant="secondary" onClick={onClose}>{t('scenarioPackExport.close')}</ActionBtn>
          <ActionBtn
            icon={copied ? 'check' : 'content_copy'}
            variant="secondary"
            disabled={actionsDisabled}
            onClick={() => void handleCopy()}
          >
            {busyAction === 'copy'
              ? t('scenarioPackExport.copying')
              : copied ? t('scenarioPackExport.copied') : t('scenarioPackExport.copyMarkdown')}
          </ActionBtn>
          <ActionBtn
            icon="download"
            variant="primary"
            disabled={actionsDisabled}
            onClick={() => void handleDownload()}
          >
            {busyAction === 'download' ? t('scenarioPackExport.downloading') : t('scenarioPackExport.downloadMd')}
          </ActionBtn>
        </>
      )}
    >
      <div data-testid="scenario-pack-export-modal">
        <div style={TOP_BAR_STYLE}>
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8, fontSize: 12, color: 'var(--color-fg-2)' }}>
            <span style={{ fontWeight: 600 }}>{t('scenarioPackExport.currencyLabel')}</span>
            <Pill tone="primary">{currency}</Pill>
            <span style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>{t('scenarioPackExport.currencyFollowsTopBar')}</span>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 180 }}>
            <label htmlFor={langSelectId} style={{ fontSize: 11, fontWeight: 600, color: 'var(--color-fg-3)', whiteSpace: 'nowrap' }}>
              {t('scenarioPackExport.languageLabel')}
            </label>
            <div style={{ flex: 1, minWidth: 110 }}>
              <FormSelect
                id={langSelectId}
                value={outputLang}
                onChange={(val) => { setOutputLang(val as ExportLanguage); setCopied(false); }}
                options={languageOptions}
              />
            </div>
          </div>
        </div>

        <ActionErrorBanner message={error} onDismiss={() => setError(null)} testId="scenario-pack-export-error" />

        <FieldLabel>{t('scenarioPackExport.choosePackLabel')}</FieldLabel>
        <div role="radiogroup" aria-label={t('scenarioPackExport.choosePackLabel')}>
          <div style={PACK_GRID_STYLE}>
            {scenarioPacks.map((pack) => {
              const isSelected = selectedPack === pack.id;
              return (
                <button
                  key={pack.id}
                  type="button"
                  role="radio"
                  aria-checked={isSelected}
                  data-testid={`scenario-pack-card-${pack.id}`}
                  onClick={() => { setSelectedPack(pack.id); setCopied(false); setError(null); }}
                  style={packCardStyle(isSelected)}
                >
                  <span aria-hidden="true" style={radioDotStyle(isSelected)} />
                  <span style={{ display: 'block', minWidth: 0 }}>
                    <span style={{ display: 'block', fontSize: 12, fontWeight: 700, color: 'var(--color-fg-1)' }}>
                      {t(`scenarioPackExport.packs.${pack.id}.title`)}
                    </span>
                    <span style={{ display: 'block', fontSize: 11, lineHeight: 1.45, color: 'var(--color-fg-3)', marginTop: 4 }}>
                      {t(`scenarioPackExport.packs.${pack.id}.description`)}
                    </span>
                  </span>
                </button>
              );
            })}
          </div>

          {requiresAsset && (
            <div data-testid="scenario-pack-asset-picker" style={ASSET_BOX_STYLE}>
              <FieldLabel htmlFor={assetSelectId}>{t('scenarioPackExport.targetAssetLabel')}</FieldLabel>
              {catalogLoading ? (
                <div data-testid="scenario-pack-catalog-loading" style={{ fontSize: 12, color: 'var(--color-fg-3)' }}>
                  {t('scenarioPackExport.loadingCatalog')}
                </div>
              ) : candidateAssets.length === 0 ? (
                <Notice tone="warning">{t('scenarioPackExport.noCandidateAssets')}</Notice>
              ) : (
                <>
                  <FormSelect
                    id={assetSelectId}
                    value={selectedAssetId}
                    onChange={(val) => { setSelectedAssetId(val); setCopied(false); setError(null); }}
                    options={assetOptions}
                  />
                  {needsAssetSelection && (
                    <div data-testid="scenario-pack-select-asset-hint" style={{ marginTop: 6, fontSize: 11, color: 'var(--color-fg-3)' }}>
                      {t('scenarioPackExport.selectAssetHint')}
                    </div>
                  )}
                </>
              )}
            </div>
          )}

          <div style={{ marginTop: 10 }}>
            <button
              type="button"
              role="radio"
              aria-checked={selectedPack === fullPack.id}
              data-testid="scenario-pack-card-full"
              onClick={() => { setSelectedPack(fullPack.id); setCopied(false); setError(null); }}
              style={packCardStyle(selectedPack === fullPack.id)}
            >
              <span aria-hidden="true" style={radioDotStyle(selectedPack === fullPack.id)} />
              <span style={{ display: 'block', minWidth: 0 }}>
                <span style={{ display: 'block', fontSize: 12, fontWeight: 700, color: 'var(--color-fg-1)' }}>
                  {t('scenarioPackExport.packs.full.title')}
                </span>
                <span style={{ display: 'block', fontSize: 11, lineHeight: 1.45, color: 'var(--color-fg-3)', marginTop: 3 }}>
                  {t('scenarioPackExport.packs.full.description')}
                </span>
              </span>
            </button>
          </div>
        </div>

        {copied && (
          <div data-testid="scenario-pack-copied-notice" style={{ marginTop: 12 }}>
            <Notice tone="success">{t('scenarioPackExport.copiedNotice')}</Notice>
          </div>
        )}
      </div>
    </ModalShell>
  );
};

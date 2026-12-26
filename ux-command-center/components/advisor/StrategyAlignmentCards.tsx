import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ActionBtn, Card, CardHeader, Notice, OpsSelect, OpsTable, Pill } from '../operations';
import type { ColDef } from '../operations';
import { getStrategyAlignment } from '../../src/services/api';
import type {
  AllocationClass,
  AllocationClassStatus,
  AllocationVsProfile,
  MemoShare,
  StrategyAlignmentResponse,
  StrategySection,
  TradingFrequency,
} from '../../src/services/api/advisor';
import { useLanguage } from '../../src/context/useLanguage';
import { formatPercent } from '../../src/utils/formatMoney';
import { localizedClassName } from '../../src/utils/localizedClassName';
import { linkStyle } from './DecisionsLogTable';

// Program RVW WS-6b: the Alignment tab of the Strategy page — "am I following the plan?".
// Exactly three cards: allocation against the active risk profile (the Allocation Report's
// numbers), the share of decisions made under a memo, and trading frequency on decisions.
// Contract: docs/api-specs/advisor-strategy.md. Each card has its own loading / error / empty
// state; a section that failed on the server shows its error without blanking the others.

export const PERIOD_OPTIONS = [30, 90, 365] as const;
const DEFAULT_DAYS = 90;

const statValue: React.CSSProperties = {
  fontFamily: 'var(--font-mono)', fontWeight: 700, fontSize: 18, color: 'var(--color-fg-1)',
};
const muted: React.CSSProperties = { fontSize: 11, color: 'var(--color-fg-4)' };
const body: React.CSSProperties = { display: 'flex', flexDirection: 'column', gap: 12, padding: '14px 20px 16px' };

const STATUS_TONE: Record<AllocationClassStatus, 'success' | 'warning' | 'neutral'> = {
  within_range: 'success',
  over: 'warning',
  under: 'warning',
  no_target: 'neutral',
};

type CardState = { kind: 'loading' } | { kind: 'error'; detail: string } | { kind: 'ok' };

function CardShell({
  testId, icon, title, sub, right, state, onRetry, children,
}: {
  testId: string;
  icon: string;
  title: string;
  sub?: React.ReactNode;
  right?: React.ReactNode;
  state: CardState;
  onRetry: () => void;
  children: () => React.ReactNode;
}) {
  const { t } = useTranslation('aiAdvisor');
  return (
    <div data-testid={testId}>
      <Card padding={0}>
        <CardHeader icon={icon} title={title} sub={sub} right={right} />
        {state.kind === 'loading' ? (
          <div role="status" style={{ padding: '18px 20px', fontSize: 12, color: 'var(--color-fg-3)' }}>
            {t('strategyPage.loading')}
          </div>
        ) : state.kind === 'error' ? (
          <div style={{ padding: 16 }}>
            <Notice
              tone="danger"
              detail={state.detail}
              action={<ActionBtn icon="refresh" onClick={onRetry}>{t('strategyPage.retry')}</ActionBtn>}
            >
              {t('strategyPage.errorTitle')}
            </Notice>
          </div>
        ) : (
          children()
        )}
      </Card>
    </div>
  );
}

// ── 1. Allocation vs risk profile ─────────────────────────────────────────

function AllocationBody({ data }: { data: AllocationVsProfile }) {
  const { t } = useTranslation('aiAdvisor');
  const { lang } = useLanguage();
  const className = (name: string, cn: string | null) => localizedClassName(name, cn, lang);

  if (data.risk_profile == null) {
    return (
      <div style={body}>
        <div style={muted}>{t('strategyPage.allocation.noProfile')}</div>
        <Link to="/risk-profiles" style={{ ...linkStyle, fontSize: 12 }}>{t('strategyPage.allocation.setProfile')}</Link>
      </div>
    );
  }
  if (data.classes.length === 0) {
    return <div style={{ ...body, ...muted }}>{t('strategyPage.allocation.noClasses')}</div>;
  }

  const pct = (v: number | null) => formatPercent(v, { signed: false, digits: 1 });
  const cols: ColDef<AllocationClass>[] = [
    { label: t('strategyPage.allocation.col.class'), render: (c) => className(c.class_name, c.class_name_cn) },
    { label: t('strategyPage.allocation.col.actual'), align: 'right', mono: true, render: (c) => pct(c.actual_pct) },
    { label: t('strategyPage.allocation.col.target'), align: 'right', mono: true, render: (c) => pct(c.target_pct) },
    {
      label: t('strategyPage.allocation.col.drift'), align: 'right', mono: true,
      render: (c) => formatPercent(c.drift_pct, { signed: true, digits: 1 }),
    },
    {
      label: t('strategyPage.allocation.col.status'),
      render: (c) => (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
            <Pill tone={c.by_design_exemption ? 'primary' : (STATUS_TONE[c.status] ?? 'neutral')}>
              {t(`strategyPage.allocation.status.${c.status}`)}
            </Pill>
            {c.by_design_exemption && (
              <span data-testid={`by-design-pill-${c.class_name}`}>
                <Pill tone="primary">{t('alignment.byDesign.badge')}</Pill>
              </span>
            )}
          </div>
          {c.by_design_exemption && (
            <div style={{ fontSize: 11, color: 'var(--color-fg-3)', lineHeight: 1.4 }}>
              <span>{c.by_design_exemption.reason_note}</span>
              {' · '}
              <Link
                to="/advisor/strategy?tab=watch-desk&section=exemptions"
                style={{ ...linkStyle, fontSize: 11 }}
              >
                {t('alignment.byDesign.manage')}
              </Link>
            </div>
          )}
        </div>
      ),
    },
  ];
  const tolerance = data.classes[0]?.tolerance_pct;

  return (
    <div style={body}>
      <div style={{ overflowX: 'auto', border: '1px solid var(--color-border-soft)', borderRadius: 8 }}>
        <OpsTable<AllocationClass> cols={cols} rows={data.classes} rowKey={(c) => c.class_name} density="compact" />
      </div>
      <div style={{ fontSize: 12, color: 'var(--color-fg-2)' }} data-testid="allocation-largest">
        {data.largest_drift == null
          ? t('strategyPage.allocation.noTargets')
          : t('strategyPage.allocation.largest', {
              className: className(data.largest_drift.class_name, data.largest_drift.class_name_cn),
              drift: formatPercent(data.largest_drift.drift_pct, { signed: true, digits: 1 }),
            })}
        {data.drifting_count != null && (
          <>
            {' · '}
            {t('strategyPage.allocation.drifting', {
              count: data.drifting_count,
              total: data.classes.filter((c) => c.drift_pct != null).length,
              tolerance,
            })}
            {data.exempted_drifting_count != null && data.exempted_drifting_count > 0 && (
              <>
                {' · '}
                {t('alignment.byDesign.exemptedCount', { count: data.exempted_drifting_count })}
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
}

// ── 2. Trades made under a memo ───────────────────────────────────────────

function MemoShareBody({ data }: { data: MemoShare }) {
  const { t } = useTranslation('aiAdvisor');
  return (
    <div style={body}>
      <div data-testid="memo-share-value">
        <div style={statValue}>{formatPercent(data.pct, { signed: false, digits: 1 })}</div>
        <div style={{ fontSize: 12, color: 'var(--color-fg-2)' }}>
          {data.decisions === 0
            ? t('strategyPage.memoShare.none')
            : t('strategyPage.memoShare.share', { linked: data.memo_linked, total: data.decisions })}
        </div>
      </div>
      <div style={muted}>{t('strategyPage.memoShare.definition')}</div>
      <Link to="/advisor/decisions" style={{ ...linkStyle, fontSize: 12 }}>{t('strategyPage.memoShare.openLog')}</Link>
    </div>
  );
}

// ── 3. Trading frequency ──────────────────────────────────────────────────

function FrequencyBody({ data }: { data: TradingFrequency }) {
  const { t } = useTranslation('aiAdvisor');
  return (
    <div style={body}>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '12px 32px' }}>
        {data.windows.map((w) => (
          <div key={w.days} data-testid={`frequency-${w.days}`}>
            <div className="uis-eyebrow" style={{ fontSize: 10 }}>{t('strategyPage.frequency.window', { days: w.days })}</div>
            <div style={statValue}>{w.decisions}</div>
            {w.limit != null && w.status != null && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 2 }}>
                <Pill tone={w.status === 'within' ? 'success' : 'warning'}>
                  {t(`strategyPage.frequency.status.${w.status}`)}
                </Pill>
                <span style={muted}>{t('strategyPage.frequency.limit', { limit: w.limit })}</span>
              </div>
            )}
          </div>
        ))}
      </div>
      <div style={muted}>{t('strategyPage.frequency.definition')}</div>
    </div>
  );
}

// ── The tab ───────────────────────────────────────────────────────────────

export function StrategyAlignmentCards() {
  const { t } = useTranslation('aiAdvisor');
  const { lang } = useLanguage();
  const [days, setDays] = useState<number>(DEFAULT_DAYS);
  const [data, setData] = useState<StrategyAlignmentResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const latest = useRef(0);

  const load = useCallback(async (period: number) => {
    const request = ++latest.current;
    setLoading(true);
    setError(null);
    try {
      const result = await getStrategyAlignment(period);
      if (request === latest.current) setData(result);
    } catch (e) {
      if (request === latest.current) {
        setData(null);
        setError(e instanceof Error ? e.message : String(e));
      }
    } finally {
      if (request === latest.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    load(days);
  }, [days, load]);

  const retry = () => load(days);

  // A period change only reloads the memo card; the other two do not depend on it and keep
  // showing what they have.
  const stateOf = (section: StrategySection): CardState => {
    if (loading && (data == null || section === 'memo_share')) return { kind: 'loading' };
    if (error) return { kind: 'error', detail: error };
    if (data == null) return { kind: 'loading' };
    if (data.errors?.[section] || data[section] == null) {
      return { kind: 'error', detail: t('strategyPage.sectionFailed', { error: data.errors?.[section] ?? '—' }) };
    }
    return { kind: 'ok' };
  };

  const profile = data?.allocation?.risk_profile;
  const profileName = profile ? (lang === 'en' && profile.name_en ? profile.name_en : profile.name) : null;
  const frequency = data?.trading_frequency;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <CardShell
        testId="alignment-allocation"
        icon="donut_large"
        title={t('strategyPage.allocation.title')}
        sub={
          profileName
            ? t('strategyPage.allocation.against', { name: profileName })
              + (profile?.is_default ? ` ${t('strategyPage.allocation.defaultProfile')}` : '')
            : undefined
        }
        right={
          <Link to={data?.allocation?.report_path ?? '/compass'} style={{ ...linkStyle, fontSize: 12 }}>
            {t('strategyPage.allocation.openReport')}
          </Link>
        }
        state={stateOf('allocation')}
        onRetry={retry}
      >
        {() => <AllocationBody data={data!.allocation!} />}
      </CardShell>

      <CardShell
        testId="alignment-memo-share"
        icon="link"
        title={t('strategyPage.memoShare.title')}
        sub={data?.memo_share ? `${data.memo_share.from} – ${data.memo_share.to}` : undefined}
        right={
          <OpsSelect
            label={t('strategyPage.memoShare.period')}
            value={String(days)}
            onChange={(v) => setDays(Number(v))}
            options={PERIOD_OPTIONS.map((d) => ({ value: String(d), label: t('strategyPage.memoShare.periodOption', { days: d }) }))}
          />
        }
        state={stateOf('memo_share')}
        onRetry={retry}
      >
        {() => <MemoShareBody data={data!.memo_share!} />}
      </CardShell>

      <CardShell
        testId="alignment-frequency"
        icon="speed"
        title={t('strategyPage.frequency.title')}
        sub={
          frequency
            ? frequency.max_decisions_per_30_days == null
              ? t('strategyPage.frequency.noThreshold')
              : t('strategyPage.frequency.threshold', { max: frequency.max_decisions_per_30_days })
            : undefined
        }
        state={stateOf('trading_frequency')}
        onRetry={retry}
      >
        {() => <FrequencyBody data={data!.trading_frequency!} />}
      </CardShell>
    </div>
  );
}

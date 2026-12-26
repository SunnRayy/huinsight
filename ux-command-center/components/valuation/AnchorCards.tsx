/** Valuation anchors: how far a security is from the owner's own lines (valuation-d1-engine.md B19–B25). */
import React from 'react';
import { useTranslation } from 'react-i18next';
import { useLanguage } from '../../src/context/useLanguage';
import { formatPercent } from '../../src/utils/format';
import { useNativeMoney } from '../../src/utils/useMoney';
import { ActionBtn, Card, Notice, Pill } from '../operations';
import { AttemptNote, METRIC_NAME, Missing, captionStyle, dayText, num2, useReason } from './d1Parts';
import type { AnchorDistance, AnchorStatus, ValuationAnchor } from './d1Types';
import { SectionCard } from './valuationShared';

interface Props {
  /** null: they could not be loaded, which is not the same as none. */
  anchors: ValuationAnchor[] | null;
  error: string | null;
  disabled: boolean;
  onOpen: (anchor: ValuationAnchor | null) => void;
  onRetry: () => void;
}

const STATUS_TONE: Record<AnchorStatus, 'success' | 'neutral' | 'warning' | 'danger'> = {
  below_recovery: 'success', neutral: 'neutral', near_invalidation: 'warning', invalidated: 'danger',
};
const mono: React.CSSProperties = { fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--color-fg-1)' };

export function AnchorCards({ anchors, error, disabled, onOpen, onRetry }: Props) {
  const { t } = useTranslation('valuation');
  return (
    <div data-testid="valuation-anchors-card">
      <SectionCard
        title={t('d1.anchors.title')}
        count={anchors ? anchors.length : undefined}
        hint={t('sections.anchorsHint')}
        action={anchors && (
          <ActionBtn icon="add" disabled={disabled} onClick={() => onOpen(null)}>
            {t('d1.anchors.add')}
          </ActionBtn>
        )}
      >
        <div className="p-5" style={{ display: 'grid', gap: 12 }}>
          {error && (
            <Notice tone="danger" action={<ActionBtn disabled={disabled} onClick={onRetry}>{t('d1.retry')}</ActionBtn>}>
              {error}
            </Notice>
          )}
          {anchors?.length === 0 && <div style={captionStyle}>{t('d1.anchors.empty')}</div>}
          {anchors && anchors.length > 0 && (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(min(380px, 100%), 1fr))', gap: 12 }}>
              {anchors.map((anchor) => (
                <React.Fragment key={`${anchor.ticker}/${anchor.metric}`}>
                  <AnchorCard anchor={anchor} disabled={disabled} onEdit={() => onOpen(anchor)} />
                </React.Fragment>
              ))}
            </div>
          )}
        </div>
      </SectionCard>
    </div>
  );
}

function AnchorCard({ anchor, disabled, onEdit }: { anchor: ValuationAnchor; disabled: boolean; onEdit: () => void }) {
  const { t } = useTranslation('valuation');
  const { lang } = useLanguage();
  const reason = useReason();
  const native = useNativeMoney();
  const { denominator, price_currency: currency } = anchor;
  // An amount without its currency is not shown: the first refresh brings the currency.
  const money = (value: number | null | undefined) => (currency ? native(value, currency, { decimals: 2 }) : '—');
  const line = (threshold: number | null, distance: AnchorDistance | null) => (threshold === null
    ? <Missing why={t('d1.reason.thresholds_not_set')} />
    : `${num2(threshold, lang)} · ${formatPercent(distance?.distance_pct, { digits: 2 })} · ${money(distance?.target_price)}`);

  const book = [
    denominator && t(denominator.source === 'manual' ? 'd1.anchors.sourceManual' : 'd1.anchors.sourceAuto', { date: dayText(denominator.as_of, lang) }),
    denominator && denominator.sec_check !== 'not_applicable' && t(`d1.anchors.sec.${denominator.sec_check}`),
    denominator?.is_stale && t(denominator.as_of ? 'd1.anchors.reportOld' : 'd1.anchors.reportUnknown'),
  ].filter(Boolean).join(' · ');
  const priceNote = anchor.price_is_stale
    ? t('d1.anchors.priceOld', { date: dayText(anchor.price_date, lang) })
    : anchor.price_date && t('d1.hsi.asOf', { date: dayText(anchor.price_date, lang) });

  return (
    <Card padding={16} style={{ boxShadow: 'none' }}>
      <div data-testid={`d1-anchor-${anchor.ticker}`} style={{ display: 'grid', gap: 10, alignContent: 'start' }}>
        <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
          <span style={{ fontSize: 13, fontWeight: 700, color: 'var(--color-fg-1)' }}>{`${anchor.ticker} · ${METRIC_NAME[anchor.metric]}`}</span>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
            {anchor.status_reason && <span style={captionStyle}>{reason(anchor.status_reason)}</span>}
            {anchor.status ? <Pill tone={STATUS_TONE[anchor.status]}>{t(`d1.anchors.status.${anchor.status}`)}</Pill>
              : <Pill>{t('d1.anchors.status.unknown')}</Pill>}
          </span>
        </div>
        <div style={{ ...mono, fontSize: 20, fontWeight: 700 }}>{num2(anchor.current_value, lang)}</div>
        <dl style={{ margin: 0, display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '6px 16px', alignItems: 'baseline' }}>
          <Field label={t('d1.anchors.price')} note={priceNote}>{money(anchor.price)}</Field>
          <Field label={t('d1.anchors.bvps')} note={book}>{money(denominator?.value)}</Field>
          <Field label={t('d1.anchors.invalidation')}>{line(anchor.invalidation_threshold, anchor.invalidation)}</Field>
          <Field label={t('d1.anchors.recovery')}>{line(anchor.recovery_threshold, anchor.recovery)}</Field>
          <Field label={t('d1.anchors.median')}>{num2(anchor.historical_median, lang)}</Field>
        </dl>
        {!currency && <div style={captionStyle}>{t('d1.anchors.currencyUnknown')}</div>}
        {anchor.notes && <div style={{ ...captionStyle, whiteSpace: 'pre-wrap' }}>{anchor.notes}</div>}
        <AttemptNote attempt={anchor.last_attempt} />
        <div><ActionBtn icon="edit" disabled={disabled} onClick={onEdit}>{t('d1.anchors.edit')}</ActionBtn></div>
      </div>
    </Card>
  );
}

function Field({ label, note, children }: { label: string; note?: React.ReactNode; children: React.ReactNode }) {
  return (
    <>
      <dt style={captionStyle}>{label}</dt>
      <dd style={{ ...mono, margin: 0 }}>
        {children}
        {note && <span style={{ ...captionStyle, marginLeft: 8, fontFamily: 'var(--font-sans)' }}>{note}</span>}
      </dd>
    </>
  );
}

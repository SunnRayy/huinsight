import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ActionBtn, ChipBtn, ModalShell, OpsTable, Pill } from '../operations';
import type { ColDef } from '../operations';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { aiAdvisorVerify } from '../../src/services/api';
import type { MatchCandidate, MatchTradeResponse } from '../../src/services/api';
import { EMPTY_VALUE } from '../../src/utils/formatMoney';
import { useNativeMoney } from '../../src/utils/useMoney';

const WINDOW_OPTIONS = [30, 60, 90] as const;

export interface MatchTradeTarget {
  id: number;
  asset_id: string;
  asset_name: string | null;
  log_date: string;
  action: string;
  amount: number | null;
  currency: string | null;
  updated_at?: string;
}

interface MatchTransactionModalProps {
  trade: MatchTradeTarget;
  onClose: () => void;
  onMatched: (result: MatchTradeResponse) => void;
  onJudgeWithoutMatch?: () => void;
  onStale?: () => void;
}

export const MatchTransactionModal: React.FC<MatchTransactionModalProps> = ({
  trade,
  onClose,
  onMatched,
  onJudgeWithoutMatch,
  onStale,
}) => {
  const { t } = useTranslation('aiAdvisor');
  const native = useNativeMoney();
  const [windowDays, setWindowDays] = useState<number>(30);
  const [candidates, setCandidates] = useState<MatchCandidate[]>([]);
  const [loading, setLoading] = useState(true);
  const [submittingId, setSubmittingId] = useState<number | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestSeq = useRef(0);

  const loadCandidates = useCallback(async (days: number) => {
    const seq = ++requestSeq.current;
    setLoading(true);
    setLoadFailed(false);
    setError(null);
    try {
      const res = await aiAdvisorVerify.getMatchCandidates(trade.id, days);
      if (seq !== requestSeq.current) return;
      setCandidates(res.candidates);
    } catch (err) {
      if (seq !== requestSeq.current) return;
      setCandidates([]);
      setLoadFailed(true);
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      if (seq === requestSeq.current) setLoading(false);
    }
  }, [trade.id]);

  useEffect(() => {
    loadCandidates(windowDays);
  }, [loadCandidates, windowDays]);

  const handleLink = async (candidate: MatchCandidate) => {
    setSubmittingId(candidate.id);
    setError(null);
    try {
      const res = await aiAdvisorVerify.matchTrade(trade.id, candidate.id, trade.updated_at);
      onMatched(res);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (msg.startsWith('stale_updated_at')) {
        setError(t('matchModal.staleError'));
        onStale?.();
      } else {
        setError(msg);
      }
    } finally {
      setSubmittingId(null);
    }
  };

  const formatDayDiff = (diff: number): string => {
    if (diff === 0) return t('matchModal.dayDiffZero');
    if (diff > 0) return t('matchModal.dayDiffPlus', { days: diff });
    return t('matchModal.dayDiffMinus', { days: diff });
  };

  const cols: ColDef<MatchCandidate>[] = [
    {
      label: t('matchModal.col.date'),
      mono: true,
      nowrap: true,
      render: (c) => (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          <span>{c.transaction_date}</span>
          <span style={{ fontSize: 10, color: 'var(--color-fg-4)' }}>{formatDayDiff(c.day_diff)}</span>
        </div>
      ),
    },
    {
      label: t('matchModal.col.type'),
      nowrap: true,
      render: (c) => (
        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
          <span style={{ fontWeight: 600 }}>{c.transaction_type}</span>
          {c.direction_matches && <Pill tone="success">{t('matchModal.sameDirection')}</Pill>}
        </div>
      ),
    },
    {
      label: t('matchModal.col.qtyPrice'),
      align: 'right',
      mono: true,
      nowrap: true,
      render: (c) => {
        const qty = c.quantity != null ? c.quantity.toLocaleString() : EMPTY_VALUE;
        const px = c.price_unit != null ? c.price_unit.toLocaleString() : EMPTY_VALUE;
        return `${qty} / ${px}`;
      },
    },
    {
      label: t('matchModal.col.amount'),
      align: 'right',
      mono: true,
      nowrap: true,
      render: (c) => {
        const amt =
          c.amount_gross != null
            ? Math.abs(c.amount_gross)
            : c.amount_net != null
            ? Math.abs(c.amount_net)
            : null;
        return native(amt, c.currency);
      },
    },
    {
      label: t('matchModal.col.source'),
      render: (c) => (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          <span>{c.source_system || EMPTY_VALUE}</span>
          {c.account && <span style={{ fontSize: 10, color: 'var(--color-fg-4)' }}>{c.account}</span>}
        </div>
      ),
    },
    {
      label: t('matchModal.col.action'),
      align: 'right',
      nowrap: true,
      render: (c) => {
        const linkedElsewhere = c.already_linked_trade_id != null && c.already_linked_trade_id !== trade.id;
        const canTakeover = linkedElsewhere && Boolean(c.can_takeover_linked_trade);
        const blockedByLink = linkedElsewhere && !canTakeover;
        return (
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            {canTakeover && (
              <Pill tone="neutral">
                {t('matchModal.importedPlaceholder', { id: c.already_linked_trade_id })}
              </Pill>
            )}
            {blockedByLink && (
              <Pill tone="warning">
                {t('matchModal.alreadyLinked', { id: c.already_linked_trade_id })}
              </Pill>
            )}
            <ActionBtn
              variant={!blockedByLink ? 'primary' : 'secondary'}
              disabled={blockedByLink || submittingId !== null}
              onClick={() => handleLink(c)}
            >
              {submittingId === c.id
                ? t('matchModal.linking')
                : canTakeover
                ? t('matchModal.takeoverLink')
                : t('matchModal.link')}
            </ActionBtn>
          </div>
        );
      },
    },
  ];

  const subtitle = t('matchModal.subtitle', {
    asset: trade.asset_name || trade.asset_id,
    action: trade.action,
    date: trade.log_date.slice(0, 10),
  });

  return (
    <ModalShell
      title={t('matchModal.title')}
      subtitle={subtitle}
      width={760}
      onClose={onClose}
      closeLabel={t('matchModal.close')}
      footer={
        <>
          {onJudgeWithoutMatch && (
            <ActionBtn onClick={onJudgeWithoutMatch}>
              {t('matchModal.judgeWithoutMatch')}
            </ActionBtn>
          )}
          <ActionBtn onClick={onClose}>{t('matchModal.close')}</ActionBtn>
        </>
      }
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
          <span style={{ fontSize: 12, color: 'var(--color-fg-3)' }}>{t('matchModal.windowLabel')}</span>
          <div style={{ display: 'inline-flex', gap: 6 }}>
            {WINDOW_OPTIONS.map((days) => (
              <ChipBtn
                key={days}
                primary={windowDays === days}
                onClick={() => setWindowDays(days)}
              >
                {t('matchModal.windowOption', { days })}
              </ChipBtn>
            ))}
          </div>
        </div>

        <ActionErrorBanner message={error} onDismiss={() => setError(null)} testId="match-modal-error" />

        {loading ? (
          <div role="status" style={{ padding: '24px 0', textAlign: 'center', fontSize: 12, color: 'var(--color-fg-3)' }}>
            {t('matchModal.loading')}
          </div>
        ) : loadFailed && candidates.length === 0 ? (
          <div
            data-testid="match-candidates-error"
            style={{
              padding: '20px 16px',
              textAlign: 'center',
              borderRadius: 8,
              border: '1px dashed var(--color-border)',
              color: 'var(--color-fg-3)',
              fontSize: 12,
            }}
          >
            <div style={{ marginBottom: 10 }}>{t('matchModal.loadErrorHint')}</div>
            <ActionBtn icon="refresh" onClick={() => loadCandidates(windowDays)}>
              {t('matchModal.retry')}
            </ActionBtn>
          </div>
        ) : candidates.length === 0 ? (
          <div
            data-testid="match-candidates-empty"
            style={{
              padding: '24px 16px',
              textAlign: 'center',
              borderRadius: 8,
              border: '1px dashed var(--color-border)',
              color: 'var(--color-fg-3)',
              fontSize: 12,
            }}
          >
            <div style={{ fontWeight: 700, color: 'var(--color-fg-1)', marginBottom: 6 }}>
              {t('matchModal.emptyTitle')}
            </div>
            <p style={{ margin: '0 auto 12px', maxWidth: 480 }}>{t('matchModal.emptyBody')}</p>
            {onJudgeWithoutMatch && (
              <ActionBtn variant="primary" onClick={onJudgeWithoutMatch}>
                {t('matchModal.judgeWithoutMatch')}
              </ActionBtn>
            )}
          </div>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <OpsTable<MatchCandidate>
              cols={cols}
              rows={candidates}
              rowKey={(c) => c.id}
              density="dense"
            />
          </div>
        )}
      </div>
    </ModalShell>
  );
};

/** Summary banners for ManualFlowsTab: V86 bridge, P&L strip, pending flows, impact preview, and anomalies. */
import React from 'react';
import { Trans, useTranslation } from 'react-i18next';
import type { Money } from '../../src/utils/useMoney';
import { useNativeMoney } from '../../src/utils/useMoney';
import { Notice } from '../operations';
import type { BeforeAfterImpact, ManualFlowsAsset } from './lightLedgerTypes';

interface Props {
  assetData: ManualFlowsAsset;
  money: Money;
  impact: BeforeAfterImpact | null;
}

export const ManualFlowsSummary: React.FC<Props> = ({ assetData, money, impact }) => {
  const { t } = useTranslation('operations');
  const native = useNativeMoney();

  const renderImpactAmount = (val: number | null) => {
    if (!impact || val == null) return money.node(null, impact?.reason);
    if (impact.currency === money.currency) return money.node(val, impact.reason, { decimals: 2 });
    return <span className="money-value">{native(val, impact.currency, { decimals: 2 })}</span>;
  };

  return (
    <>
      {assetData.opening?.source === 'logged_cost' && (
        <div data-testid="manual-flows-v86-bridge">
          <Notice tone="info">
            <div style={{ fontWeight: 700, marginBottom: 2 }}>{t('lightLedger.manualFlows.bridgeTitle')}</div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center' }}>
              <span>
                <Trans
                  t={t}
                  i18nKey="lightLedger.manualFlows.bridgeBody"
                  values={{
                    date: assetData.opening.date,
                    amount: native(assetData.opening.amount, assetData.opening.currency, { decimals: 2 }),
                  }}
                  components={{ money: <span className="money-value" style={{ fontFamily: 'var(--font-mono)', fontWeight: 700 }} /> }}
                />
              </span>
              {assetData.opening.realized_carried != null && assetData.opening.realized_carried !== 0 && (
                <span>
                  <Trans
                    t={t}
                    i18nKey="lightLedger.manualFlows.bridgeRealized"
                    values={{
                      amount: native(assetData.opening.realized_carried, assetData.opening.realized_carried_currency, { decimals: 2, signed: true }),
                    }}
                    components={{ money: <span className="money-value" style={{ fontFamily: 'var(--font-mono)', fontWeight: 700 }} /> }}
                  />
                </span>
              )}
            </div>
          </Notice>
        </div>
      )}

      <div style={{
        display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 8,
        padding: 10, borderRadius: 8, background: 'var(--color-bg)', border: '1px solid var(--color-border-soft)',
      }}>
        {[
          { label: t('lightLedger.manualFlows.pnlMarketValue'), val: assetData.pnl.market_value, signed: false },
          { label: t('lightLedger.manualFlows.pnlNetIn'), val: assetData.pnl.net_in, signed: false },
          { label: t('lightLedger.manualFlows.pnlCostBasis'), val: assetData.pnl.cost_basis, signed: false },
          { label: t('lightLedger.manualFlows.pnlLifetime'), val: assetData.pnl.lifetime_return, signed: true },
        ].map((k) => (
          <div key={k.label}>
            <div style={{ fontSize: 10, color: 'var(--color-fg-4)', textTransform: 'uppercase' }}>{k.label}</div>
            <div style={{ fontSize: 13, fontWeight: 700, fontFamily: 'var(--font-mono)', marginTop: 2 }}>
              {money.node(k.val, assetData.pnl.reason, { decimals: 2, signed: k.signed })}
            </div>
          </div>
        ))}
      </div>

      {assetData.pending_flows.pending_flow_count > 0 && (
        <div data-testid="manual-flows-pending-notice">
          <Notice tone="warning">
            <div>
              {t('lightLedger.manualFlows.pendingNotice', {
                count: assetData.pending_flows.pending_flow_count,
                date: assetData.latest_balance_date ?? '—',
              })}
            </div>
            <div style={{ display: 'flex', gap: 12, marginTop: 4, fontFamily: 'var(--font-mono)', fontSize: 11 }}>
              <span>
                <Trans
                  t={t}
                  i18nKey="lightLedger.manualFlows.pendingIn"
                  values={{ amount: money.str(assetData.pending_flows.pending_inflow, { decimals: 2 }) }}
                  components={{ money: <span className="money-value" style={{ fontWeight: 700 }} /> }}
                />
              </span>
              <span>
                <Trans
                  t={t}
                  i18nKey="lightLedger.manualFlows.pendingOut"
                  values={{ amount: money.str(assetData.pending_flows.pending_outflow, { decimals: 2 }) }}
                  components={{ money: <span className="money-value" style={{ fontWeight: 700 }} /> }}
                />
              </span>
            </div>
          </Notice>
        </div>
      )}

      {impact && (
        <div data-testid="manual-flows-impact-banner">
          <Notice tone="info">
            <div style={{ fontWeight: 700 }}>{t('lightLedger.manualFlows.impactTitle', { month: impact.opening_month })}</div>
            <div style={{ fontSize: 11, marginTop: 2, display: 'flex', flexWrap: 'wrap', gap: 10 }}>
              <span>{t('lightLedger.manualFlows.impactPreserved', { count: impact.historical_tags_preserved })}</span>
              {impact.replaced_months.length > 0 && (
                <span>{t('lightLedger.manualFlows.impactReplaced', { months: impact.replaced_months.join(', ') })}</span>
              )}
              <span style={{ fontFamily: 'var(--font-mono)' }}>
                {renderImpactAmount(impact.prior_contribution_total)}
                {' → '}
                {renderImpactAmount(impact.projected_contribution_total)}
              </span>
            </div>
          </Notice>
        </div>
      )}

      {assetData.anomalies.length > 0 && (
        <div data-testid="manual-flows-anomalies">
          <Notice tone="warning">
            <div style={{ fontWeight: 700, marginBottom: 4 }}>{t('lightLedger.manualFlows.anomaliesTitle')}</div>
            <ul style={{ margin: 0, paddingLeft: 16, display: 'flex', flexDirection: 'column', gap: 3 }}>
              {assetData.anomalies.map((a) => (
                <li key={`${a.month}-${a.kind}`} style={{ fontSize: 11 }}>
                  <Trans
                    t={t}
                    i18nKey={a.kind === 'likely_unlogged_in' ? 'lightLedger.manualFlows.anomalyIn' : 'lightLedger.manualFlows.anomalyOut'}
                    values={{
                      month: a.month,
                      amount: money.str(a.unexplained_amount, { decimals: 2, signed: true }),
                      pct: a.share_of_opening_balance_pct,
                    }}
                    components={{ money: <span className="money-value" style={{ fontFamily: 'var(--font-mono)', fontWeight: 700 }} /> }}
                  />
                </li>
              ))}
            </ul>
          </Notice>
        </div>
      )}
    </>
  );
};

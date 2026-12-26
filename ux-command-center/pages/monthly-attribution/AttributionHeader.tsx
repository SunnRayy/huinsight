import React from 'react';
import { useTranslation, Trans } from 'react-i18next';
import { ActionBtn, Card } from '../../components/operations';
import { MIN_MONTH } from './attributionFormat';
import type { MonthlyAttributionState } from './useMonthlyAttribution';

/** Title, From/To month range, and Recompute. */
export const AttributionHeader: React.FC<{ state: MonthlyAttributionState }> = ({ state }) => {
    const { t } = useTranslation('reports');
    const {
        monthFrom, monthTo, fromValid, rangeValid, toMinAttr, handleMonthFromChange, handleMonthToChange, handleClearRange,
        recomputing, recomputeError, handleRecompute,
    } = state;

    return (
        <Card style={{ padding: 0, overflow: 'hidden' }}>
            <div style={{ padding: '10px 20px', borderBottom: '1px solid var(--color-border-soft)' }}>
                <span className="uis-eyebrow" style={{ fontSize: 10 }}>{t('monthlyAttribution.breadcrumb')}</span>
            </div>
            <div style={{
                display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between',
                gap: 16, padding: '18px 20px', flexWrap: 'wrap',
            }}>
                <div>
                    <h1 style={{ margin: 0, fontSize: 20, fontWeight: 700, color: 'var(--color-fg-1)' }}>
                        {t('monthlyAttribution.title')}
                    </h1>
                    <p style={{ margin: '4px 0 0', fontSize: 12, color: 'var(--color-fg-3)' }}>
                        <Trans
                            t={t}
                            i18nKey="monthlyAttribution.priceOrFlows"
                            components={{ strong1: <strong />, strong2: <strong /> }}
                        />
                    </p>
                </div>
                <div style={{ display: 'flex', alignItems: 'flex-end', gap: 10, flexWrap: 'wrap' }}>
                    <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--color-fg-3)' }}>
                        {t('monthlyAttribution.from')}
                        <input
                            type="month"
                            value={monthFrom}
                            onChange={(e) => handleMonthFromChange(e.target.value)}
                            min={MIN_MONTH}
                            style={{
                                padding: '6px 10px', fontSize: 12,
                                background: 'var(--color-card)',
                                border: `1px solid ${fromValid ? 'var(--color-border)' : 'var(--color-danger)'}`,
                                borderRadius: 8, color: 'var(--color-fg-1)', fontFamily: 'var(--font-mono)',
                            }}
                        />
                    </label>
                    <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--color-fg-3)' }}>
                        {t('monthlyAttribution.to')} <span style={{ color: 'var(--color-fg-4)', fontSize: 10 }}>{t('monthlyAttribution.optional')}</span>
                        <input
                            type="month"
                            value={monthTo}
                            onChange={(e) => handleMonthToChange(e.target.value)}
                            min={toMinAttr}
                            style={{
                                padding: '6px 10px', fontSize: 12,
                                background: 'var(--color-card)',
                                border: `1px solid ${rangeValid ? 'var(--color-border)' : 'var(--color-danger)'}`,
                                borderRadius: 8, color: 'var(--color-fg-1)', fontFamily: 'var(--font-mono)',
                            }}
                        />
                        {monthTo && (
                            <button
                                onClick={handleClearRange}
                                title={t('monthlyAttribution.clearRange')}
                                style={{
                                    border: 'none', background: 'transparent', cursor: 'pointer',
                                    color: 'var(--color-fg-4)', fontSize: 14, lineHeight: 1, padding: 2,
                                }}
                            >
                                ×
                            </button>
                        )}
                    </label>
                    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 4 }}>
                        <ActionBtn
                            icon="refresh"
                            variant="secondary"
                            onClick={handleRecompute}
                            disabled={recomputing}
                        >
                            {recomputing ? t('monthlyAttribution.recomputing') : t('monthlyAttribution.recompute')}
                        </ActionBtn>
                        {recomputeError && (
                            <span style={{ fontSize: 11, color: 'var(--color-danger)' }}>{recomputeError}</span>
                        )}
                    </div>
                </div>
            </div>
            {!rangeValid && (
                <div style={{
                    padding: '8px 20px', fontSize: 11, color: 'var(--color-danger)',
                    borderTop: '1px solid var(--color-border-soft)',
                }}>
                    {t('monthlyAttribution.rangeInvalid', { minMonth: MIN_MONTH })}
                </div>
            )}
        </Card>
    );
};

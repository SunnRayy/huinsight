import React from 'react';
import { Trans, useTranslation } from 'react-i18next';
import type { DecisionAlert } from '../src/services/api';
import { useLanguage } from '../src/context/useLanguage';
import { localizedClassName } from '../src/utils/localizedClassName';

/**
 * Drift-alert text for the Dashboard's Action Center (Round 7 #1; the Decision
 * Hub that also rendered it was retired in Program RVW WS-8): the localized title/message, and the yardstick line that
 * says which targets the alert measured against — "vs risk profile: Balanced
 * (default) — change".
 *
 * The backend's `title` / `message` are English. For drift alerts the
 * structured `data` (see src/services/alert_generator.py) carries everything
 * needed to render them in either language; any other alert, or a payload
 * without that data, falls back to the backend strings unchanged.
 *
 * "(default)" comes from `yardstick.is_default`, a stored flag
 * (risk_profiles.activated_by_user_at), never from the profile's name. The
 * profile name itself is user data and renders verbatim.
 */

interface Yardstick {
    kind: 'strategic' | 'risk_profile';
    profile_id?: number | null;
    profile_name?: string | null;
    is_default?: boolean | null;
}

interface DriftData {
    asset_class?: string;
    asset_class_cn?: string | null;
    drift_pct?: number;
    actual_pct?: number;
    target_pct?: number;
    yardstick?: Yardstick | null;
}

const RISK_PROFILES_PATH = '/risk-profiles';

function driftData(alert: DecisionAlert): DriftData | null {
    if (alert.category !== 'drift' || !alert.data) return null;
    return alert.data as DriftData;
}

interface DataAlertPayload {
    kind?: 'month_end_overdue' | 'sources_stale';
    month?: string;
    done?: number;
    total?: number;
    count?: number;
    reader_labels?: string[];
    readers?: string[];
}

interface WatcherAlertPayload {
    kind?:
        | 'obligation_overdue'
        | 'obligation_due_soon'
        | 'thesis_review_due'
        | 'exemption_expired'
        | 'unruled_high'
        | 'recheck';
    count?: number;
    titles?: string[];
    assets?: string[];
    classes?: string[];
}

export function useAlertText(alert: DecisionAlert): { title: string; message: string } {
    const { t } = useTranslation('common');
    const { lang } = useLanguage();
    if (alert.category === 'data' && alert.data) {
        const da = alert.data as DataAlertPayload;
        if (da.kind === 'month_end_overdue' && da.month) {
            return {
                title: t('dataAlert.monthEndOverdueTitle', { month: da.month }),
                message: t('dataAlert.monthEndOverdueMessage', {
                    month: da.month,
                    done: da.done ?? 0,
                    total: da.total ?? 0,
                }),
            };
        }
        if (da.kind === 'sources_stale' && typeof da.count === 'number') {
            const labels = (da.reader_labels && da.reader_labels.length > 0 ? da.reader_labels : da.readers) ?? [];
            return {
                title: t('dataAlert.sourcesStaleTitle', { count: da.count }),
                message: labels.length > 0
                    ? t('dataAlert.sourcesStaleMessage', { sources: labels.join(', ') })
                    : alert.message,
            };
        }
        return { title: alert.title, message: alert.message };
    }
    if (
        (alert.category === 'obligation' ||
            alert.category === 'thesis_review' ||
            alert.category === 'exemption' ||
            alert.category === 'valuation_review') &&
        alert.data
    ) {
        const wa = alert.data as WatcherAlertPayload;
        if (wa.kind && typeof wa.count === 'number') {
            if (wa.kind === 'obligation_overdue') {
                return {
                    title: t('watcherAlert.obligationOverdueTitle', { count: wa.count }),
                    message: wa.titles?.length
                        ? t('watcherAlert.listMessage', { items: wa.titles.join(', ') })
                        : t('watcherAlert.obligationOverdueMessage', { count: wa.count }),
                };
            }
            if (wa.kind === 'obligation_due_soon') {
                return {
                    title: t('watcherAlert.obligationDueSoonTitle', { count: wa.count }),
                    message: wa.titles?.length
                        ? t('watcherAlert.listMessage', { items: wa.titles.join(', ') })
                        : t('watcherAlert.obligationDueSoonMessage', { count: wa.count }),
                };
            }
            if (wa.kind === 'thesis_review_due') {
                return {
                    title: t('watcherAlert.thesisReviewDueTitle', { count: wa.count }),
                    message: wa.assets?.length
                        ? t('watcherAlert.listMessage', { items: wa.assets.join(', ') })
                        : t('watcherAlert.thesisReviewDueMessage', { count: wa.count }),
                };
            }
            if (wa.kind === 'exemption_expired') {
                return {
                    title: t('watcherAlert.exemptionExpiredTitle', { count: wa.count }),
                    message: wa.classes?.length
                        ? t('watcherAlert.listMessage', { items: wa.classes.join(', ') })
                        : t('watcherAlert.exemptionExpiredMessage', { count: wa.count }),
                };
            }
            if (wa.kind === 'unruled_high') {
                return {
                    title: t('watcherAlert.valuationUnruledTitle', { count: wa.count }),
                    message: t('watcherAlert.valuationUnruledMessage', { count: wa.count }),
                };
            }
            if (wa.kind === 'recheck') {
                return {
                    title: t('watcherAlert.valuationRecheckTitle', { count: wa.count }),
                    message: t('watcherAlert.valuationRecheckMessage', { count: wa.count }),
                };
            }
        }
        return { title: alert.title, message: alert.message };
    }
    const d = driftData(alert);
    if (!d || d.asset_class == null || d.drift_pct == null) {
        return { title: alert.title, message: alert.message };
    }
    const title = t('driftAlert.title', {
        assetClass: localizedClassName(d.asset_class, d.asset_class_cn, lang),
        drift: d.drift_pct.toFixed(1),
    });
    const message = d.actual_pct != null && d.target_pct != null
        ? t('driftAlert.message', { actual: d.actual_pct.toFixed(1), target: d.target_pct.toFixed(1) })
        : alert.message;
    return { title, message };
}

export const DriftYardstick: React.FC<{ alert: DecisionAlert; style?: React.CSSProperties; className?: string }> = ({
    alert, style, className,
}) => {
    const { t } = useTranslation('common');
    const y = driftData(alert)?.yardstick;
    if (!y) return null;

    if (y.kind === 'strategic') {
        return <div className={className} style={style} data-testid="drift-yardstick">{t('driftAlert.vsStrategic')}</div>;
    }

    const link = <a href={RISK_PROFILES_PATH} style={{ color: 'var(--color-primary)', textDecoration: 'none', fontWeight: 600 }} />;
    const name = y.profile_name || t('driftAlert.unnamedProfile');
    const i18nKey = y.is_default ? 'driftAlert.vsRiskProfileDefault' : 'driftAlert.vsRiskProfile';
    return (
        <div className={className} style={style} data-testid="drift-yardstick">
            <Trans t={t} i18nKey={i18nKey} values={{ name }} components={{ profiles: link }} />
        </div>
    );
};

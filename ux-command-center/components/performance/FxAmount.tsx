import React from 'react';
import { useTranslation } from 'react-i18next';
import { useLanguage } from '../../src/context/useLanguage';
import { EMPTY_VALUE } from '../../src/utils/formatMoney';
import { FX_TONE_COLOR, formatFxAmount, fxReasonKey, fxTone } from '../../src/utils/fxEffect';

interface FxAmountProps {
    value: number | null | undefined;
    /** Why the value is null (`FxEffectReason`, `request_failed`, …). Shown as the tooltip of the dash. */
    reason?: string | null;
    compact?: boolean;
    decimals?: number;
    /** Plain (uncoloured) text, e.g. for a total that is not a gain or loss. */
    plain?: boolean;
    testId?: string;
    /** Symbol of the served currency (`useMoney(served).symbol`); ¥ when omitted. */
    symbol?: string;
}

/**
 * One currency-effect amount (served currency, positive = gain). A null value is never 0 and never a bare
 * dash: it renders `—` with its reason as the tooltip and accessible name (fx-effect.md B).
 */
export const FxAmount: React.FC<FxAmountProps> = ({ value, reason, compact = false, decimals = 0, plain = false, testId, symbol }) => {
    const { t } = useTranslation('performance');
    const { lang } = useLanguage();
    if (value == null || Number.isNaN(value)) {
        const why = t(`fxEffect.reasons.${fxReasonKey(reason)}`);
        return (
            <span title={why} aria-label={why} data-testid={testId} data-reason={reason ?? 'unknown'}
                  style={{ color: FX_TONE_COLOR.unknown, cursor: 'help' }}>
                {EMPTY_VALUE}
            </span>
        );
    }
    return (
        <span className="money-value" data-testid={testId} style={plain ? undefined : { color: FX_TONE_COLOR[fxTone(value)] }}>
            {formatFxAmount(value, lang, { compact, decimals, symbol })}
        </span>
    );
};

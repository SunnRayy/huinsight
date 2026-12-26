import React from 'react';

// ── Local KPI tile (currency-bearing — wraps value in .money-value for demo
//    blur; OpsKpi's `value` prop is string|number and can't carry a nested
//    span, so this mirrors its look for the currency KPIs only). ──────────────
export function MoneyKpi({ label, value, sub, accent, icon }: {
    label: string; value: React.ReactNode; sub?: string; accent?: string; icon?: string;
}) {
    return (
        <div style={{
            padding: 18,
            background: 'var(--color-card)',
            border: '1px solid var(--color-border)',
            borderRadius: 12,
            boxShadow: 'var(--shadow-sm)',
            display: 'flex', flexDirection: 'column', gap: 6, minWidth: 0,
            position: 'relative',
        }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                <span className="uis-eyebrow" style={{ fontSize: 10 }}>{label}</span>
                {icon && <span className="material-symbols-outlined" style={{ fontSize: 14, color: 'var(--color-fg-4)' }}>{icon}</span>}
            </div>
            <div className="money-value" style={{
                fontFamily: 'var(--font-mono)', fontWeight: 700,
                fontSize: 24, letterSpacing: '-0.01em',
                color: accent ?? 'var(--color-fg-1)',
            }}>
                {value}
            </div>
            {sub && (
                <div className="money-value" style={{ fontSize: 11, color: 'var(--color-fg-4)', fontFamily: 'var(--font-mono)' }}>
                    {sub}
                </div>
            )}
        </div>
    );
}

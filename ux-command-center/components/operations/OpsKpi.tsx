import React from 'react';
import { Icon } from './Icon';
import { InfoTip } from './InfoTip';

interface OpsKpiProps {
  label: string;
  /** Pre-formatted text, or a node (e.g. an amount whose unknown state carries its reason). */
  value: React.ReactNode;
  sub?: React.ReactNode;
  subColor?: string;
  accent?: string;
  icon?: string;
  dense?: boolean;
  /** Optional hover/focus explanation shown as an info icon next to the label. */
  tip?: { label: string; content: React.ReactNode };
}

export function OpsKpi({ label, value, sub, subColor, accent, icon, dense = false, tip }: OpsKpiProps) {
  return (
    <div style={{
      padding: dense ? 14 : 18,
      background: 'var(--color-card)',
      border: '1px solid var(--color-border)',
      borderRadius: 12,
      boxShadow: 'var(--shadow-sm)',
      display: 'flex', flexDirection: 'column', gap: 6, minWidth: 0,
      position: 'relative',
    }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, minWidth: 0 }}>
          <span className="uis-eyebrow" style={{ fontSize: 10 }}>{label}</span>
          {tip && <InfoTip label={tip.label}>{tip.content}</InfoTip>}
        </span>
        {icon && <Icon name={icon} size={14} color="var(--color-fg-4)" />}
      </div>
      <div style={{
        fontFamily: 'var(--font-mono)', fontWeight: 700,
        fontSize: dense ? 18 : 24, letterSpacing: '-0.01em',
        color: accent ?? 'var(--color-fg-1)',
      }}>
        {value}
      </div>
      {sub && (
        <div style={{ fontSize: 11, color: subColor ?? 'var(--color-fg-4)', fontFamily: 'var(--font-mono)' }}>
          {sub}
        </div>
      )}
    </div>
  );
}

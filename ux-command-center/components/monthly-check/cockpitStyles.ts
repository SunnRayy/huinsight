/** Shared theme-aware style objects for Monthly-Check Cockpit section cards. */
import type React from 'react';

export const LINK_STYLE: React.CSSProperties = {
  fontSize: 11,
  fontWeight: 600,
  color: 'var(--color-primary)',
  textDecoration: 'none',
  whiteSpace: 'nowrap',
};

export const SUB_CARD: React.CSSProperties = {
  padding: '10px 12px',
  borderRadius: 8,
  border: '1px solid var(--color-border-soft)',
  background: 'var(--color-bg)',
  display: 'grid',
  gap: 6,
};

export const CHIP_STYLE: React.CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  gap: 6,
  padding: '4px 9px',
  borderRadius: 6,
  border: '1px solid var(--color-border-soft)',
  background: 'var(--color-bg)',
  fontSize: 11,
  color: 'var(--color-fg-2)',
};

export const KPI_GRID: React.CSSProperties = {
  display: 'grid',
  gridTemplateColumns: 'repeat(auto-fit, minmax(165px, 1fr))',
  gap: 10,
};

export const KPI_BOX: React.CSSProperties = {
  padding: '10px 12px',
  borderRadius: 8,
  border: '1px solid var(--color-border-soft)',
  background: 'var(--color-bg)',
};

export const KPI_LABEL: React.CSSProperties = {
  fontSize: 10,
  fontWeight: 700,
  textTransform: 'uppercase',
  letterSpacing: '0.05em',
  color: 'var(--color-fg-4)',
};

export const KPI_VAL: React.CSSProperties = {
  fontFamily: 'var(--font-mono)',
  fontSize: 15,
  fontWeight: 700,
  color: 'var(--color-fg-1)',
  marginTop: 4,
};

export const QUEUE_BOX: React.CSSProperties = {
  padding: '12px 14px',
  borderRadius: 8,
  border: '1px solid var(--color-border-soft)',
  background: 'var(--color-bg)',
  display: 'grid',
  gap: 8,
};

export const ROW_ITEM: React.CSSProperties = {
  display: 'flex',
  flexWrap: 'wrap',
  alignItems: 'center',
  justifyContent: 'space-between',
  gap: 8,
  padding: '6px 0',
  borderTop: '1px solid var(--color-border-soft)',
  fontSize: 12,
};

export const TH_STYLE: React.CSSProperties = {
  textAlign: 'left',
  padding: '6px 8px',
  fontSize: 10,
  fontWeight: 700,
  textTransform: 'uppercase',
  letterSpacing: '0.05em',
  color: 'var(--color-fg-4)',
  borderBottom: '1px solid var(--color-border-soft)',
};

export const TD_STYLE: React.CSSProperties = {
  padding: '7px 8px',
  fontSize: 12,
  color: 'var(--color-fg-1)',
  borderBottom: '1px solid var(--color-border-soft)',
};

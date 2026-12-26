/** Proportional horizontal band bar for one ratio group (exception / buy / hold / reduce / exception + marker). */
import React from 'react';
import type { RatioBandStatus } from './ratioTypes';

interface Props {
  currentPct: number | null;
  targetPct: number;
  buyBelowPct: number;
  sellAbovePct: number;
  exceptionLowPct: number | null;
  exceptionHighPct: number | null;
  status: RatioBandStatus;
}

function markerColor(status: RatioBandStatus): string {
  if (status === 'exception_low' || status === 'exception_high') return 'var(--color-danger)';
  if (status === 'buy') return 'var(--color-primary)';
  if (status === 'reduce') return 'var(--color-warning)';
  if (status === 'hold') return 'var(--color-success)';
  return 'var(--color-fg-4)';
}

export function RatioBandVisual({
  currentPct,
  targetPct,
  buyBelowPct,
  sellAbovePct,
  exceptionLowPct,
  exceptionHighPct,
  status,
}: Props) {
  const highRef = Math.max(
    exceptionHighPct ?? sellAbovePct * 1.4,
    sellAbovePct * 1.25,
    currentPct ?? 0,
    targetPct * 1.3,
    1,
  );
  const maxScale = Math.min(100, Math.max(highRef * 1.1, sellAbovePct + 2));
  const pos = (v: number) => `${Math.max(0, Math.min(100, (v / maxScale) * 100)).toFixed(2)}%`;
  const widthBetween = (a: number, b: number) =>
    `${Math.max(0, Math.min(100, ((b - a) / maxScale) * 100)).toFixed(2)}%`;

  const lowExc = exceptionLowPct ?? 0;
  const highExc = exceptionHighPct ?? maxScale;

  return (
    <div style={{ display: 'grid', gap: 4 }}>
      <div
        style={{
          position: 'relative',
          height: 8,
          borderRadius: 999,
          background: 'var(--color-border-soft)',
          overflow: 'visible',
        }}
      >
        {/* Exception low zone */}
        {exceptionLowPct != null && (
          <div
            style={{
              position: 'absolute',
              top: 0,
              bottom: 0,
              left: '0%',
              width: widthBetween(0, lowExc),
              background: 'color-mix(in srgb, var(--color-danger) 28%, transparent)',
              borderTopLeftRadius: 999,
              borderBottomLeftRadius: 999,
            }}
          />
        )}
        {/* Buy zone */}
        <div
          style={{
            position: 'absolute',
            top: 0,
            bottom: 0,
            left: pos(lowExc),
            width: widthBetween(lowExc, buyBelowPct),
            background: 'color-mix(in srgb, var(--color-primary) 24%, transparent)',
            borderTopLeftRadius: exceptionLowPct == null ? 999 : 0,
            borderBottomLeftRadius: exceptionLowPct == null ? 999 : 0,
          }}
        />
        {/* Hold zone */}
        <div
          style={{
            position: 'absolute',
            top: 0,
            bottom: 0,
            left: pos(buyBelowPct),
            width: widthBetween(buyBelowPct, sellAbovePct),
            background: 'color-mix(in srgb, var(--color-success) 32%, transparent)',
          }}
        />
        {/* Reduce zone */}
        <div
          style={{
            position: 'absolute',
            top: 0,
            bottom: 0,
            left: pos(sellAbovePct),
            width: widthBetween(sellAbovePct, Math.min(highExc, maxScale)),
            background: 'color-mix(in srgb, var(--color-warning) 26%, transparent)',
            borderTopRightRadius: exceptionHighPct == null ? 999 : 0,
            borderBottomRightRadius: exceptionHighPct == null ? 999 : 0,
          }}
        />
        {/* Exception high zone */}
        {exceptionHighPct != null && exceptionHighPct < maxScale && (
          <div
            style={{
              position: 'absolute',
              top: 0,
              bottom: 0,
              left: pos(exceptionHighPct),
              width: widthBetween(exceptionHighPct, maxScale),
              background: 'color-mix(in srgb, var(--color-danger) 28%, transparent)',
              borderTopRightRadius: 999,
              borderBottomRightRadius: 999,
            }}
          />
        )}
        {/* Target tick */}
        <div
          style={{
            position: 'absolute',
            top: -2,
            bottom: -2,
            left: pos(targetPct),
            width: 1.5,
            background: 'var(--color-fg-2)',
            transform: 'translateX(-50%)',
          }}
        />
        {/* Current share marker */}
        {currentPct != null && (
          <div
            data-testid="ratio-band-marker"
            style={{
              position: 'absolute',
              top: '50%',
              left: pos(currentPct),
              width: 11,
              height: 11,
              borderRadius: '50%',
              background: markerColor(status),
              border: '2px solid var(--color-card)',
              boxShadow: '0 0 0 1px rgba(15, 23, 42, 0.25)',
              transform: 'translate(-50%, -50%)',
            }}
          />
        )}
      </div>
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          fontSize: 10,
          fontFamily: 'var(--font-mono)',
          color: 'var(--color-fg-4)',
        }}
      >
        <span>{exceptionLowPct != null ? `<${exceptionLowPct.toFixed(1)}%` : '0%'}</span>
        <span>
          {buyBelowPct.toFixed(1)}% – {sellAbovePct.toFixed(1)}%
        </span>
        <span>{exceptionHighPct != null ? `>${exceptionHighPct.toFixed(1)}%` : `${maxScale.toFixed(0)}%`}</span>
      </div>
    </div>
  );
}

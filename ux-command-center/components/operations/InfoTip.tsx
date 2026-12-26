import React, { useId, useLayoutEffect, useRef, useState } from 'react';
import { IconBtn } from './Buttons';

interface InfoTipProps {
  /** Accessible name of the trigger, e.g. "Why this is needed". */
  label: string;
  children: React.ReactNode;
}

/** An info button whose explanation opens on hover, keyboard focus and tap (a native
 *  `title` reaches neither touch nor keyboard users). Esc closes it.
 *  Uses fixed positioning anchored to the trigger rect so ancestors with
 *  `overflow-x: auto` (tables, correlation matrix) never clip the popover vertically.
 *  A transparent hover-bridge connects trigger and popover with zero air gap so pointer
 *  users can move smoothly onto links inside the tooltip without dismissing it. */
export function InfoTip({ label, children }: InfoTipProps) {
  const id = useId();
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [pinned, setPinned] = useState(false);
  const open = hovered || focused || pinned;
  const wrapperRef = useRef<HTMLSpanElement | null>(null);
  const tipRef = useRef<HTMLSpanElement | null>(null);
  const [pos, setPos] = useState<{ top: number; left: number; above: boolean } | null>(null);

  useLayoutEffect(() => {
    if (!open || !wrapperRef.current || !tipRef.current) {
      setPos(null);
      return;
    }
    const updatePosition = () => {
      if (!wrapperRef.current || !tipRef.current) return;
      const anchor = wrapperRef.current.getBoundingClientRect();
      const tip = tipRef.current.getBoundingClientRect();
      const pad = 8;
      // Flip above the trigger when placing below would overflow the viewport bottom.
      const fitsBelow = anchor.bottom + tip.height <= window.innerHeight - pad;
      const top = fitsBelow
        ? anchor.bottom
        : Math.max(pad, anchor.top - tip.height);
      const maxLeft = Math.max(pad, window.innerWidth - tip.width - pad);
      const left = Math.min(Math.max(pad, anchor.left), maxLeft);
      setPos({ top, left, above: !fitsBelow });
    };
    updatePosition();
    window.addEventListener('scroll', updatePosition, true);
    window.addEventListener('resize', updatePosition);
    return () => {
      window.removeEventListener('scroll', updatePosition, true);
      window.removeEventListener('resize', updatePosition);
    };
  }, [open]);

  const handleMouseLeave = (e: React.MouseEvent<HTMLSpanElement>) => {
    const next = e.relatedTarget;
    if (next instanceof Node && wrapperRef.current?.contains(next)) return;
    setHovered(false);
  };

  return (
    <span
      ref={wrapperRef}
      style={{ position: 'relative', display: 'inline-flex' }}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={handleMouseLeave}
      onFocus={() => setFocused(true)}
      onBlur={(e) => {
        if (e.relatedTarget instanceof Node && wrapperRef.current?.contains(e.relatedTarget)) return;
        setFocused(false);
        setPinned(false);
      }}
      onKeyDown={(e) => { if (e.key === 'Escape') { setHovered(false); setFocused(false); setPinned(false); } }}
    >
      <IconBtn icon="info" ariaLabel={label} ariaExpanded={open} ariaDescribedBy={open ? id : undefined}
        onClick={() => setPinned((p) => !p)} />
      {open && (
        <span
          ref={tipRef}
          id={id}
          role="tooltip"
          onMouseEnter={() => setHovered(true)}
          onMouseLeave={handleMouseLeave}
          style={{
            position: 'fixed',
            top: pos ? pos.top : 0,
            left: pos ? pos.left : 0,
            zIndex: 60,
            paddingTop: pos?.above ? 0 : 6,
            paddingBottom: pos?.above ? 6 : 0,
            width: 'max-content', maxWidth: 'min(420px, 80vw)',
          }}
        >
          <span
            style={{
              display: 'block',
              padding: '10px 12px',
              background: 'var(--color-surface)', border: '1px solid var(--color-border)',
              borderRadius: 'var(--radius-lg)', boxShadow: 'var(--shadow-md)',
              fontSize: 12, lineHeight: 1.5, fontWeight: 400, color: 'var(--color-fg-2)',
              textTransform: 'none', letterSpacing: 0, whiteSpace: 'normal',
            }}
          >
            {children}
          </span>
        </span>
      )}
    </span>
  );
}

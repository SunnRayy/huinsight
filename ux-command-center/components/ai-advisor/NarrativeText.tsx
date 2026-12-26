import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';

/**
 * Renders an AI report section's narrative (brief or review) as light structure
 * instead of one pre-wrapped text block (BACKLOG P10, the owner 2026-11-21).
 *
 * The models write a loose outline: 【第一步：…】 or "# " headings, "STEP 0 …:"
 * labels run inline (English briefs), "1." numbered points, "- " bullets and
 * ①② sub-points. Nothing is reworded; each line keeps its own marker text.
 *
 * The lead paragraph(s) before the first heading stay visible. When a long
 * remainder follows and the section has structured items under it, the
 * remainder opens on "Show full analysis" so the items come first.
 */

export type NarrativeBlock =
  | { kind: 'heading'; text: string }
  | { kind: 'para'; text: string }
  | { kind: 'item'; marker: string; text: string; level: number };

const BRACKET_HEADING = /^【([^】]+)】\s*(.*)$/;
const MD_HEADING = /^#{1,4}\s+(.+)$/;
const NUMBERED = /^(\d{1,2}[.、)）]|[（(]\d{1,2}[)）]|[一二三四五六七八九十]{1,2}[、.])\s*(.*)$/;
const BULLET = /^([-*•·])\s+(.*)$/;
const CIRCLED = /^([①-⑳])\s*(.*)$/;
// "STEP 4 STRATEGIC LAYER (HOWARD MARKS CYCLE):" in the middle of a paragraph
const INLINE_STEP = /\s+(?=STEP \d+[A-Z0-9 &()/'’\-]*:)/g;
const STEP_LABEL = /^(STEP \d+[A-Z0-9 &()/'’\-]*):\s*(.*)$/;

/** Long enough to fold behind "Show full analysis" (characters of the remainder). */
export const FOLD_THRESHOLD = 280;

export function parseNarrative(raw: string): NarrativeBlock[] {
  const blocks: NarrativeBlock[] = [];
  const lines = raw.replace(/\r\n?/g, '\n').replace(INLINE_STEP, '\n').split('\n');
  for (const line of lines) {
    const indent = line.length - line.trimStart().length;
    const s = line.trim();
    if (!s) continue;
    let m: RegExpMatchArray | null;
    if ((m = s.match(BRACKET_HEADING))) {
      blocks.push({ kind: 'heading', text: m[1] });
      if (m[2]) blocks.push({ kind: 'para', text: m[2] });
    } else if ((m = s.match(MD_HEADING))) {
      blocks.push({ kind: 'heading', text: m[1].replace(/\*\*/g, '') });
    } else if ((m = s.match(STEP_LABEL))) {
      blocks.push({ kind: 'heading', text: m[1] });
      if (m[2]) blocks.push({ kind: 'para', text: m[2] });
    } else if ((m = s.match(CIRCLED))) {
      blocks.push({ kind: 'item', marker: m[1], text: m[2], level: 2 });
    } else if ((m = s.match(BULLET))) {
      blocks.push({ kind: 'item', marker: '•', text: m[2], level: indent >= 2 ? 2 : 1 });
    } else if ((m = s.match(NUMBERED))) {
      blocks.push({ kind: 'item', marker: m[1], text: m[2], level: indent >= 2 ? 2 : 0 });
    } else {
      blocks.push({ kind: 'para', text: s });
    }
  }
  return blocks;
}

/** Splits the blocks into the always-visible lead and the foldable rest. */
export function splitLead(blocks: NarrativeBlock[]): { lead: NarrativeBlock[]; rest: NarrativeBlock[] } {
  const firstHeading = blocks.findIndex((b) => b.kind === 'heading');
  if (firstHeading === -1) return { lead: blocks, rest: [] };
  return { lead: blocks.slice(0, firstHeading), rest: blocks.slice(firstHeading) };
}

const textLength = (blocks: NarrativeBlock[]) => blocks.reduce((n, b) => n + b.text.length, 0);

/** **bold** spans only; everything else is shown as written. */
function Inline({ text }: { text: string }) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return (
    <>
      {parts.map((p, i) =>
        p.startsWith('**') && p.endsWith('**') && p.length > 4 ? (
          <strong key={i} className="font-semibold text-slate-800 dark:text-slate-100">{p.slice(2, -2)}</strong>
        ) : (
          <React.Fragment key={i}>{p}</React.Fragment>
        )
      )}
    </>
  );
}

function Blocks({ blocks }: { blocks: NarrativeBlock[] }) {
  return (
    <>
      {blocks.map((b, i) => {
        if (b.kind === 'heading') {
          return (
            <h4
              key={i}
              data-testid="narrative-heading"
              className={`text-[13px] font-semibold text-slate-800 dark:text-slate-100 ${i === 0 ? '' : 'pt-2'}`}
            >
              {b.text}
            </h4>
          );
        }
        if (b.kind === 'item') {
          const pad = b.level === 0 ? '' : b.level === 1 ? 'pl-3' : 'pl-7';
          return (
            <div key={i} data-testid="narrative-item" className={`flex gap-1.5 ${pad}`}>
              <span className="shrink-0 text-slate-400 dark:text-slate-500 tabular-nums">{b.marker}</span>
              <span className="min-w-0"><Inline text={b.text} /></span>
            </div>
          );
        }
        return <p key={i}><Inline text={b.text} /></p>;
      })}
    </>
  );
}

export function NarrativeText({ text, hasItems }: { text: string; hasItems: boolean }) {
  const { t } = useTranslation('aiAdvisor');
  const [open, setOpen] = useState(false);
  const { lead, rest } = splitLead(parseNarrative(text));
  const foldable = hasItems && textLength(rest) > FOLD_THRESHOLD;
  const showRest = !foldable || open;
  const headings = rest.filter((b) => b.kind === 'heading').map((b) => b.text);

  return (
    <div className="flex gap-3 mb-3 p-3 rounded-lg bg-slate-50 dark:bg-slate-800/40 border border-slate-100 dark:border-slate-700/50">
      <span className="material-symbols-outlined !text-[16px] text-slate-300 dark:text-slate-600 shrink-0 mt-0.5" aria-hidden="true">format_quote</span>
      <div data-testid="narrative" className="min-w-0 flex-1 text-sm text-slate-700 dark:text-slate-300 leading-relaxed space-y-1.5">
        <Blocks blocks={lead} />
        {rest.length > 0 && showRest && (
          <div data-testid="narrative-rest" className={`space-y-1.5 ${lead.length > 0 ? 'pt-1' : ''}`}>
            <Blocks blocks={rest} />
          </div>
        )}
        {foldable && (
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            aria-expanded={open}
            data-testid="narrative-toggle"
            className="inline-flex items-center gap-1 pt-1 text-xs font-medium text-primary hover:underline"
          >
            <span className="material-symbols-outlined !text-[16px]" aria-hidden="true">{open ? 'expand_less' : 'expand_more'}</span>
            {open ? t('briefSection.hideAnalysis') : t('briefSection.showAnalysis')}
          </button>
        )}
        {foldable && !open && headings.length > 0 && (
          <span data-testid="narrative-outline" className="block truncate text-xs text-slate-400 dark:text-slate-500" title={headings.join(' · ')}>
            {headings.join(' · ')}
          </span>
        )}
      </div>
    </div>
  );
}

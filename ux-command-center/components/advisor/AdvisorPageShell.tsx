import React, { useCallback } from 'react';
import { useSearchParams } from 'react-router-dom';
import { LlmKeyNotice } from '../ai-advisor/LlmKeyNotice';
import { useLlmStatus } from '../ai-advisor/useLlmStatus';

// Program RVW / WS-2: the AI Advisors section is five pages (Brief, Strategy Memos,
// Decisions, Reviews, Lessons) instead of one tabbed page. Every page uses this one
// header + tab strip, which keeps the classes of the old AI Advisor page header and
// tab row so nothing changes visually.

export interface AdvisorTab<T extends string = string> {
  id: T;
  label: string;
}

/**
 * The active tab, held in `?tab=<id>` so a tab can be linked to. An unknown or
 * missing value means the first tab. Changing tab replaces the history entry
 * rather than pushing one, so Back leaves the page instead of stepping through tabs.
 */
export function useTabParam<T extends string>(ids: readonly T[]): [T, (id: T) => void] {
  const [params, setParams] = useSearchParams();
  const raw = params.get('tab');
  const active = raw !== null && (ids as readonly string[]).includes(raw) ? (raw as T) : ids[0];
  const setActive = useCallback(
    (id: T) => {
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          next.set('tab', id);
          return next;
        },
        { replace: true },
      );
    },
    [setParams],
  );
  return [active, setActive];
}

interface AdvisorPageShellProps<T extends string> {
  title: string;
  subtitle: string;
  /** Right side of the header (model badge, page-level buttons). */
  actions?: React.ReactNode;
  /** Page-specific callouts shown between the header and the tab strip. */
  notices?: React.ReactNode;
  /** Omit, or pass a single tab, for a page without a tab strip. */
  tabs?: AdvisorTab<T>[];
  activeTab?: T;
  onTabChange?: (id: T) => void;
  children: React.ReactNode;
}

export function AdvisorPageShell<T extends string>({
  title,
  subtitle,
  actions,
  notices,
  tabs,
  activeTab,
  onTabChange,
  children,
}: AdvisorPageShellProps<T>) {
  // Shown on every AI Advisors page, as it was on every tab of the old page.
  const llmOff = useLlmStatus() === false;

  return (
    <div className="p-6 max-w-[1600px] mx-auto w-full bg-gray-50 dark:bg-background-dark min-h-screen">
      <header className="flex justify-between items-start mb-6">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 dark:text-white tracking-tight">{title}</h1>
          <p className="text-slate-500 dark:text-slate-400 mt-0.5 text-sm">{subtitle}</p>
        </div>
        {actions && <div className="flex items-center gap-2">{actions}</div>}
      </header>

      {llmOff && (
        <div className="mb-4">
          <LlmKeyNotice />
        </div>
      )}

      {notices}

      {tabs && tabs.length > 1 && (
        <div
          role="tablist"
          className="flex gap-1 mb-5 border-b border-slate-200 dark:border-border-dark overflow-x-auto"
        >
          {tabs.map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={activeTab === tab.id}
              onClick={() => onTabChange?.(tab.id)}
              className={`px-4 py-2 text-sm font-medium border-b-2 transition-colors -mb-px whitespace-nowrap ${
                activeTab === tab.id
                  ? 'border-primary text-primary'
                  : 'border-transparent text-slate-500 hover:text-slate-700 dark:hover:text-slate-300'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      )}

      {children}
    </div>
  );
}

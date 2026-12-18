import { useEffect, useState, type Dispatch, type SetStateAction } from 'react';
import type { ContextConfig } from '../../src/services/api';
import { usePortfolioFilter } from '../../src/context/usePortfolioFilter';

// The context tiers an LLM call starts from. Brief and Review used to share one copy
// of this state on the tabbed AI Advisor page; now each page starts from the same default.
export const DEFAULT_QUICK_CONTEXT: ContextConfig = {
  tiers: {
    identity: { enabled: true, detail: 'summary' },
    portfolio: { enabled: true, detail: 'summary' },
    market: { enabled: true, detail: 'summary' },
    strategy: { enabled: false, detail: 'summary', timeframe: '30d' },
    transactions: { enabled: true, detail: 'summary', timeframe: '14d' },
  },
  include_realtime: false,
  include_non_rebalanceable: false,
};

/** Context config state that follows the sidebar's "include illiquid" toggle. */
export function useAdvisorContextConfig(): [ContextConfig, Dispatch<SetStateAction<ContextConfig>>] {
  const { includeNonRebalanceable } = usePortfolioFilter();
  const [contextConfig, setContextConfig] = useState<ContextConfig>(DEFAULT_QUICK_CONTEXT);

  useEffect(() => {
    setContextConfig((prev) => {
      if (prev.include_non_rebalanceable === includeNonRebalanceable) {
        return prev;
      }
      return {
        ...prev,
        include_non_rebalanceable: includeNonRebalanceable,
      };
    });
  }, [includeNonRebalanceable]);

  return [contextConfig, setContextConfig];
}

import React from 'react';
import { useTranslation } from 'react-i18next';

/**
 * A failed request the user should know about (BACKLOG B60): shown in place, dismissible, never only
 * logged to the console. `message` null renders nothing.
 */
export const ActionErrorBanner: React.FC<{ message: string | null; onDismiss: () => void; testId?: string }> = ({
  message,
  onDismiss,
  testId = 'action-error',
}) => {
  const { t } = useTranslation('common');
  if (!message) return null;
  return (
    <div
      role="alert"
      data-testid={testId}
      className="mb-4 p-3 rounded-xl border border-red-200 bg-red-50 dark:border-red-900/30 dark:bg-red-900/10 flex items-start gap-2"
    >
      <span className="material-symbols-outlined filled-icon !text-[16px] text-red-500 shrink-0 mt-0.5">error</span>
      <p className="flex-1 text-[12px] text-red-700 dark:text-red-400 font-medium">{message}</p>
      <button
        type="button"
        onClick={onDismiss}
        aria-label={t('actions.dismiss')}
        className="text-red-400 hover:text-red-600 shrink-0"
      >
        <span className="material-symbols-outlined !text-[16px]">close</span>
      </button>
    </div>
  );
};

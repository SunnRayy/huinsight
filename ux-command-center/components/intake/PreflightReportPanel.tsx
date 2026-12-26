/** Pre-flight validation report panel for Month-End Intake Desk (P13). */
import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ChipBtn, Disclosure, Icon, Notice, Pill } from '../operations';
import { useStoredCnyMoney } from '../../src/utils/useMoney';
import type {
  PreflightCheck,
  PreflightCheckSeverity,
  PreflightReport,
  PreflightSummaryData,
  StagedFile,
} from './intakeTypes';

const SECTION_BOX: React.CSSProperties = {
  border: '1px solid var(--color-border)',
  borderRadius: 8,
  overflow: 'hidden',
};

const ROW_STYLE: React.CSSProperties = {
  padding: '10px 12px',
  borderTop: '1px solid var(--color-border-soft)',
  display: 'flex',
  flexDirection: 'column',
  gap: 4,
};

const SEV_TONE: Record<PreflightCheckSeverity, 'danger' | 'warning' | 'success' | 'neutral'> = {
  fail: 'danger',
  warn: 'warning',
  pass: 'success',
  info: 'neutral',
};

/** Checks whose `detail` text may embed portfolio amounts, gold grams, or share quantities (Demo Mode blur). */
const SENSITIVE_DETAIL_CHECKS = new Set(['PF-04', 'PF-05a', 'PF-05b', 'PF-06']);

function formatLocation(check: PreflightCheck): string | null {
  const parts: string[] = [];
  if (check.sheet) parts.push(check.sheet);
  if (check.cell) parts.push(check.cell);
  else if (check.row != null) parts.push(`R${check.row}`);
  return parts.length > 0 ? parts.join(' · ') : null;
}

function resolveRenameAction(
  check: PreflightCheck,
  stagedFiles: StagedFile[],
): { fileId: string; suggested: string } | null {
  if (check.check_id !== 'PF-00b' || !check.data) return null;
  const rawSuggested = check.data.suggested_commit_filename;
  if (typeof rawSuggested !== 'string' || !rawSuggested.trim()) return null;
  const suggested = rawSuggested.trim();
  const explicitId = typeof check.data.file_id === 'string' ? check.data.file_id : null;
  if (explicitId) {
    return { fileId: explicitId, suggested };
  }
  if (!check.file) return null;
  const matched = stagedFiles.find(
    f => f.commit_filename === check.file || f.original_filename === check.file,
  );
  return matched ? { fileId: matched.file_id, suggested } : null;
}

interface CheckRowProps {
  check: PreflightCheck;
  isFirst: boolean;
  stagedFiles: StagedFile[];
  busy?: boolean;
  onApplyRename?: (fileId: string, suggestedFilename: string) => void;
}

const CheckRow: React.FC<CheckRowProps> = ({ check, isFirst, stagedFiles, busy, onApplyRename }) => {
  const { t } = useTranslation('system');
  const loc = formatLocation(check);
  const title = check.title_key
    ? t(check.title_key, { defaultValue: check.check_id })
    : check.check_id;
  const renameAction = onApplyRename ? resolveRenameAction(check, stagedFiles) : null;

  return (
    <li style={{ ...ROW_STYLE, borderTop: isFirst ? 'none' : ROW_STYLE.borderTop }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
        <Pill tone={SEV_TONE[check.severity]}>{t(`intake.severity.${check.severity}`)}</Pill>
        <span className="uis-mono" style={{ fontSize: 11, fontWeight: 700, color: 'var(--color-fg-2)' }}>
          {check.check_id}
        </span>
        <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--color-fg-1)' }}>{title}</span>
        {check.file && (
          <span className="uis-mono" style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>
            {check.file}
          </span>
        )}
        {check.file_origin && (
          <Pill tone={check.file_origin === 'staged' ? 'primary' : 'neutral'}>
            {t(`intake.origin.${check.file_origin}`)}
          </Pill>
        )}
        {loc && (
          <span
            className="uis-mono"
            style={{
              fontSize: 10,
              padding: '1px 6px',
              borderRadius: 4,
              background: 'var(--fill-neutral-soft)',
              color: 'var(--color-fg-2)',
            }}
          >
            {loc}
          </span>
        )}
      </div>
      <div className="uis-body" style={{ fontSize: 12, color: 'var(--color-fg-2)' }}>
        <span
          className={SENSITIVE_DETAIL_CHECKS.has(check.check_id) ? 'money-value' : undefined}
          data-testid={`check-detail-${check.check_id}`}
        >
          {check.detail}
        </span>
      </div>
      {(check.fix_hint || renameAction) && (
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
          {check.fix_hint && (
            <div style={{ display: 'flex', alignItems: 'flex-start', gap: 5, fontSize: 11, color: 'var(--color-fg-3)' }}>
              <Icon name="lightbulb" size={14} color="var(--color-warning)" />
              <span>{check.fix_hint}</span>
            </div>
          )}
          {renameAction && onApplyRename && (
            <ChipBtn
              icon="drive_file_rename_outline"
              disabled={busy}
              data-testid={`apply-rename-${renameAction.fileId}`}
              onClick={() => onApplyRename(renameAction.fileId, renameAction.suggested)}
            >
              {t('intake.applyRename')}
            </ChipBtn>
          )}
        </div>
      )}
    </li>
  );
};

function BatchSummaryBox({ data }: { data: PreflightSummaryData }) {
  const { t } = useTranslation('system');
  const stored = useStoredCnyMoney();
  const rsuEntries = Object.entries(data.rsu_cumulative_shares ?? {});
  const renames = data.filename_renames ?? [];

  return (
    <div
      data-testid="intake-pf08-summary"
      style={{
        padding: '12px 14px',
        borderRadius: 8,
        border: '1px solid var(--color-border)',
        background: 'var(--color-bg)',
        display: 'flex',
        flexDirection: 'column',
        gap: 8,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        <Pill tone="neutral">{t('intake.summary.badge')}</Pill>
        <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-fg-1)' }}>
          {t('intake.summary.title', { month: data.target_month, monthEnd: data.month_end })}
        </span>
        <span className="uis-mono" style={{ fontSize: 10, color: 'var(--color-fg-4)' }}>
          {t('intake.summary.cnyBasis')}
        </span>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 10 }}>
        {data.twr_scope_total != null && (
          <div>
            <div className="uis-eyebrow" style={{ fontSize: 10 }}>{t('intake.summary.twrScopeTotal')}</div>
            <div className="uis-mono" style={{ fontSize: 13, fontWeight: 700, color: 'var(--color-fg-1)', marginTop: 2 }}>
              <span className="money-value" data-testid="pf08-twr-scope-total">
                {stored.str(data.twr_scope_total, { decimals: 2 })}
              </span>
              {data.twr_scope_share_of_liquid_pct != null && (
                <span style={{ fontSize: 11, fontWeight: 500, color: 'var(--color-fg-3)', marginLeft: 6 }}>
                  {t('intake.summary.shareOfLiquid', { pct: data.twr_scope_share_of_liquid_pct.toFixed(1) })}
                </span>
              )}
            </div>
          </div>
        )}

        {data.external_flows && (
          <div>
            <div className="uis-eyebrow" style={{ fontSize: 10 }}>{t('intake.summary.externalFlows')}</div>
            <div className="uis-mono" style={{ fontSize: 13, fontWeight: 700, color: 'var(--color-fg-1)', marginTop: 2 }}>
              <span className="money-value" data-testid="pf08-external-flows-net">
                {stored.str(data.external_flows.net_sum, { decimals: 2, signStyle: 'prefix' })}
              </span>
              <span style={{ fontSize: 11, fontWeight: 500, color: 'var(--color-fg-3)', marginLeft: 6 }}>
                {t('intake.summary.flowCount', { count: data.external_flows.count })}
              </span>
            </div>
          </div>
        )}

        {rsuEntries.length > 0 && (
          <div>
            <div className="uis-eyebrow" style={{ fontSize: 10 }}>{t('intake.summary.rsuShares')}</div>
            <div className="uis-mono" style={{ fontSize: 12, color: 'var(--color-fg-2)', marginTop: 2 }}>
              {rsuEntries.map(([ticker, qty], i) => (
                <React.Fragment key={ticker}>
                  {i > 0 && ' · '}
                  {ticker}:{' '}
                  <span className="money-value" data-testid={`pf08-rsu-${ticker}`}>
                    {qty}
                  </span>
                </React.Fragment>
              ))}
            </div>
          </div>
        )}
      </div>

      {renames.length > 0 && (
        <div style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>
          <span style={{ fontWeight: 600 }}>{t('intake.summary.renamesLabel')}</span>{' '}
          <span className="uis-mono">
            {renames.map(r => `${r.original} → ${r.commit}`).join(', ')}
          </span>
        </div>
      )}
    </div>
  );
}

interface ReportPanelProps {
  report: PreflightReport;
  stagedFiles?: StagedFile[];
  busy?: boolean;
  onApplyRename?: (fileId: string, suggestedFilename: string) => void;
}

export function PreflightReportPanel({ report, stagedFiles = [], busy, onApplyRename }: ReportPanelProps) {
  const { t } = useTranslation('system');
  const [passedOpen, setPassedOpen] = useState(false);

  const failures = report.checks.filter(c => c.severity === 'fail' || c.blocking);
  const warnings = report.checks.filter(c => c.severity === 'warn' && !c.blocking);
  const passedAndInfo = report.checks.filter(c => (c.severity === 'pass' || c.severity === 'info') && !c.blocking);
  const pf08 = report.checks.find(c => c.check_id === 'PF-08' && c.data);
  const summaryData = pf08?.data as unknown as PreflightSummaryData | undefined;

  return (
    <div data-testid="preflight-report" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        <span className="uis-eyebrow" style={{ fontSize: 10 }}>{t('intake.report.heading')}</span>
        <span className="uis-mono" style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>
          {t('intake.report.targetMonthLabel', { month: report.target_month })}
        </span>
        {failures.length > 0 && (
          <Pill tone="danger">{t('intake.report.failCount', { count: failures.length })}</Pill>
        )}
        {warnings.length > 0 && (
          <Pill tone="warning">{t('intake.report.warnCount', { count: warnings.length })}</Pill>
        )}
        <Pill tone="success">{t('intake.report.passCount', { count: report.pass_count })}</Pill>
      </div>

      {failures.length > 0 && (
        <div data-testid="preflight-failures" style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <Notice tone="danger">{t('intake.report.blockingNotice', { count: failures.length })}</Notice>
          <ul style={{ ...SECTION_BOX, listStyle: 'none', margin: 0, padding: 0 }}>
            {failures.map((c, idx) => (
              <CheckRow
                key={`${c.check_id}-${c.file ?? idx}-${idx}`}
                check={c}
                isFirst={idx === 0}
                stagedFiles={stagedFiles}
                busy={busy}
                onApplyRename={onApplyRename}
              />
            ))}
          </ul>
        </div>
      )}

      {warnings.length > 0 && (
        <div data-testid="preflight-warnings" style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <Notice tone="warning">{t('intake.report.warningsNotice', { count: warnings.length })}</Notice>
          <ul style={{ ...SECTION_BOX, listStyle: 'none', margin: 0, padding: 0 }}>
            {warnings.map((c, idx) => (
              <CheckRow
                key={`${c.check_id}-${c.file ?? idx}-${idx}`}
                check={c}
                isFirst={idx === 0}
                stagedFiles={stagedFiles}
                busy={busy}
                onApplyRename={onApplyRename}
              />
            ))}
          </ul>
        </div>
      )}

      {summaryData && <BatchSummaryBox data={summaryData} />}

      {passedAndInfo.length > 0 && (
        <div>
          <Disclosure
            open={passedOpen}
            onToggle={() => setPassedOpen(v => !v)}
            label={t('intake.report.passedDisclosure', { count: passedAndInfo.length })}
            testId="preflight-passed-toggle"
            style={{ padding: '4px 0' }}
          />
          {passedOpen && (
            <ul
              data-testid="preflight-passed-list"
              style={{ ...SECTION_BOX, listStyle: 'none', margin: '6px 0 0', padding: 0 }}
            >
              {passedAndInfo.map((c, idx) => (
                <CheckRow
                  key={`${c.check_id}-${c.file ?? idx}-${idx}`}
                  check={c}
                  isFirst={idx === 0}
                  stagedFiles={stagedFiles}
                />
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

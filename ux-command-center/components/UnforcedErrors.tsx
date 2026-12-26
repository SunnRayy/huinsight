/**
 * UnforcedErrors — the owner's mistakes log ("Mistakes" / 失误记录), Lessons → Mistakes.
 *
 * Contract: docs/api-specs/mistakes-log.md (Program RVW WS-6, decision D7). Also rendered on the
 * old Strategy Alignment page until WS-8, so it takes no props: the prefill flow reads the URL
 * (`?from=loss-review&review_id=<id>` opens the create form filled from that ruling;
 * `?entry=<id>` opens that entry expanded).
 *
 * - Suggested: proposals derived read-only by the API; Accept opens the prefilled form, Dismiss
 *   records it and offers Undo. Not rendered when there are none (or when they cannot be loaded).
 * - Dismissed suggestions: collapsed list with Restore; not rendered when there are none.
 * - Log: date · what happened · est. cost ("—" when unknown) · linked rule · from · actions.
 *   A row expands to the full text, root cause and linked rule. Edit uses the same form.
 *   Delete asks in the page and offers Undo (the API soft-deletes).
 */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { api } from '../src/services/api';
import type { MistakeProposal, MistakeProposalDismiss, MistakeProposalsResponse, UnforcedError } from '../src/services/api/types';
import { EMPTY_VALUE } from '../src/utils/formatMoney';
import { CNY_UNKNOWN, servedOf, type Served } from '../src/services/servedCurrency';
import { ActionBtn, Card, CardHeader, Notice } from './operations';
import { DismissedSuggestions } from './DismissedSuggestions';
import { MistakeForm } from './MistakeForm';
import type { MistakeFormInitial, MistakeFormValues } from './MistakeForm';
import { MistakeSuggestions } from './MistakeSuggestions';
import { MistakesTable } from './MistakesTable';
import { LOSS_REVIEW_FROM, draftFromLossReview, draftFromProposal } from './mistakeDrafts';
import type { MistakeOrigin } from './mistakeDrafts';

interface FormState {
  mode: 'create' | 'edit';
  initial: MistakeFormInitial;
  origin: MistakeOrigin | null;
  entryId: number | null;
  /** Remounts the form when a different draft opens. */
  seq: number;
}

interface PageNotice {
  tone: 'success' | 'info' | 'danger';
  text: string;
  /** Undo of a deleted entry, or of a dismissed suggestion. */
  undoId?: number;
  undoDismiss?: MistakeProposalDismiss;
}

const sameProposal = (a: MistakeProposalDismiss, b: MistakeProposalDismiss) =>
  a.source_type === b.source_type && a.source_key === b.source_key;

function parseId(raw: string | null): number | null {
  if (raw == null || raw === '') return null;
  const n = Number(raw);
  return Number.isInteger(n) && n > 0 ? n : null;
}

export const UnforcedErrors: React.FC = () => {
  const { t } = useTranslation('reports');
  const [params, setParams] = useSearchParams();
  const fromParam = params.get('from');
  const reviewIdParam = parseId(params.get('review_id'));
  const entryParam = parseId(params.get('entry'));

  const [entries, setEntries] = useState<UnforcedError[] | null>(null);
  const [served, setServed] = useState<Served>(CNY_UNKNOWN);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [proposals, setProposals] = useState<MistakeProposalsResponse | null>(null);
  const [proposalError, setProposalError] = useState<string | null>(null);
  const [proposalBusy, setProposalBusy] = useState(false);
  const [form, setForm] = useState<FormState | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [notice, setNotice] = useState<PageNotice | null>(null);
  const formSeq = useRef(0);
  const handledPrefill = useRef<string | null>(null);

  const loadEntries = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const list = await api.getUnforcedErrors();
      setServed(servedOf(list));
      setEntries(list);
    } catch (e) {
      console.error('Failed to fetch the mistakes log:', e);
      setEntries(null);
      setLoadError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  const loadProposals = useCallback(async (): Promise<MistakeProposalsResponse | null> => {
    try {
      const body = await api.getUnforcedErrorProposals();
      setProposals(body);
      return body;
    } catch (e) {
      // The log works without suggestions: not shown on a failed first load, kept as they were
      // on a failed refresh.
      console.error('Failed to fetch suggested mistakes:', e);
      return null;
    }
  }, []);

  useEffect(() => {
    loadEntries();
    loadProposals();
  }, [loadEntries, loadProposals]);

  useEffect(() => {
    if (entryParam != null) setExpandedId(entryParam);
  }, [entryParam]);

  const clearFromParams = useCallback(() => {
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      next.delete('from');
      next.delete('review_id');
      return next;
    }, { replace: true });
  }, [setParams]);

  const openForm = (mode: FormState['mode'], initial: MistakeFormInitial, origin: MistakeOrigin | null, entryId: number | null) => {
    formSeq.current += 1;
    setFormError(null);
    setForm({ mode, initial, origin, entryId, seq: formSeq.current });
  };

  // "Log as a mistake" from a ruled loss review: prefill once the log is loaded (so an
  // already-logged ruling is shown instead of a second form).
  useEffect(() => {
    if (fromParam !== LOSS_REVIEW_FROM || reviewIdParam == null || entries == null) return;
    const marker = `${fromParam}:${reviewIdParam}`;
    if (handledPrefill.current === marker) return;
    handledPrefill.current = marker;
    const existing = entries.find((e) => e.source_type === 'loss_review' && e.source_id === reviewIdParam);
    if (existing) {
      setExpandedId(existing.id);
      setNotice({ tone: 'info', text: t('unforcedErrors.alreadyLogged') });
      clearFromParams();
      return;
    }
    (async () => {
      try {
        const review = await api.getValueTrapReview(reviewIdParam);
        const draft = draftFromLossReview(t, review);
        if (!draft) {
          setNotice({ tone: 'danger', text: t('unforcedErrors.errors.prefillNotRuled', { id: reviewIdParam }) });
          return;
        }
        openForm('create', { error_date: draft.error_date, description: draft.description }, draft.origin, null);
      } catch (e) {
        console.error('Failed to load the loss review for the mistakes form:', e);
        setNotice({ tone: 'danger', text: t('unforcedErrors.errors.prefillFailed', { id: reviewIdParam }) });
      }
    })();
  }, [fromParam, reviewIdParam, entries, t, clearFromParams]);

  const closeForm = () => {
    setForm(null);
    setFormError(null);
    if (fromParam) clearFromParams();
  };

  const handleSubmit = async (values: MistakeFormValues) => {
    if (!form) return;
    setSubmitting(true);
    setFormError(null);
    try {
      if (form.mode === 'create') {
        await api.createUnforcedError({
          ...values,
          ...(form.origin ? {
            source_type: form.origin.source_type,
            source_id: form.origin.source_id,
            source_key: form.origin.source_key ?? null,
          } : {}),
        });
      } else if (form.entryId != null) {
        await api.updateUnforcedError(form.entryId, values);
      }
      const hadOrigin = form.origin != null;
      closeForm();
      setNotice(null);
      await loadEntries();
      if (hadOrigin) await loadProposals();
    } catch (e) {
      console.error('Failed to save the mistake:', e);
      setFormError(t('unforcedErrors.errors.saveEntry'));
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (id: number) => {
    setDeleting(true);
    try {
      await api.deleteUnforcedError(id);
      setConfirmDeleteId(null);
      if (expandedId === id) setExpandedId(null);
      setNotice({ tone: 'success', text: t('unforcedErrors.deleted'), undoId: id });
      await loadEntries();
    } catch (e) {
      console.error('Failed to delete the mistake:', e);
      setNotice({ tone: 'danger', text: t('unforcedErrors.errors.deleteEntry') });
    } finally {
      setDeleting(false);
    }
  };

  const handleUndo = async (id: number) => {
    try {
      await api.restoreUnforcedError(id);
      setNotice({ tone: 'success', text: t('unforcedErrors.restored') });
      await loadEntries();
    } catch (e) {
      console.error('Failed to restore the mistake:', e);
      setNotice({ tone: 'danger', text: t('unforcedErrors.errors.restoreEntry') });
    }
  };

  const handleAccept = (p: MistakeProposal) => {
    const draft = draftFromProposal(t, p);
    openForm('create', { error_date: draft.error_date, description: draft.description }, draft.origin, null);
  };

  const handleDismiss = async (p: MistakeProposal) => {
    const key: MistakeProposalDismiss = { source_type: p.source_type, source_key: p.source_key };
    setProposalBusy(true);
    setProposalError(null);
    try {
      await api.dismissUnforcedErrorProposal(key);
      setProposals((cur) => cur && { ...cur, proposals: cur.proposals.filter((x) => !sameProposal(x, key)) });
      setNotice({ tone: 'success', text: t('unforcedErrors.suggested.dismissed'), undoDismiss: key });
      await loadProposals();
    } catch (e) {
      console.error('Failed to dismiss the suggestion:', e);
      setProposalError(t('unforcedErrors.errors.dismiss'));
    } finally {
      setProposalBusy(false);
    }
  };

  /** Undo right after a dismissal, or Restore in the dismissed list. */
  const handleRestoreSuggestion = async ({ source_type, source_key }: MistakeProposalDismiss) => {
    const key: MistakeProposalDismiss = { source_type, source_key };
    setProposalBusy(true);
    setProposalError(null);
    try {
      await api.restoreUnforcedErrorProposal(key);
      setProposals((cur) => cur && { ...cur, dismissed: cur.dismissed.filter((x) => !sameProposal(x, key)) });
      const body = await loadProposals();
      const hidden = body != null && !body.proposals.some((x) => sameProposal(x, key));
      setNotice(hidden
        ? { tone: 'info', text: t('unforcedErrors.suggested.restoredNotListed') }
        : { tone: 'success', text: t('unforcedErrors.suggested.restored') });
    } catch (e) {
      console.error('Failed to restore the suggestion:', e);
      setNotice({ tone: 'danger', text: t('unforcedErrors.errors.restoreSuggestion') });
    } finally {
      setProposalBusy(false);
    }
  };

  const confirmEntry = confirmDeleteId != null ? entries?.find((e) => e.id === confirmDeleteId) : undefined;
  const logButton = (
    <ActionBtn icon="add" onClick={() => openForm('create', {}, null, null)}>{t('unforcedErrors.logMistake')}</ActionBtn>
  );

  let body: React.ReactNode;
  if (loading && entries == null) {
    body = (
      <div role="status" data-testid="mistakes-loading" style={{ padding: '12px 4px', fontSize: 12, color: 'var(--color-fg-3)' }}>
        {t('unforcedErrors.loading')}
      </div>
    );
  } else if (loadError) {
    body = (
      <Notice
        tone="danger"
        detail={loadError}
        action={<ActionBtn icon="refresh" onClick={loadEntries}>{t('unforcedErrors.retry')}</ActionBtn>}
      >
        {t('unforcedErrors.errorTitle')}
      </Notice>
    );
  } else if (entries && entries.length === 0) {
    body = (
      <div data-testid="mistakes-empty" style={{ padding: '20px 8px', textAlign: 'center', fontSize: 12, color: 'var(--color-fg-3)' }}>
        <div style={{ fontWeight: 700, color: 'var(--color-fg-1)', marginBottom: 4 }}>{t('unforcedErrors.emptyTitle')}</div>
        <p style={{ margin: '0 auto 10px', maxWidth: 520 }}>{t('unforcedErrors.emptyBody')}</p>
        {!form && logButton}
      </div>
    );
  } else if (entries) {
    body = (
      <>
        {confirmEntry && (
          <Notice
            tone="warning"
            action={(
              <span style={{ display: 'inline-flex', gap: 6 }}>
                <ActionBtn danger icon="delete" onClick={() => handleDelete(confirmEntry.id)} disabled={deleting}>
                  {t('unforcedErrors.delete')}
                </ActionBtn>
                <ActionBtn onClick={() => setConfirmDeleteId(null)} disabled={deleting}>{t('unforcedErrors.cancel')}</ActionBtn>
              </span>
            )}
          >
            {t('unforcedErrors.confirmDelete', { date: confirmEntry.error_date ?? EMPTY_VALUE })}
          </Notice>
        )}
        <MistakesTable
          entries={entries}
          expandedId={expandedId}
          selectedId={confirmDeleteId ?? expandedId}
          onToggle={(id) => setExpandedId((cur) => (cur === id ? null : id))}
          onEdit={(e) => openForm('edit', e, null, e.id)}
          onDelete={(e) => { setConfirmDeleteId(e.id); setNotice(null); }}
          served={served}
        />
      </>
    );
  }

  const showSuggestions = !!proposals && proposals.proposals.length > 0;
  const undoId = notice?.undoId;
  const undoDismiss = notice?.undoDismiss;
  let undo: (() => void) | undefined;
  if (undoId != null) undo = () => handleUndo(undoId);
  else if (undoDismiss) undo = () => handleRestoreSuggestion(undoDismiss);

  return (
    <Card padding={0}>
      <CardHeader
        icon="report"
        title={t('unforcedErrors.title')}
        sub={t('unforcedErrors.subtitle')}
        right={entries && entries.length > 0 && !form ? logButton : undefined}
      />
      <div style={{ padding: 16, display: 'flex', flexDirection: 'column', gap: 12 }}>
        {notice && (
          <Notice
            tone={notice.tone}
            action={undo && (
              <ActionBtn icon="undo" onClick={undo} disabled={!!undoDismiss && proposalBusy}>{t('unforcedErrors.undo')}</ActionBtn>
            )}
          >
            {notice.text}
          </Notice>
        )}
        {showSuggestions && proposals && (
          <MistakeSuggestions
            proposals={proposals.proposals}
            minDropPp={proposals.sources?.loss_review?.min_further_drop_pp ?? null}
            busy={proposalBusy}
            error={proposalError}
            onAccept={handleAccept}
            onDismiss={handleDismiss}
          />
        )}
        {proposals && proposals.dismissed.length > 0 && (
          <DismissedSuggestions dismissed={proposals.dismissed} busy={proposalBusy} onRestore={handleRestoreSuggestion} />
        )}
        {form && (
          <React.Fragment key={form.seq}>
            <MistakeForm
              mode={form.mode}
              initial={form.initial}
              origin={form.origin}
              submitting={submitting}
              error={formError}
              onSubmit={handleSubmit}
              onCancel={closeForm}
            />
          </React.Fragment>
        )}
        {body}
      </div>
    </Card>
  );
};

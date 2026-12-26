import React, { useCallback, useEffect, useId, useRef, useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { useLocation } from 'react-router-dom';
import { api } from '../../src/services/api';
import { SettingsAPI } from '../../src/services/api';
import type {
    MonthEndInput, MonthEndMonth, ReturnsInputsState, ReturnsOwnerResult, SourceConfig, TtfundCoverageRecord,
    TwrRereviewChange, TwrRereviewPreview,
} from '../../src/services/api';
import { FlowReviewCard } from '../performance/FlowReviewCard';
import { MonthEndIntakeDesk } from '../intake/MonthEndIntakeDesk';
import { isReviewInput, monthCells, monthEndInputText, monthLabel, monthReady } from '../performance/monthEndLabels';
import { useStoredCnyMoney } from '../../src/utils/useMoney';
import {
    ActionBtn, Card, CardHeader, ChecklistRow, ChipBtn, Disclosure, FieldLabel, FormInput, FormTextarea, Icon, IconBtn,
    InfoTip, ModalShell, MonthStrip, Notice, OpsTable, Pill, SectionTitle,
} from '../operations';
import type { ColDef } from '../operations';

const ROW: React.CSSProperties = { padding: '16px 20px', display: 'flex', flexDirection: 'column', gap: 10 };
const TABLE_BOX: React.CSSProperties = { border: '1px solid var(--color-border)', borderRadius: 8, overflowX: 'auto' };
const ACTIONS: React.CSSProperties = { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 };
const MUTED_NOTE: React.CSSProperties = { display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, color: 'var(--color-fg-3)', margin: 0 };
const SUMMARY_LIST: React.CSSProperties = {
    listStyle: 'none', margin: '12px 0 0', padding: 0, border: '1px solid var(--color-border)', borderRadius: 8,
    fontSize: 12, color: 'var(--color-fg-2)',
};
const SUMMARY_ITEM: React.CSSProperties = { padding: '8px 12px', borderTop: '1px solid var(--color-border-soft)', display: 'flex', gap: 8, flexWrap: 'wrap' };
const mono = (text: React.ReactNode) => <span className="uis-mono">{text}</span>;

/** Data sources accepted for upload, by registry format (same map as DataSourceManager). */
const FORMAT_ACCEPT: Record<string, string> = { csv: '.csv', flex_csv: '.csv', xlsx: '.xlsx,.xls' };
const HASHES = new Set(['#month-end', '#returns-inputs', '#investment-confirmations']);

/** "Nov 2026" / "2026年11月" for a YYYY-MM month (UTC). */
function nextDay(iso: string | null | undefined): string {
    if (!iso) return '';
    const d = new Date(`${iso.slice(0, 10)}T12:00:00Z`);
    d.setUTCDate(d.getUTCDate() + 1);
    return d.toISOString().slice(0, 10);
}

/** Month-end data (P10, plan 2026-12-04-data-completeness-ux.md §3): which months Returns
 *  include, what the waiting month still needs (with the action for each), and the reviewed
 *  history. Performance → Returns links here (`#month-end`; `#returns-inputs` still works). */
export function ReturnsInputs({ onCommitted }: { onCommitted?: () => void } = {}) {
    const { t, i18n } = useTranslation('performance');
    const { hash } = useLocation();
    const [state, setState] = useState<ReturnsInputsState | null>(null);
    const [loadError, setLoadError] = useState<string | null>(null);
    const [sources, setSources] = useState<SourceConfig[]>([]);
    const [lockedNeedsAction, setLockedNeedsAction] = useState(false);
    const load = useCallback(() => {
        api.getReturnsInputs()
            .then(r => { setState(r); setLoadError(null); })
            .catch(e => { setState(null); setLoadError(e instanceof Error ? e.message : String(e)); });
    }, []);
    const handleIntakeCommitted = useCallback(() => {
        load();
        onCommitted?.();
    }, [load, onCommitted]);
    useEffect(() => { load(); }, [load]);
    // Deliberate (B60): the registry only narrows the file picker; uploads work without it, and the page's own
    // Data Sources list reports the same failure.
    useEffect(() => { SettingsAPI.getSources().then(r => setSources(r.sources)).catch(() => setSources([])); }, []);
    useEffect(() => {
        if (HASHES.has(hash)) document.getElementById('month-end')?.scrollIntoView?.();
    }, [hash, state]);
    const lang = i18n.resolvedLanguage;
    const monthEndData = state?.coverage?.month_end ?? null;
    const waiting = monthEndData?.months.find(m => m.state === 'waiting');
    const current = monthEndData?.months.find(m => m.state === 'in_progress');
    const ready = monthReady(waiting);
    const needsYou = (!!waiting?.overdue && !ready) || (state?.corrections ?? 0) > 0 || !!state?.needs_review || lockedNeedsAction;
    const pill = !state ? null
        : needsYou ? <Pill tone="warning">{t('monthEnd.pill.needsYou')}</Pill>
        : ready ? <Pill tone="primary">{t('monthEnd.pill.ready')}</Pill>
        : waiting ? <Pill tone="neutral">{t('monthEnd.pill.waiting')}</Pill>
        : <Pill tone="success">{t('monthEnd.pill.upToDate')}</Pill>;
    const cells = monthCells(t, monthEndData?.months ?? [], lang);
    return <section id="month-end" data-testid="returns-inputs" style={{ marginBottom: 24, scrollMarginTop: 24 }}>
        <span id="returns-inputs" />
        <Card padding={0}>
            <CardHeader icon="event_available" title={t('returnsInputs.title')} sub={t('returnsInputs.subtitle')} right={pill} />
            {loadError && <div data-testid="month-end-error" style={{ padding: '16px 20px' }}>
                <Notice tone="danger" detail={loadError}>{t('monthEnd.loadError')}</Notice>
            </div>}
            {cells.length > 0 && <div style={{ padding: '16px 20px 4px' }}>
                <MonthStrip cells={cells} label={t('monthEnd.strip')} testId="month-strip" />
            </div>}
            <MonthEndIntakeDesk onCommitted={handleIntakeCommitted} />
            {!state ? null : waiting
                ? <MonthChecklist month={waiting} lang={lang} sources={sources} cnThrough={state?.coverage?.cn_coverage?.through}
                    records={state?.coverage?.cn_coverage?.records ?? []} onChanged={load} />
                : <>
                    {current && <p className="uis-body" style={{ margin: 0, padding: '12px 20px 0' }}>
                        {t('monthEnd.allIn', { month: monthLabel(`${current.month}-01`, lang) })}</p>}
                    <ul style={{ margin: '12px 0 0', padding: 0 }}>
                        <TtfundRow input={null} through={state?.coverage?.cn_coverage?.through}
                            records={state?.coverage?.cn_coverage?.records ?? []} onChanged={load}
                            source={sources.find(s => s.key === CN_FUND_KEY)} />
                    </ul>
                </>}
            <div style={{ borderTop: '1px solid var(--color-border-soft)' }}>
                <LockedRow state={state} onChanged={load} onNeedsAction={setLockedNeedsAction} />
            </div>
        </Card>
    </section>;
}

function MonthChecklist({ month, lang, sources, cnThrough, records, onChanged }: {
    month: MonthEndMonth; lang?: string; sources: SourceConfig[]; cnThrough?: string | null;
    records: TtfundCoverageRecord[]; onChanged: () => void;
}) {
    const { t } = useTranslation('performance');
    const name = monthLabel(`${month.month}-01`, lang);
    const inputs = month.inputs ?? [];
    const hasReviews = inputs.some(isReviewInput);
    const allDone = inputs.length > 0 && inputs.every(i => i.done);
    return <div data-testid="month-end-checklist" style={{ paddingTop: 12 }}>
        <div style={{ padding: '0 20px 8px', display: 'flex', alignItems: 'baseline', gap: 8, flexWrap: 'wrap' }}>
            <SectionTitle icon="checklist" title={t('monthEnd.needs', { month: name })} style={{ marginBottom: 0 }} />
            <span className="uis-mono" style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>
                {t('monthEnd.progress', { done: month.done ?? 0, total: month.total ?? 0 })}</span>
        </div>
        {month.overdue && !allDone && <div style={{ padding: '0 20px 8px' }}><Notice tone="warning">{t('monthEnd.overdue', { month: name })}</Notice></div>}
        {allDone && <div style={{ padding: '0 20px 8px' }}><Notice>{t('monthEnd.readyNextSync', { month: name })}</Notice></div>}
        <ul style={{ margin: 0, padding: 0 }}>
            {inputs.map(input => input.code === 'ttfund'
                ? <TtfundRow key="ttfund" input={input} through={cnThrough} records={records} onChanged={onChanged}
                    source={sources.find(s => s.key === CN_FUND_KEY)} />
                : <InputRow key={`${input.code}-${input.source_system ?? ''}`} input={input} monthName={name}
                    source={sources.find(s => s.key === readerKey(input))} onChanged={onChanged} />)}
        </ul>
        {hasReviews && <div id="investment-confirmations" style={{ padding: '4px 20px 12px' }}>
            <span className="uis-eyebrow" style={{ fontSize: 10 }}>{t('monthEnd.confirmations')}</span>
            <FlowReviewCard embedded onSaved={onChanged} />
        </div>}
    </div>;
}

/** Reader key of an input's upload action (`upload_reader:<key>` or the confirm row's `upload`). */
function readerKey(input: MonthEndInput): string | undefined {
    if (input.upload) return input.upload;
    return input.action.startsWith('upload_reader:') ? input.action.slice('upload_reader:'.length) : undefined;
}

const InputRow: React.FC<{ input: MonthEndInput; monthName: string; source?: SourceConfig; onChanged: () => void }> = ({
    input, monthName, source, onChanged,
}) => {
    const { t } = useTranslation('performance');
    const [busy, setBusy] = useState(false);
    const [result, setResult] = useState<{ ok: boolean; message?: string } | null>(null);
    const fileRef = useRef<HTMLInputElement | null>(null);
    const sourceName = input.source ? t(`flows.sources.${input.source}`, { defaultValue: input.source }) : '';
    const title = monthEndInputText(t, input, { month: monthName });
    const key = readerKey(input);
    const multiple = Object.keys(source?.file_patterns ?? {}).length >= 2;

    async function upload(files: File[]) {
        if (!key || files.length === 0) return;
        setBusy(true); setResult(null);
        try {
            for (const file of files) await SettingsAPI.uploadSourceFile(key, file);
            setResult({ ok: true }); onChanged();
        } catch (e) { setResult({ ok: false, message: (e as Error).message }); }
        finally { setBusy(false); }
    }
    async function confirmNoActivity() {
        if (!input.event_key) return;
        setBusy(true); setResult(null);
        try { await api.saveFlowReview(input.event_key, { decision: 'internal' }); onChanged(); }
        catch { setResult({ ok: false, message: t('monthEnd.confirmFailed') }); }
        finally { setBusy(false); }
    }
    const actions = isReviewInput(input) || !key ? null : <>
        <input ref={fileRef} type="file" multiple={multiple} style={{ display: 'none' }}
            accept={source ? FORMAT_ACCEPT[source.format] : undefined} aria-label={`${t('monthEnd.upload')} ${sourceName || t('monthEnd.fallbackSource')}`}
            onChange={e => { const files: File[] = e.target.files ? Array.from(e.target.files) : []; e.target.value = ''; void upload(files); }} />
        <ActionBtn variant="primary" icon={busy ? 'progress_activity' : 'upload_file'} disabled={busy} onClick={() => fileRef.current?.click()}>
            {t(busy ? 'monthEnd.uploading' : 'monthEnd.upload')}
        </ActionBtn>
        {input.action === 'confirm_no_activity' && <ChipBtn icon="block" disabled={busy} onClick={() => void confirmNoActivity()}>
            {t('monthEnd.noActivity', { source: sourceName, month: monthName })}</ChipBtn>}
    </>;
    return <ChecklistRow testId={`month-end-input-${input.code}${input.source_system ? `-${input.source_system}` : ''}`}
        done={input.done} title={title} actions={actions}>
        {result?.ok && <Notice>{t('monthEnd.uploaded')}</Notice>}
        {result && !result.ok && <Notice tone="danger" detail={result.message}>{t('monthEnd.uploadFailed')}</Notice>}
    </ChecklistRow>;
};

// ─── TTFund ─────────────────────────────────────────────────────────────────────

interface Declaration { from: string; to: string; note: string }

/** Reader key of the CN Funds workbook, the TTFund evidence since the units check. */
const CN_FUND_KEY = 'cn_fund';

/** TTFund trades to month-end, as a checklist row. `input` is null when no month is waiting.
 *  Proof comes from the CN Funds workbook (units check, returns-owner-actions.md "TTFund from the
 *  CN Funds workbook"); the export and the declaration are the fallbacks under "Other ways". */
const TtfundRow: React.FC<{
    input: MonthEndInput | null; through?: string | null; records: TtfundCoverageRecord[];
    onChanged: () => void; source?: SourceConfig;
}> = ({ input, through, records: unsorted, onChanged, source }) => {
    const { t, i18n } = useTranslation('performance');
    const fileRef = useRef<HTMLInputElement | null>(null);
    const workbookRef = useRef<HTMLInputElement | null>(null);
    const [busy, setBusy] = useState(false);
    const [expanded, setExpanded] = useState(false);
    const [otherWays, setOtherWays] = useState(false);
    const [howTo, setHowTo] = useState(false);
    const [modal, setModal] = useState<0 | 1 | 2>(0);
    const [draft, setDraft] = useState<Declaration>({ from: '', to: '', note: '' });
    const [result, setResult] = useState<{ kind: 'done' | 'uploaded' | 'uploadFailed' | 'declareFailed'; end?: string; reason?: string } | null>(null);
    const needsAction = !!input && !input.done;
    const known = through || input?.latest_date || '—';
    const end = input?.needed_through || '';
    const records = [...unsorted].sort((a, b) => b.from.localeCompare(a.from));
    const check = input?.units_check ?? null;
    const gaps = needsAction ? check?.mismatches ?? [] : [];
    const viaWorkbook = input?.evidence === 'holdings_check'
        || (!input && records.some(r => r.basis === 'holdings_check' && r.to === through));
    const units = (value: number) => Math.abs(value).toLocaleString(i18n.resolvedLanguage, { maximumFractionDigits: 2 });

    async function run(kind: 'uploadFailed' | 'declareFailed', action: () => Promise<ReturnsOwnerResult>) {
        setBusy(true); setResult(null);
        try {
            const out = await action();
            setResult({ kind: 'done', end: out.coverage?.coverage_end || '—' });
            setModal(0); setDraft({ from: '', to: '', note: '' }); onChanged();
        } catch (e) {
            setModal(0);
            setResult({ kind, reason: (e as Error).message });
        } finally { setBusy(false); }
    }
    async function uploadWorkbook(file: File) {
        setBusy(true); setResult(null);
        try { await SettingsAPI.uploadSourceFile(CN_FUND_KEY, file); setResult({ kind: 'uploaded' }); onChanged(); }
        catch (e) { setResult({ kind: 'uploadFailed', reason: (e as Error).message }); }
        finally { setBusy(false); }
    }
    function declare() {
        if (!draft.from && !draft.to && needsAction) setDraft({ from: nextDay(known === '—' ? null : known), to: end, note: '' });
        setModal(1);
    }
    const cols: ColDef<TtfundCoverageRecord>[] = [
        { label: t('returnsInputs.ttfund.period'), mono: true, nowrap: true, render: r => `${r.from} → ${r.to}` },
        { label: t('returnsInputs.ttfund.source'), align: 'right', render: r =>
            <Pill tone={r.basis === 'owner_attestation' ? 'neutral' : 'success'}>{t(`returnsInputs.ttfund.basis.${r.basis}`)}</Pill> },
    ];
    const title = needsAction
        ? gaps.length ? t('monthEnd.ttfundGapTitle', { end, count: gaps.length }) : t('monthEnd.ttfundTodo', { end, through: known })
        : viaWorkbook ? t('monthEnd.done.ttfundWorkbook', { through: known }) : t('monthEnd.done.ttfund', { through: known });
    const status = needsAction
        ? gaps.length ? t('monthEnd.ttfundGapHint') : t('monthEnd.ttfundHint', { end })
        : viaWorkbook && check?.ok ? t('monthEnd.ttfundWorkbookOk', { count: check.funds, date: check.through }) : undefined;
    const actions = <>
        <InfoTip label={t('returnsInputs.whyLabel')}>{t('returnsInputs.ttfund.why')}</InfoTip>
        {!needsAction && records.length > 0 && <IconBtn icon={expanded ? 'expand_less' : 'expand_more'} ariaExpanded={expanded}
            ariaLabel={t(expanded ? 'returnsInputs.ttfund.hidePeriods' : 'returnsInputs.ttfund.showPeriods')}
            onClick={() => setExpanded(v => !v)} />}
    </>;
    return <ChecklistRow testId="month-end-input-ttfund" done={!needsAction} title={title}
        status={status} actions={actions} actionsWhenDone>
        {gaps.length > 0 && <ul data-testid="ttfund-unit-gaps" style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: 'var(--color-fg-2)' }}>
            {gaps.map(g => <li key={g.fund_code} className="uis-body" style={{ fontSize: 12 }}>
                {t(g.gap < 0 ? 'monthEnd.ttfundGapFewer' : 'monthEnd.ttfundGapMore', {
                    fund: [g.fund_code, g.fund_name].filter(Boolean).join(' '), units: units(g.gap),
                    date: check?.through, since: g.since || '—',
                })}
            </li>)}
        </ul>}
        {needsAction && <>
            <div style={ACTIONS}>
                <input ref={workbookRef} type="file" accept={FORMAT_ACCEPT[source?.format ?? 'xlsx']} style={{ display: 'none' }}
                    aria-label={t('monthEnd.uploadWorkbook')}
                    onChange={e => { const file = e.target.files?.[0]; e.target.value = ''; if (file) void uploadWorkbook(file); }} />
                <ActionBtn variant="primary" icon={busy ? 'progress_activity' : 'upload_file'} disabled={busy}
                    onClick={() => workbookRef.current?.click()}>{t(busy ? 'monthEnd.uploading' : 'monthEnd.uploadWorkbook')}</ActionBtn>
            </div>
            <Disclosure open={otherWays} onToggle={() => setOtherWays(v => !v)} label={t('monthEnd.otherWays')}
                testId="ttfund-other-ways-toggle" style={{ padding: 0 }} />
            {otherWays && <div data-testid="ttfund-other-ways" style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                <div style={ACTIONS}>
                    <input ref={fileRef} type="file" accept=".json,application/json" style={{ display: 'none' }} aria-label={t('returnsInputs.ttfund.upload')}
                        onChange={e => { const file = e.target.files?.[0]; e.target.value = ''; if (file) void run('uploadFailed', () => api.importTtfundPull(file)); }} />
                    <ChipBtn icon="upload_file" disabled={busy} onClick={() => fileRef.current?.click()}>{t('returnsInputs.ttfund.upload')}</ChipBtn>
                    <ChipBtn icon="edit_calendar" disabled={busy} onClick={declare}>{t('returnsInputs.ttfund.declareToggle')}</ChipBtn>
                </div>
                <Disclosure open={howTo} onToggle={() => setHowTo(v => !v)} label={t('monthEnd.howTo')} testId="ttfund-howto-toggle" style={{ padding: 0 }} />
                {howTo && <p className="uis-body" data-testid="ttfund-howto" style={{ margin: 0, fontSize: 12 }}>
                    <Trans t={t} i18nKey="monthEnd.howToText" values={{ from: nextDay(known === '—' ? null : known) || '…', to: end || '…' }}
                        components={{ c: <code className="uis-mono" style={{ fontSize: 11 }} /> }} />
                </p>}
            </div>}
        </>}
        {(needsAction ? otherWays : expanded) && records.length > 0 && <>
            <span className="uis-eyebrow" style={{ fontSize: 10 }}>{t('returnsInputs.ttfund.periods')}</span>
            <div style={TABLE_BOX} data-testid="ttfund-coverage-records">
                <OpsTable cols={cols} rows={records} density="compact" rowKey={r => `${r.from}-${r.basis}`} />
            </div>
        </>}
        {result?.kind === 'done' && <Notice>{t('returnsInputs.ttfund.done', { date: result.end })}</Notice>}
        {result?.kind === 'uploaded' && <Notice>{t('monthEnd.uploaded')}</Notice>}
        {result?.kind === 'uploadFailed' && <Notice tone="danger" detail={result.reason}>{t('returnsInputs.ttfund.uploadFailed')}</Notice>}
        {result?.kind === 'declareFailed' && <Notice tone="danger" detail={result.reason}
            action={<ChipBtn icon="edit" onClick={() => setModal(1)}>{t('returnsInputs.ttfund.editDeclaration')}</ChipBtn>}>
            {t('returnsInputs.ttfund.declareFailed')}
        </Notice>}
        {modal !== 0 && <DeclareModal step={modal} draft={draft} busy={busy} onDraft={setDraft} onStep={setModal}
            onSubmit={() => void run('declareFailed', () => api.attestTtfund(draft.from, draft.to, draft.note.trim()))} />}
    </ChecklistRow>;
};

function DeclareModal({ step, draft, busy, onDraft, onStep, onSubmit }: {
    step: 1 | 2; draft: Declaration; busy: boolean;
    onDraft: (d: Declaration) => void; onStep: (s: 0 | 1 | 2) => void; onSubmit: () => void;
}) {
    const { t } = useTranslation('performance');
    const ids = { from: useId(), to: useId(), note: useId() };
    const valid = !!draft.from && !!draft.to && draft.from <= draft.to && !!draft.note.trim();
    const close = () => onStep(0);
    const footer = step === 1
        ? <>
            <ChipBtn onClick={close}>{t('returnsInputs.cancel')}</ChipBtn>
            <ActionBtn variant="primary" icon="arrow_forward" disabled={!valid} onClick={() => onStep(2)}>{t('returnsInputs.ttfund.continue')}</ActionBtn>
        </>
        : <>
            <ChipBtn onClick={() => onStep(1)}>{t('returnsInputs.ttfund.back')}</ChipBtn>
            <ActionBtn variant="primary" icon={busy ? 'progress_activity' : 'check'} disabled={busy} onClick={onSubmit}>{t('returnsInputs.ttfund.declare')}</ActionBtn>
        </>;
    return <ModalShell title={t('returnsInputs.ttfund.declare')} subtitle={t(`returnsInputs.ttfund.step${step}`)}
        closeLabel={t('returnsInputs.cancel')} onClose={close} footer={footer}>
        {step === 1 ? <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <p className="uis-body" style={{ margin: 0 }}>{t('returnsInputs.ttfund.intro')}</p>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 12 }}>
                <div><FieldLabel htmlFor={ids.from}>{t('returnsInputs.ttfund.from')}</FieldLabel>
                    <FormInput id={ids.from} type="date" mono value={draft.from} onChange={from => onDraft({ ...draft, from })} /></div>
                <div><FieldLabel htmlFor={ids.to}>{t('returnsInputs.ttfund.to')}</FieldLabel>
                    <FormInput id={ids.to} type="date" mono value={draft.to} onChange={to => onDraft({ ...draft, to })} /></div>
            </div>
            <div><FieldLabel htmlFor={ids.note}>{t('returnsInputs.ttfund.note')}</FieldLabel>
                <FormTextarea id={ids.note} maxLength={500} value={draft.note} placeholder={t('returnsInputs.ttfund.notePlaceholder')}
                    onChange={note => onDraft({ ...draft, note })} /></div>
        </div> : <div>
            <p className="uis-body" style={{ margin: 0 }}>{t('returnsInputs.ttfund.confirm', { from: draft.from, to: draft.to })}</p>
            <ul style={SUMMARY_LIST}>
                <li style={{ ...SUMMARY_ITEM, borderTop: 'none' }}><span style={{ color: 'var(--color-fg-3)' }}>{t('returnsInputs.ttfund.period')}</span>{mono(`${draft.from} → ${draft.to}`)}</li>
                <li style={SUMMARY_ITEM}><span style={{ color: 'var(--color-fg-3)' }}>{t('returnsInputs.ttfund.shownAs')}</span>
                    <Pill tone="warning">{t('returnsInputs.ttfund.basis.owner_attestation')}</Pill></li>
                <li style={SUMMARY_ITEM}><span style={{ color: 'var(--color-fg-3)' }}>{t('returnsInputs.ttfund.note')}</span><span>{draft.note.trim()}</span></li>
            </ul>
        </div>}
    </ModalShell>;
}

/** SectionTitle plus an InfoTip beside the title (SectionTitle takes a string title, so
 *  the tip cannot go inside it), with the row's pill and quiet actions on the right. */
function RowHeading({ icon, title, why, right }: { icon: string; title: string; why: string; right?: React.ReactNode }) {
    const { t } = useTranslation('performance');
    return <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <SectionTitle icon={icon} title={title} style={{ marginBottom: 0 }} />
            <InfoTip label={t('returnsInputs.whyLabel')}>{why}</InfoTip>
        </div>
        <div style={{ ...ACTIONS, marginLeft: 'auto' }}>{right}</div>
    </div>;
}

// ─── Row 2: corrections to locked months ────────────────────────────────────────

function LockedRow({ state, onChanged, onNeedsAction }: {
    state: ReturnsInputsState | null; onChanged: () => void; onNeedsAction: (v: boolean) => void;
}) {
    const { t } = useTranslation('performance');
    // The corrections are stored CNY records (CNY by name): formatted as CNY in every view.
    const stored = useStoredCnyMoney();
    const ids = { reviewer: useId(), evidence: useId() };
    const [preview, setPreview] = useState<TwrRereviewPreview | null>(null);
    const [busy, setBusy] = useState(false);
    const [reviewer, setReviewer] = useState('');
    const [evidence, setEvidence] = useState('');
    const [confirming, setConfirming] = useState(false);
    const [result, setResult] = useState<{ kind: 'done' | 'applyFailed' | 'compareFailed'; reason?: string } | null>(null);
    const lockDate = state?.coverage?.frozen_end || preview?.frozen_end || '—';
    const waiting = state?.corrections ?? 0;
    const changes = preview?.available ? preview.changes ?? [] : [];
    // B5: values changed after the review need a look too, not only workbook corrections.
    const needsAction = waiting > 0 || !!state?.needs_review || !!(preview?.available && preview.needs_review);
    useEffect(() => { onNeedsAction(!!(preview?.available && preview.needs_review)); }, [preview, onNeedsAction]);

    const compare = useCallback(async () => {
        setBusy(true); setResult(null); setConfirming(false);
        try { setPreview(await api.getTwrRereview()); }
        catch (e) { setResult({ kind: 'compareFailed', reason: (e as Error).message }); }
        finally { setBusy(false); }
    }, []);
    // Compare by itself when corrections wait, or when the server couldn't count them (the
    // read-only preview then says why, e.g. the workbook isn't uploaded).
    const autoCompare = state != null && (state.corrections !== 0 || !!state.needs_review);
    useEffect(() => { if (autoCompare) void compare(); }, [autoCompare, waiting, compare]);

    async function apply() {
        setBusy(true); setResult(null);
        try { await api.applyTwrRereview(reviewer.trim(), evidence.trim()); setPreview(null); setResult({ kind: 'done' }); onChanged(); }
        catch (e) { setResult({ kind: 'applyFailed', reason: (e as Error).message }); }
        finally { setBusy(false); setConfirming(false); }
    }
    const cny = (value: number | null | undefined) => stored.str(value, { decimals: 2 });
    const cols: ColDef<TwrRereviewChange>[] = [
        { label: t('returnsInputs.locked.record'), render: c => <span title={c.flow_id} style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
            {mono(c.source)}<Pill tone="primary">{t(`returnsInputs.locked.change.${c.change}`)}</Pill></span> },
        { label: t('returnsInputs.locked.date'), mono: true, nowrap: true, key: 'event_date' },
        { label: t('returnsInputs.locked.now'), mono: true, nowrap: true, align: 'right', color: 'var(--color-fg-3)', render: c => cny(c.before_cny) },
        { label: t('returnsInputs.locked.inFile'), mono: true, nowrap: true, align: 'right', color: 'var(--color-fg-1)', render: c => cny(c.after_cny) },
    ];
    const compareAgain = <ChipBtn icon="refresh" disabled={busy} onClick={() => void compare()}>{t('returnsInputs.locked.compareAgain')}</ChipBtn>;
    const pill = needsAction
        ? <Pill tone="warning">{changes.length || waiting ? t('returnsInputs.locked.waitingPill', { count: changes.length || waiting }) : t('monthEnd.pill.needsYou')}</Pill>
        : null;   // nothing to approve: one quiet line (owner question 9)
    const filled = !!reviewer.trim() && !!evidence.trim();

    return <div style={ROW}>
        <RowHeading icon="lock_clock" title={t('returnsInputs.locked.title', { date: lockDate })}
            why={t('returnsInputs.locked.why', { date: lockDate })} right={<>{pill}{!needsAction && compareAgain}</>} />
        {/* B5: say why it needs a look even when the workbook can't be compared here. */}
        {state?.history_changed_since_review && !(preview?.available && preview.needs_review) &&
            <p className="uis-body" data-testid="values-changed" style={{ margin: 0 }}>{t('returnsInputs.locked.valuesChanged', { date: lockDate })}</p>}
        {preview && !preview.available
            ? <p className="uis-body" style={{ margin: 0, color: 'var(--color-fg-3)' }}>{t(`returnsInputs.locked.unavailable.${preview.reason}`, { defaultValue: preview.reason })}</p>
            : (state || preview) && <p className="uis-body" style={{ margin: 0 }}>  {/* unknown is not "matches" (B60) */}
                {changes.length
                    ? t('returnsInputs.locked.summary', { count: changes.length, amount: cny(preview?.net_change_cny) })
                    : needsAction && !preview ? t('returnsInputs.locked.comparing') : t('returnsInputs.locked.match')}
            </p>}
        {preview?.available && preview.needs_review && <>
            {changes.length > 0 && <div style={TABLE_BOX} data-testid="rereview-preview">
                <OpsTable cols={cols} rows={changes} density="dense" rowKey={c => c.flow_id} />
            </div>}
            {(preview.evidence_text_changes ?? 0) > 0 && <p style={MUTED_NOTE}><Icon name="notes" size={14} color="var(--color-fg-4)" />
                {t('returnsInputs.locked.textOnly', { count: preview.evidence_text_changes })}</p>}
            {preview.history_changed_since_review && <p style={MUTED_NOTE}><Icon name="history" size={14} color="var(--color-fg-4)" />
                {t('returnsInputs.locked.valuesChanged', { date: preview.frozen_end })}</p>}
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 12 }}>
                <div><FieldLabel htmlFor={ids.reviewer}>{t('returnsInputs.locked.reviewer')}</FieldLabel>
                    <FormInput id={ids.reviewer} maxLength={100} value={reviewer} onChange={setReviewer} /></div>
                <div><FieldLabel htmlFor={ids.evidence}>{t('returnsInputs.locked.evidence')}</FieldLabel>
                    <FormInput id={ids.evidence} maxLength={500} value={evidence} onChange={setEvidence} /></div>
            </div>
            <div style={ACTIONS}>
                <ActionBtn variant="primary" icon={busy ? 'progress_activity' : 'published_with_changes'} disabled={busy || !filled}
                    onClick={() => setConfirming(true)}>{t('returnsInputs.locked.apply')}</ActionBtn>
                {!filled && <span style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>{t('returnsInputs.locked.fillBoth')}</span>}
                <span style={{ marginLeft: 'auto' }}>{compareAgain}</span>
            </div>
        </>}
        {result?.kind === 'done' && <Notice>{t('returnsInputs.locked.done', { date: lockDate })}</Notice>}
        {(result?.kind === 'applyFailed' || result?.kind === 'compareFailed') && <Notice tone="danger" detail={result.reason} action={compareAgain}>
            {t(result.kind === 'applyFailed' ? 'returnsInputs.locked.applyFailed' : 'returnsInputs.locked.compareFailed')}
        </Notice>}
        {confirming && preview?.available && <ModalShell title={t('returnsInputs.locked.apply')}
            subtitle={t('returnsInputs.locked.modalSub', { date: preview.frozen_end })} closeLabel={t('returnsInputs.cancel')}
            onClose={() => setConfirming(false)}
            footer={<>
                <ChipBtn onClick={() => setConfirming(false)}>{t('returnsInputs.cancel')}</ChipBtn>
                <ActionBtn variant="primary" icon={busy ? 'progress_activity' : 'published_with_changes'} disabled={busy} onClick={() => void apply()}>
                    {t('returnsInputs.locked.replace')}
                </ActionBtn>
            </>}>
            <p className="uis-body" style={{ margin: 0 }}>{t('returnsInputs.locked.confirm', { date: preview.frozen_end })}</p>
            <ul style={SUMMARY_LIST}>
                <li style={{ ...SUMMARY_ITEM, borderTop: 'none' }}>{t('returnsInputs.locked.confirmCount', { count: changes.length, amount: cny(preview.net_change_cny) })}</li>
                <li style={SUMMARY_ITEM}>{t('returnsInputs.locked.confirmBy', { name: reviewer.trim(), reason: evidence.trim() })}</li>
                <li style={SUMMARY_ITEM}>{t('returnsInputs.locked.archived')}</li>
            </ul>
        </ModalShell>}
    </div>;
}

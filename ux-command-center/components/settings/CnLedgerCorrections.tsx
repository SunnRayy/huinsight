import React, { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from '../../src/services/api';
import type { CnLedgerChange, CnLedgerCorrection } from '../../src/services/api';
import { ActionBtn, Card, CardHeader, ChipBtn, Notice, OpsTable, Pill } from '../operations';
import type { ColDef } from '../operations';

const fmtNum = (v: number | null, digits: number) => v == null ? '—' : v.toLocaleString(undefined, { maximumFractionDigits: digits });

/** Data Sources: CN Funds ledger rows the workbook corrected (BACKLOG D1,
 *  docs/api-specs/cn-ledger-corrections.md). Shown only while there is something to archive; the
 *  archive needs an inline confirm (never a browser dialog). A row whose replacement the sync could
 *  not tell (B32, `needs_choice`) offers its candidates; it is archived only after the owner picks one. */
export const CnLedgerCorrections: React.FC = () => {
    const { t } = useTranslation('performance');
    const [items, setItems] = useState<CnLedgerCorrection[] | null>(null);
    const [loadError, setLoadError] = useState<string | null>(null);
    const [choices, setChoices] = useState<Record<number, number>>({});
    const [confirming, setConfirming] = useState(false);
    const [busy, setBusy] = useState(false);
    const [result, setResult] = useState<{ tone: 'success' | 'danger'; text: string } | null>(null);

    const load = useCallback(() => {
        api.getCnLedgerCorrections()
            .then(r => { setItems(r.items); setLoadError(null); })
            .catch(e => { setItems([]); setLoadError(e instanceof Error ? e.message : String(e)); });
    }, []);
    useEffect(load, [load]);

    // Hidden means "nothing to archive", so a failed check is said (B60).
    if (loadError && !result) return <div data-testid="cn-ledger-error" style={{ marginBottom: 24 }}>
        <Notice tone="danger" detail={loadError}>{t('cnLedger.loadError')}</Notice>
    </div>;
    if (!items || (items.length === 0 && !result)) return null;

    const needsChoice = (r: CnLedgerCorrection) => r.status === 'needs_choice';
    // A choice counts only while it is still one of the row's candidates.
    const chosen = (r: CnLedgerCorrection) => {
        const c = choices[r.transaction_id];
        return c != null && (r.candidates ?? []).some(x => x.transaction_id === c) ? c : undefined;
    };
    const toArchive = items.filter(r => !needsChoice(r) || chosen(r) != null);
    const waiting = items.length - toArchive.length;
    const archiveCount = toArchive.length;

    const archiveAll = async () => {
        setBusy(true);
        try {
            const ids = toArchive.map(i => i.transaction_id);
            const picked = toArchive.filter(needsChoice);
            const { archived } = picked.length
                ? await api.archiveCnLedgerCorrections(ids, Object.fromEntries(picked.map(r => [r.transaction_id, chosen(r)!])))
                : await api.archiveCnLedgerCorrections(ids);
            setResult({ tone: 'success', text: t('cnLedger.done', { count: archived }) });
            setConfirming(false);
            load();
        } catch (err) {
            setResult({ tone: 'danger', text: err instanceof Error ? err.message : String(err) });
        } finally {
            setBusy(false);
        }
    };

    const field = (name: string) => t(`cnLedger.field.${name}`, { defaultValue: name });
    const typeLabel = (type: string) => t(`cnLedger.type.${type}`, { defaultValue: type });
    // A note the owner extended reads as what was added (the part that explains the correction).
    const change = (c: CnLedgerChange) => {
        const before = String(c.before ?? ''), after = String(c.after ?? '');
        return before && after.startsWith(before) && after.length > before.length
            ? `+ ${after.slice(before.length).replace(/^[；;，,\s]+/, '')}`
            : `${c.before ?? '—'} → ${c.after ?? '—'}`;
    };
    const ellipsis: React.CSSProperties = { maxWidth: 460, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' };

    const picker = (r: CnLedgerCorrection) => {
        const candidates = r.candidates ?? [];
        return <span data-testid={`cn-ledger-choice-${r.transaction_id}`} style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
            <span>
                <span style={{ color: 'var(--color-warning)', fontWeight: 600 }}>{t('cnLedger.choose')}</span>
                {r.reason && <span style={{ color: 'var(--color-fg-3)' }}> · {t(`cnLedger.reason.${r.reason}`, { defaultValue: r.reason })}</span>}
            </span>
            {candidates.length === 0
                ? <span style={{ color: 'var(--color-fg-3)' }}>{t('cnLedger.noCandidates')}</span>
                : <span role="radiogroup" aria-label={t('cnLedger.choose')} style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                    {candidates.map(c => {
                        const diff = c.changed.map(x => `${field(x.field)}: ${change(x)}`).join('; ');
                        return <label key={c.transaction_id} data-testid={`cn-ledger-candidate-${c.transaction_id}`} title={diff}
                            style={{ display: 'flex', alignItems: 'center', gap: 6, cursor: 'pointer', ...ellipsis }}>
                            <input type="radio" name={`cn-ledger-choice-${r.transaction_id}`} value={c.transaction_id}
                                checked={chosen(r) === c.transaction_id} disabled={busy}
                                onChange={() => { setResult(null); setChoices(prev => ({ ...prev, [r.transaction_id]: c.transaction_id })); }}
                                style={{ accentColor: 'var(--color-primary)', margin: 0 }} />
                            <span className="uis-mono">{c.transaction_date}</span>
                            <span>{typeLabel(c.transaction_type)}</span>
                            <span className="uis-mono">{fmtNum(c.quantity, 4)} · {fmtNum(c.amount, 2)}</span>
                            {c.account && <span style={{ color: 'var(--color-fg-3)' }}>{c.account}</span>}
                            {diff && <span style={{ color: 'var(--color-fg-3)', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                                {t('cnLedger.differs')} {diff}</span>}
                        </label>;
                    })}
                </span>}
        </span>;
    };

    const cols: ColDef<CnLedgerCorrection>[] = [
        { label: t('cnLedger.col.date'), key: 'transaction_date', mono: true, nowrap: true },
        { label: t('cnLedger.col.fund'), render: r => <span>{r.fund_name ?? ''} <span className="uis-mono" style={{ color: 'var(--color-fg-3)' }}>{r.fund_code}</span></span> },
        { label: t('cnLedger.col.type'), render: r => typeLabel(r.transaction_type), nowrap: true },
        { label: t('cnLedger.col.units'), align: 'right', mono: true, render: r => fmtNum(r.quantity, 4) },
        { label: t('cnLedger.col.changed'), render: r => needsChoice(r) ? picker(r) : <span style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
            {r.changed.map(c => <span key={c.field} title={`${c.before ?? '—'} → ${c.after ?? '—'}`} style={ellipsis}>
                <span style={{ color: 'var(--color-fg-3)' }}>{field(c.field)}: </span>
                <span className={c.field === 'memo' ? undefined : 'uis-mono'}>{change(c)}</span>
            </span>)}
        </span> },
    ];
    const count = items.length;
    const anyUnclear = items.some(needsChoice);

    return <section data-testid="cn-ledger-corrections" style={{ marginBottom: 24 }}>
        <Card padding={0}>
            <CardHeader icon="edit_note" title={t('cnLedger.title')} sub={t('cnLedger.sub', { count })}
                right={count > 0 ? <Pill tone="warning">{t('monthEnd.pill.needsYou')}</Pill> : undefined} />
            {loadError && <div data-testid="cn-ledger-error" style={{ padding: '12px 20px' }}>
                <Notice tone="danger" detail={loadError}>{t('cnLedger.loadError')}</Notice>
            </div>}
            {count > 0 && <>
                <p className="uis-body" style={{ margin: 0, padding: '12px 20px', color: 'var(--color-fg-2)' }}>
                    {t('cnLedger.why')}{anyUnclear && <> {t('cnLedger.whyChoose')}</>}</p>
                <OpsTable cols={cols} rows={items} density="dense" rowKey={r => r.transaction_id}
                    rowTestId={r => `cn-ledger-row-${r.transaction_id}`} />
                <div style={{ padding: '12px 20px 16px', display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                    {!confirming
                        ? <>
                            <ActionBtn variant="primary" icon="inventory_2" disabled={archiveCount === 0}
                                onClick={() => { setResult(null); setConfirming(true); }}>
                                {t('cnLedger.archive', { count: archiveCount })}</ActionBtn>
                            {waiting > 0 && <span className="uis-body" data-testid="cn-ledger-waiting" style={{ color: 'var(--color-fg-3)' }}>
                                {t('cnLedger.waiting', { count: waiting })}</span>}
                        </>
                        : <div style={{ flex: 1 }} data-testid="cn-ledger-confirm">
                            <Notice tone="warning" action={<span style={{ display: 'inline-flex', gap: 8 }}>
                                <ActionBtn variant="primary" danger disabled={busy} onClick={archiveAll}>{t('cnLedger.confirmButton', { count: archiveCount })}</ActionBtn>
                                <ChipBtn onClick={() => setConfirming(false)} disabled={busy}>{t('cnLedger.cancel')}</ChipBtn>
                            </span>}>{t('cnLedger.confirm', { count: archiveCount })}</Notice>
                        </div>}
                </div>
            </>}
            {result && <div style={{ padding: count > 0 ? '0 20px 16px' : '12px 20px 16px' }}><Notice tone={result.tone}>{result.text}</Notice></div>}
        </Card>
    </section>;
};

/** Pure typedNumber validation helper for Gold & RSU web ledger entries (Phase 1D). */
import { typedNumber } from '../valuation/typedNumber';
import type { LedgerSourceSystem, WebLedgerEntryPayload, WebLedgerTxType } from './lightLedgerTypes';

type Translate = (key: string, opts?: Record<string, unknown>) => string;

export interface GoldRsuFormInput {
  sourceSystem: LedgerSourceSystem;
  isGold: boolean;
  currency: 'CNY' | 'USD';
  assetId: string;
  txDate: string;
  txType: WebLedgerTxType;
  qtyText: string;
  priceText: string;
  grossText: string;
  feeText: string;
  account: string;
  taxSharesText: string;
  bankReceiptText: string;
  memo: string;
}

export function validateGoldRsuEntry(
  input: GoldRsuFormInput,
  t: Translate,
): { error: string } | { payload: WebLedgerEntryPayload } {
  const { sourceSystem, isGold, currency, txType } = input;
  const isInterest = isGold && txType === 'interest';
  const targetAsset = isGold ? 'ALTS_Paper_Gold' : input.assetId.trim();

  if (!targetAsset) return { error: t('lightLedger.entries.errAssetRequired') };
  if (!input.txDate.trim()) return { error: t('lightLedger.entries.errDateRequired') };

  const qty = typedNumber(input.qtyText);
  if (typeof qty === 'string') {
    return { error: t('lightLedger.entries.errInvalidNumber', { value: qty, field: t('lightLedger.entries.colQty') }) };
  }
  if (qty === null || qty <= 0) return { error: t('lightLedger.entries.errQtyPositive') };

  const price = isInterest ? 0 : typedNumber(input.priceText);
  const gross = isInterest ? 0 : typedNumber(input.grossText);
  const fee = isInterest ? 0 : (typedNumber(input.feeText) ?? 0);

  if (typeof price === 'string') {
    return { error: t('lightLedger.entries.errInvalidNumber', { value: price, field: t('lightLedger.entries.colPrice') }) };
  }
  if (typeof gross === 'string') {
    return { error: t('lightLedger.entries.errInvalidNumber', { value: gross, field: t('lightLedger.entries.colGross') }) };
  }
  if (typeof fee === 'string') {
    return { error: t('lightLedger.entries.errInvalidNumber', { value: fee, field: t('lightLedger.entries.fieldFee', { currency }) }) };
  }
  if (!isInterest && (price === null || price <= 0)) return { error: t('lightLedger.entries.errPricePositive') };
  if (!isInterest && (gross === null || gross <= 0)) return { error: t('lightLedger.entries.errGrossPositive') };
  if (fee < 0) return { error: t('lightLedger.entries.errFeeNegative') };

  const taxShares = !isGold && txType === 'vest' ? typedNumber(input.taxSharesText) : null;
  if (typeof taxShares === 'string') {
    return { error: t('lightLedger.entries.errInvalidNumber', { value: taxShares, field: t('lightLedger.entries.fieldTaxShares') }) };
  }
  const bankReceipt = !isGold && txType === 'sell' ? typedNumber(input.bankReceiptText) : null;
  if (typeof bankReceipt === 'string') {
    return { error: t('lightLedger.entries.errInvalidNumber', { value: bankReceipt, field: t('lightLedger.entries.fieldBankReceipt') }) };
  }

  return {
    payload: {
      source_system: sourceSystem,
      asset_id: targetAsset,
      transaction_date: input.txDate.trim(),
      transaction_type: txType,
      quantity: qty,
      unit_price: price,
      gross_amount: gross,
      commission_fee: fee,
      currency,
      account: isGold ? (input.account.trim() || null) : null,
      tax_withheld_shares: taxShares,
      bank_receipt: bankReceipt,
      memo: input.memo.trim() || null,
    },
  };
}

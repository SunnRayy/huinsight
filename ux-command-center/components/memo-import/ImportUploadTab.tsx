/** Phase 3B (P17): Markdown Memo multi-file upload / drag-and-drop & paste tab. */
import React, { useId, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { MemoParseFileInput } from '../../src/services/api/memoImport';
import { ActionBtn, ChipBtn, FieldLabel, FormInput, FormTextarea, Icon, Notice, Pill } from '../operations';
import { MAX_MEMO_FILES, MAX_MEMO_FILE_BYTES, MAX_MEMO_TOTAL_BYTES } from './memoImportTypes';

export interface ImportUploadTabProps {
  llmOff: boolean;
  parsing: boolean;
  onParse: (files: MemoParseFileInput[], archiveMemos: boolean) => Promise<void>;
  onSwitchToQueueTab: () => void;
}

const DROPZONE_BASE: React.CSSProperties = {
  borderRadius: 10,
  padding: '18px 16px',
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  justifyContent: 'center',
  gap: 8,
  textAlign: 'center',
  transition: 'border-color 120ms ease, background 120ms ease',
};

const FILE_CHIP_STYLE: React.CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  gap: 6,
  padding: '4px 10px',
  borderRadius: 6,
  border: '1px solid var(--color-border)',
  background: 'var(--color-card)',
  fontSize: 12,
  color: 'var(--color-fg-1)',
};

function byteLengthUtf8(text: string): number {
  return new TextEncoder().encode(text).length;
}

async function readFileUtf8(file: File): Promise<string> {
  if (typeof file.text === 'function') {
    return file.text();
  }
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(typeof reader.result === 'string' ? reader.result : '');
    reader.onerror = () => reject(new Error('File read error'));
    reader.readAsText(file);
  });
}

export const ImportUploadTab: React.FC<ImportUploadTabProps> = ({
  llmOff,
  parsing,
  onParse,
  onSwitchToQueueTab,
}) => {
  const { t } = useTranslation('aiAdvisor');
  const fileInputId = useId();
  const pasteFilenameId = useId();
  const pasteContentId = useId();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [stagedFiles, setStagedFiles] = useState<MemoParseFileInput[]>([]);
  const [pastedFilename, setPastedFilename] = useState('');
  const [pastedContent, setPastedContent] = useState('');
  const [archiveMemos, setArchiveMemos] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  const ingestBrowserFiles = async (fileList: FileList | File[]) => {
    setLocalError(null);
    const incoming = Array.from(fileList);
    if (incoming.length === 0) return;

    if (stagedFiles.length + incoming.length > MAX_MEMO_FILES) {
      setLocalError(t('memoImport.upload.validationTooManyFiles', { max: MAX_MEMO_FILES }));
      return;
    }

    const readEntries: MemoParseFileInput[] = [];
    for (const f of incoming) {
      const text = await readFileUtf8(f);
      const bytes = byteLengthUtf8(text);
      if (!text.trim()) {
        setLocalError(t('memoImport.upload.validationEmptyFile', { name: f.name }));
        return;
      }
      if (bytes > MAX_MEMO_FILE_BYTES) {
        setLocalError(t('memoImport.upload.validationFileTooLarge', { name: f.name }));
        return;
      }
      readEntries.push({ filename: f.name, content: text });
    }

    const merged = [...stagedFiles];
    for (const entry of readEntries) {
      const idx = merged.findIndex((m) => m.filename === entry.filename);
      if (idx >= 0) merged[idx] = entry;
      else merged.push(entry);
    }

    const totalBytes = merged.reduce((sum, item) => sum + byteLengthUtf8(item.content), 0);
    if (totalBytes > MAX_MEMO_TOTAL_BYTES) {
      setLocalError(t('memoImport.upload.validationTotalTooLarge'));
      return;
    }
    setStagedFiles(merged);
  };

  const removeStagedFile = (filename: string) => {
    setStagedFiles((prev) => prev.filter((f) => f.filename !== filename));
    setLocalError(null);
  };

  const buildPayloadFiles = (): MemoParseFileInput[] | null => {
    const out = [...stagedFiles];
    const trimmedPaste = pastedContent.trim();
    if (trimmedPaste) {
      const name = pastedFilename.trim() || 'pasted-memo.md';
      const normalizedName = name.endsWith('.md') || name.endsWith('.markdown') ? name : `${name}.md`;
      const pasteBytes = byteLengthUtf8(trimmedPaste);
      if (pasteBytes > MAX_MEMO_FILE_BYTES) {
        setLocalError(t('memoImport.upload.validationFileTooLarge', { name: normalizedName }));
        return null;
      }
      if (out.length + 1 > MAX_MEMO_FILES) {
        setLocalError(t('memoImport.upload.validationTooManyFiles', { max: MAX_MEMO_FILES }));
        return null;
      }
      out.push({ filename: normalizedName, content: trimmedPaste });
    }
    const totalBytes = out.reduce((sum, item) => sum + byteLengthUtf8(item.content), 0);
    if (totalBytes > MAX_MEMO_TOTAL_BYTES) {
      setLocalError(t('memoImport.upload.validationTotalTooLarge'));
      return null;
    }
    return out;
  };

  const hasInput = stagedFiles.length > 0 || Boolean(pastedContent.trim());

  const handleSubmit = async () => {
    if (llmOff || parsing || !hasInput) return;
    setLocalError(null);
    const files = buildPayloadFiles();
    if (!files || files.length === 0) return;
    await onParse(files, archiveMemos);
  };

  return (
    <div data-testid="memo-import-upload-tab" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      {llmOff && (
        <div data-testid="memo-import-llm-off-warning">
          <Notice
            tone="warning"
            action={
              <ChipBtn data-testid="switch-to-json-tab-btn" onClick={onSwitchToQueueTab}>
                {t('memoImport.upload.switchToJsonCta')}
              </ChipBtn>
            }
          >
            {t('memoImport.upload.llmKeyMissingNotice')}
          </Notice>
        </div>
      )}

      {localError && <Notice tone="danger">{localError}</Notice>}

      <div
        data-testid="memo-upload-dropzone"
        onDragOver={(e) => {
          e.preventDefault();
          setDragActive(true);
        }}
        onDragLeave={() => setDragActive(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragActive(false);
          void ingestBrowserFiles(e.dataTransfer.files);
        }}
        style={{
          ...DROPZONE_BASE,
          border: dragActive ? '1.5px dashed var(--color-primary)' : '1.5px dashed var(--color-border)',
          background: dragActive ? 'var(--fill-primary-soft)' : 'var(--color-bg)',
        }}
      >
        <Icon name="upload_file" size={24} color="var(--color-primary)" />
        <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--color-fg-1)' }}>
          {t('memoImport.upload.dropTitle')}
        </div>
        <div style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>
          {t('memoImport.upload.dropHint')}
        </div>
        <input
          ref={fileInputRef}
          id={fileInputId}
          data-testid="memo-file-input"
          type="file"
          accept=".md,.markdown,text/markdown,text/plain"
          multiple
          onChange={(e) => {
            if (e.target.files) {
              void ingestBrowserFiles(e.target.files);
              e.target.value = '';
            }
          }}
          style={{ display: 'none' }}
        />
        <ChipBtn onClick={() => fileInputRef.current?.click()} disabled={parsing}>
          {t('memoImport.upload.browseFiles')}
        </ChipBtn>
      </div>

      {stagedFiles.length > 0 && (
        <div data-testid="staged-memo-files" style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
          {stagedFiles.map((f) => {
            const kb = Math.max(1, Math.round(byteLengthUtf8(f.content) / 1024));
            return (
              <span key={f.filename} style={FILE_CHIP_STYLE}>
                <Icon name="description" size={14} color="var(--color-primary)" />
                <span>{f.filename}</span>
                <Pill tone="neutral">{t('memoImport.upload.fileSizeKb', { kb })}</Pill>
                <button
                  type="button"
                  aria-label={t('memoImport.upload.removeFileAria', { name: f.filename })}
                  onClick={() => removeStagedFile(f.filename)}
                  disabled={parsing}
                  style={{
                    border: 'none',
                    background: 'transparent',
                    cursor: 'pointer',
                    color: 'var(--color-fg-3)',
                    padding: 0,
                    display: 'inline-flex',
                  }}
                >
                  <Icon name="close" size={14} />
                </button>
              </span>
            );
          })}
        </div>
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        <div style={{ maxWidth: 320 }}>
          <FieldLabel htmlFor={pasteFilenameId}>{t('memoImport.upload.pasteFilenameLabel')}</FieldLabel>
          <FormInput
            id={pasteFilenameId}
            value={pastedFilename}
            onChange={setPastedFilename}
            placeholder={t('memoImport.upload.pasteFilenamePlaceholder')}
            disabled={parsing}
          />
        </div>
        <div>
          <FieldLabel htmlFor={pasteContentId}>{t('memoImport.upload.pasteLabel')}</FieldLabel>
          <FormTextarea
            id={pasteContentId}
            rows={5}
            value={pastedContent}
            onChange={setPastedContent}
            placeholder={t('memoImport.upload.pastePlaceholder')}
          />
        </div>
      </div>

      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
        <label style={{ display: 'inline-flex', alignItems: 'center', gap: 8, fontSize: 12, color: 'var(--color-fg-2)', cursor: 'pointer' }}>
          <input
            type="checkbox"
            data-testid="archive-memos-checkbox"
            checked={archiveMemos}
            onChange={(e) => setArchiveMemos(e.target.checked)}
            disabled={parsing}
          />
          <span title={t('memoImport.upload.archiveHint')}>{t('memoImport.upload.archiveCheckbox')}</span>
        </label>

        <ChipBtn
          type="button"
          primary
          data-testid="memo-parse-submit-btn"
          icon="auto_awesome"
          onClick={() => void handleSubmit()}
          disabled={llmOff || parsing || !hasInput}
          title={llmOff ? t('llmKey.disabledTooltip') : undefined}
        >
          {parsing ? t('memoImport.upload.parsing') : t('memoImport.upload.parseCta')}
        </ChipBtn>
      </div>
    </div>
  );
};

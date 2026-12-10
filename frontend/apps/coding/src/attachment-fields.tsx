import { useRef } from "react";
import { Plus } from "lucide-react";
import type { Attachment } from "./models";
import type { useAttachmentUpload } from "./coding-api";

export function AttachmentList({
  attachments,
  disabled,
  remove,
}: {
  attachments: Attachment[];
  disabled: boolean;
  remove: (index: number) => void;
}) {
  if (!attachments.length) return null;
  return (
    <ul>
      {attachments.map((file, index) => (
        <li key={index}>
          <span>{file.filename}</span>
          <button
            type="button"
            disabled={disabled}
            onClick={() => remove(index)}
          >
            Remove {file.filename}
          </button>
        </li>
      ))}
    </ul>
  );
}

export function AttachmentPicker({
  disabled,
  compact = false,
  upload,
}: {
  disabled: boolean;
  compact?: boolean;
  upload: ReturnType<typeof useAttachmentUpload>;
}) {
  const picker = useRef<HTMLInputElement>(null);
  const locked = disabled || upload.isPending;
  return (
    <div className="coding-attachment-picker">
      <button
        type="button"
        disabled={locked}
        aria-label={
          compact
            ? upload.isPending
              ? "Uploading file"
              : "Attach file"
            : undefined
        }
        title="Attach file"
        onClick={() => picker.current?.click()}
      >
        {upload.isPending ? (
          "Uploading…"
        ) : compact ? (
          <Plus size={16} aria-hidden="true" />
        ) : (
          "Attach file"
        )}
      </button>
      <input
        ref={picker}
        type="file"
        aria-label="Attach file"
        hidden
        disabled={locked}
        onChange={(event) => {
          const file = event.currentTarget.files?.[0];
          if (file) upload.mutate(file);
          event.currentTarget.value = "";
        }}
      />
    </div>
  );
}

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
  upload,
}: {
  disabled: boolean;
  upload: ReturnType<typeof useAttachmentUpload>;
}) {
  return (
    <label>
      Attach file
      <input
        type="file"
        disabled={disabled || upload.isPending}
        onChange={(event) => {
          const file = event.currentTarget.files?.[0];
          if (file) upload.mutate(file);
          event.currentTarget.value = "";
        }}
      />
    </label>
  );
}

import { CopyValue, useConnection } from "@wingman/ui";
import type { Attachment } from "./models";

export function Attachments({ items }: { items: Attachment[] }) {
  const { meta } = useConnection();
  return (
    <ul className="task-attachments">
      {items.map((file, index) => (
        <li key={`${index}:${file.hash}`}>
          {meta?.public_web_bases.file_store ? (
            <a
              target="_blank"
              rel="noreferrer"
              href={`${meta.public_web_bases.file_store.replace(/\/$/, "")}/files/${file.hash}?filename=${encodeURIComponent(file.filename)}`}
            >
              {file.filename}
            </a>
          ) : (
            <span>{file.filename}</span>
          )}
          <CopyValue value={file.hash} />
        </li>
      ))}
    </ul>
  );
}

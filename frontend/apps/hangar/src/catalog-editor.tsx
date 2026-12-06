import { useState } from "react";
import { ApiError, Dialog, ErrorNotice } from "@wingman/ui";
import { useCommand } from "./command";
import { CommandNotice } from "./command-notice";
import { CatalogFields } from "./catalog-fields";
import {
  definitionFields,
  definitionChanges,
  draftFrom,
  useDefinition,
  type CatalogRecord,
  type Collection,
} from "./catalog-model";

export type CatalogAction =
  | { mode: "add" }
  | { mode: "clone" | "edit" | "remove"; source: CatalogRecord };

export function CatalogEditor({
  collection,
  action,
  close,
  changed,
}: {
  collection: Collection;
  action: CatalogAction;
  close: () => void;
  changed: (record: { id: string }) => void;
}) {
  const initial = "source" in action ? action.source : undefined;
  const current = useDefinition(collection, initial?.id);
  const source = current.data?.data || initial;
  const [draft, setDraft] = useState(() =>
    draftFrom(initial, action.mode === "clone"),
  );
  const [baseline] = useState(() => draftFrom(initial));
  const changes = definitionChanges(collection, draft, baseline);
  const command = useCommand<{ id: string }>();
  const locked = command.busy || command.uncertain;
  const removing = action.mode === "remove";
  const conflict =
    command.error instanceof ApiError && command.error.status === 412;
  const label = collection === "groups" ? "group" : "harness profile";
  const title = `${{ add: "Add", clone: "Clone", edit: "Edit", remove: "Remove" }[action.mode]} ${label}`;

  async function submit() {
    if (action.mode !== "add" && (!source || !current.data?.etag)) return;
    const fields = definitionFields(collection, draft);
    const base = { actor: { kind: "commander" } };
    const outcome = await command.execute({
      method: action.mode === "edit" ? "PATCH" : removing ? "DELETE" : "POST",
      path:
        collection +
        (source
          ? `/${source.id}${action.mode === "clone" ? "/clones" : ""}`
          : ""),
      etag:
        action.mode === "edit" || removing ? current.data!.etag! : undefined,
      body: {
        ...base,
        ...(action.mode === "add"
          ? { definition: fields }
          : action.mode === "clone"
            ? { source_revision: source!.revision, overrides: fields }
            : action.mode === "edit"
              ? { changes }
              : {}),
      },
    });
    if ("data" in outcome) {
      changed(outcome.data);
      close();
    }
  }

  return (
    <Dialog
      title={title}
      close={() => {
        if (!locked) close();
      }}
    >
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        {source && (
          <p>
            {source.name} ·{" "}
            {source.origin === "built_in" ? "Built-in" : "Custom"} · Revision{" "}
            {source.revision}
          </p>
        )}
        {removing ? (
          <p>
            Retire this custom definition? Historical bindings remain available.
            Live instances can prevent removal.
          </p>
        ) : (
          <>
            <CatalogFields
              collection={collection}
              draft={draft}
              setDraft={setDraft}
              disabled={locked}
            />
            {action.mode === "edit" && (
              <p className="muted">
                Changes apply to future bindings. Existing instances keep their
                bound revisions.
              </p>
            )}
          </>
        )}
        <ErrorNotice error={current.error} retry={() => current.refetch()} />
        <CommandNotice error={command.error} />
        <div className="dialog-actions">
          <button type="button" disabled={locked} onClick={close}>
            Cancel
          </button>
          {conflict && (
            <button
              type="button"
              disabled={current.isFetching}
              onClick={() => current.refetch()}
            >
              Refresh definition
            </button>
          )}
          <button
            type="submit"
            className={removing ? "danger" : "primary"}
            disabled={
              command.busy ||
              (action.mode !== "add" && !current.data) ||
              (!removing && !draft.compatible_template_ids.length) ||
              (action.mode === "edit" && !Object.keys(changes).length)
            }
          >
            {command.uncertain
              ? "Retry same command"
              : removing
                ? "Remove definition"
                : "Save definition"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

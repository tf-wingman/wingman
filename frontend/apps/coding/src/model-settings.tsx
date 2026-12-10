import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, Dialog, ErrorNotice, useConnection } from "@wingman/ui";
import { commandKey, isRejected } from "./coding-api";
import { type Instance, provider, words } from "./models";

export type Selection = { model: string; effort: string };
type Model = { model: string; efforts: string[] };
type Tool = { connector: string; models: Model[] };

export function useTools(node?: string) {
  const { api } = useConnection();
  return useQuery({
    queryKey: [api.base, "coding-tools", node],
    queryFn: ({ signal }) =>
      api.get<Tool[]>(
        `coding-tools?node_id=${encodeURIComponent(node!)}`,
        signal,
      ),
    enabled: !!node,
    retry: false,
  });
}

export function modelName(id: string) {
  return (id.split("/").at(-1) ?? id)
    .replaceAll("-", " ")
    .replace(/^gpt\s+/i, "GPT-")
    .replace(/\b[a-z]/g, (letter) => letter.toUpperCase());
}

export function ModelFields({
  models,
  initial,
  value,
  onChange,
}: {
  models: Model[];
  initial: Selection;
  value: Selection;
  onChange: (value: Selection) => void;
}) {
  const [filter, setFilter] = useState("");
  const list = useRef<HTMLSelectElement>(null);
  const known = new Map(models.map(({ model, efforts }) => [model, efforts]));
  known.set(initial.model, [
    ...new Set([...(known.get(initial.model) ?? []), initial.effort]),
  ]);
  const efforts = known.get(value.model) ?? [];
  return (
    <div className="coding-model-fields">
      <label className="coding-model-search">
        Search models
        <input
          type="search"
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "ArrowDown") {
              event.preventDefault();
              list.current?.focus();
            }
          }}
        />
      </label>
      <label>
        Model
        <select
          ref={list}
          value={value.model}
          onChange={(event) => {
            const model = event.target.value;
            const next = known.get(model) ?? [];
            const effort = next.includes(value.effort)
              ? value.effort
              : (next.find((item) => item === "default" || item === "medium") ??
                next[0]);
            if (effort) onChange({ model, effort });
          }}
        >
          {[...known]
            .filter(
              ([model]) =>
                model === value.model ||
                `${model} ${modelName(model)}`
                  .toLowerCase()
                  .includes(filter.trim().toLowerCase()),
            )
            .map(([model, options]) => (
              <option
                key={model}
                value={model}
                title={model}
                disabled={!options.length}
              >
                {modelName(model)}
              </option>
            ))}
        </select>
      </label>
      <label>
        Reasoning
        <select
          value={value.effort}
          onChange={(event) =>
            onChange({ ...value, effort: event.target.value })
          }
        >
          {efforts.map((effort) => (
            <option key={effort} value={effort}>
              {words(effort)}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}

type SettingsCommand = { selection: Selection; etag: string; key: string };

export function ThreadSettings({
  instance,
  disabled,
  focusEditor,
}: {
  instance: Instance;
  disabled: boolean;
  focusEditor: () => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        className="coding-model-button"
        type="button"
        disabled={disabled}
        onClick={() => setOpen(true)}
      >
        {provider(instance.connector)}{" "}
        <span title={instance.model}>
          · {modelName(instance.model)} · {words(instance.effort || "default")}
        </span>
      </button>
      {open &&
        createPortal(
          <SettingsDialog
            instance={instance}
            available={!disabled}
            close={() => setOpen(false)}
            saved={() => {
              setOpen(false);
              requestAnimationFrame(focusEditor);
            }}
          />,
          document.querySelector(".coding-app") ?? document.body,
        )}
    </>
  );
}

function SettingsDialog({
  instance,
  available,
  close,
  saved,
}: {
  instance: Instance;
  available: boolean;
  close: () => void;
  saved: () => void;
}) {
  const { api } = useConnection();
  const cache = useQueryClient();
  const path = `instances/${instance.id}`;
  const tools = useTools(instance.node.id);
  const version = useQuery({
    queryKey: [api.base, path, "settings-version"],
    queryFn: ({ signal }) => api.request<Instance>(path, { signal }),
    staleTime: 0,
    refetchOnMount: "always",
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const current = version.data?.data;
  const [choice, setChoice] = useState<Selection>();
  const [pending, setPending] = useState<SettingsCommand>();
  const save = useMutation({
    mutationFn: ({ selection, etag, key }: SettingsCommand) =>
      api.request<Instance>(`${path}/settings`, {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": key,
          "If-Match": etag,
        },
        body: JSON.stringify({ actor: { kind: "commander" }, ...selection }),
      }),
    onSuccess: ({ data }) => {
      cache.setQueryData([api.base, path], data);
      void cache.invalidateQueries({ queryKey: [api.base, path] });
      saved();
    },
    onError: (error) => {
      if (isRejected(error)) {
        setPending(undefined);
        if (error instanceof ApiError && error.status === 412) {
          setChoice(undefined);
          void version.refetch();
        }
      }
    },
  });
  const value = choice ?? current;
  const models =
    tools.data?.find(({ connector }) => connector === instance.connector)
      ?.models ?? [];
  const changed =
    value?.model !== current?.model || value?.effort !== current?.effort;
  return (
    <Dialog
      title="Model settings"
      close={() => {
        if (!save.isPending) close();
      }}
    >
      <form
        className="coding-new-thread"
        onSubmit={(event) => {
          event.preventDefault();
          event.stopPropagation();
          if (save.isPending) return;
          if (pending) {
            save.mutate(pending);
            return;
          }
          if (
            !available ||
            !changed ||
            !value ||
            !version.data?.etag ||
            version.isFetching
          )
            return;
          const command = {
            selection: { model: value.model, effort: value.effort },
            etag: version.data.etag,
            key: commandKey(),
          };
          setPending(command);
          save.mutate(command);
        }}
      >
        <p className="coding-note">
          {provider(instance.connector)} ·{" "}
          {instance.node.label ?? instance.node.id}
        </p>
        {current && value && (
          <fieldset disabled={!!pending || !available}>
            <ModelFields
              initial={current}
              models={models}
              value={value}
              onChange={setChoice}
            />
          </fieldset>
        )}
        <ErrorNotice error={version.error} retry={() => version.refetch()} />
        <ErrorNotice error={tools.error} retry={() => tools.refetch()} />
        {save.error && <p role="alert">{save.error.message}</p>}
        {!available && (
          <p role="status">Settings are available when the thread is idle.</p>
        )}
        <div className="dialog-actions">
          <button type="button" onClick={close} disabled={save.isPending}>
            Close
          </button>
          <button
            type="submit"
            className="primary"
            disabled={
              save.isPending ||
              (!pending &&
                (!changed ||
                  !available ||
                  !version.data?.etag ||
                  version.isFetching))
            }
          >
            {save.isPending
              ? "Saving…"
              : pending
                ? "Retry settings"
                : "Save settings"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

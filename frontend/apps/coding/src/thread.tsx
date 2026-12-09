import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, ErrorNotice, useConnection } from "@wingman/ui";
import {
  isRejected,
  post,
  turnInProgress,
  upload,
  useFileStore,
  useStoredSubmission,
} from "./coding-api";
import { useLiveCoding } from "./live";
import {
  type Attachment,
  type CodingState,
  type Instance,
  type TurnReceipt,
  words,
} from "./models";
import { Transcript } from "./transcript";
import { TurnControls } from "./turn-controls";

type Draft = { text: string; attachments: Attachment[] };
type Submission = { key: string; draft: Draft };
const emptyDraft: Draft = { text: "", attachments: [] };

export function Thread({ instance }: { instance: Instance }) {
  const { api, meta } = useConnection();
  const id = instance.id;
  const conversation = instance.conversation_id;
  const turnPath = `instances/${id}/turns`;
  const codingPath = `instances/${id}/coding`;
  const codingKey = [api.base, codingPath];
  const storageKey = `wingman-coding-pending:${api.base}/${id}`;
  const [submission, saveSubmission] =
    useStoredSubmission<Submission>(storageKey);
  const [draft, setDraft] = useState<Draft>(
    () => submission?.draft ?? emptyDraft,
  );
  const [sendError, setSendError] = useState<string | null>(null);
  const cache = useQueryClient();
  const files = useFileStore();
  const live = useLiveCoding(
    instance.ended_at ? null : api.url(`instances/${id}/events`),
    id,
  );
  const coding = useQuery({
    queryKey: codingKey,
    queryFn: ({ signal }) => api.get<CodingState>(codingPath, signal),
    refetchInterval: (query) =>
      instance.ended_at || live.snapshot
        ? false
        : turnInProgress(query.state.data?.turn?.state) ||
            instance.status === "provisioning"
          ? 1200
          : 5000,
  });
  const state = live.snapshot ?? coding.data;
  const turn = state?.turn;
  const turnRequest = turn?.request_id;
  const turnOutput = turn?.output_entry_id;
  const turnState = turn?.state;
  const decisionEntries = state?.requests
    ?.map(
      ({ question_entry_id, answer_entry_id }) =>
        `${question_entry_id}/${answer_entry_id ?? ""}`,
    )
    .join(":");
  useEffect(() => {
    if (!conversation) return;
    void cache.invalidateQueries({
      predicate: ({ queryKey }) =>
        queryKey[0] === api.base &&
        typeof queryKey[1] === "string" &&
        queryKey[1].startsWith(`conversations/${conversation}/entries?`) &&
        !new URLSearchParams(queryKey[1].split("?", 2)[1]).has("cursor"),
    });
    void cache.invalidateQueries({
      queryKey: [api.base, `instances/${id}`],
      exact: true,
    });
  }, [
    api.base,
    cache,
    conversation,
    id,
    turnRequest,
    turnOutput,
    turnState,
    decisionEntries,
  ]);

  function checkReceipt(receipt: TurnReceipt, request: Submission) {
    if (receipt.request_id !== request.key || receipt.instance_id !== id) {
      throw new Error("Hangar returned a receipt for a different turn.");
    }
    return receipt;
  }

  const send = useMutation({
    mutationFn: async ({
      request,
      recover,
    }: {
      request: Submission;
      recover: boolean;
    }) => {
      const lookup = () => api.get<TurnReceipt>(`${turnPath}/${request.key}`);
      if (recover) {
        try {
          return checkReceipt(await lookup(), request);
        } catch (error) {
          if (!(error instanceof ApiError && error.status === 404)) throw error;
        }
      }
      try {
        return checkReceipt(
          (await post<TurnReceipt>(api, turnPath, request.key, request.draft))
            .data,
          request,
        );
      } catch (error) {
        if (error instanceof Error && isRejected(error)) throw error;
        try {
          return checkReceipt(await lookup(), request);
        } catch {
          throw new Error(
            "Turn admission could not be confirmed. Retry to recover or submit the same turn.",
          );
        }
      }
    },
    onSuccess: (receipt) => {
      cache.setQueryData<CodingState>(codingKey, (previous) => ({
        ...previous,
        actions: [],
        turn: receipt,
        task_id: previous?.task_id ?? null,
      }));
      saveSubmission(null);
      setDraft(emptyDraft);
      void cache.invalidateQueries({ queryKey: codingKey, exact: true });
    },
    onError: (error) => {
      if (isRejected(error)) saveSubmission(null);
      setSendError(error.message);
    },
  });

  const attach = useMutation({
    mutationFn: (file: File) => upload(files.api!, file),
    onSuccess: (file) => {
      setDraft((previous) => ({
        ...previous,
        attachments: [...previous.attachments, file],
      }));
    },
  });

  const waitingForSnapshot =
    send.data &&
    send.data.request_id !== turnRequest &&
    (!turn || turn.created_at < send.data.created_at);
  const canSend =
    (state?.actions.includes("send") ?? false) && !waitingForSnapshot;
  const pending = submission !== null;
  const task = state?.task_id;
  const tasksBase = meta?.public_web_bases.formation?.replace(/\/$/, "");
  const direct = ["direct", "wingman", "coordinator"].includes(
    instance.base_group,
  );
  return (
    <div className="coding-thread">
      {task && (
        <p className="coding-note">
          {tasksBase ? (
            <a href={`${tasksBase}/tasks/${task}`}>Task {task}</a>
          ) : (
            `Task ${task}`
          )}
        </p>
      )}
      {live.error && (
        <p className="coding-note" role="status">
          {live.error} Retrying live updates.
        </p>
      )}
      {!live.snapshot && (
        <ErrorNotice error={coding.error} retry={() => coding.refetch()} />
      )}
      {conversation ? (
        <Transcript
          key={conversation}
          id={conversation}
          fileStore={files.api}
          live={
            live.snapshot?.text
              ? {
                  text: live.snapshot.text,
                  outputId: turnOutput,
                  active: turnInProgress(turnState),
                }
              : undefined
          }
        />
      ) : (
        <p className="coding-note">This instance has no conversation.</p>
      )}
      {turn && (
        <p role="status" className="coding-turn-status">
          Turn{" "}
          {turn.stop_reason === "cancelled"
            ? "cancelled"
            : words(turn.state).toLowerCase()}
          {turn.error_code && ` · ${words(turn.error_code)}`}
        </p>
      )}
      <TurnControls
        instanceId={id}
        state={state}
        refresh={() => coding.refetch()}
      />
      {(pending || (direct && !instance.ended_at)) && (
        <form
          className="coding-composer"
          onSubmit={(event) => {
            event.preventDefault();
            if (send.isPending || attach.isPending || (!canSend && !submission))
              return;
            setSendError(null);
            if (submission) {
              send.mutate({ request: submission, recover: true });
            } else {
              if (!draft.text.trim() && !draft.attachments.length) return;
              const request = { key: crypto.randomUUID(), draft };
              saveSubmission(request);
              send.mutate({ request, recover: false });
            }
          }}
        >
          <label>
            Message
            <textarea
              value={draft.text}
              maxLength={150000}
              readOnly={pending || send.isPending}
              onChange={(event) =>
                setDraft({ ...draft, text: event.target.value })
              }
            />
          </label>
          {draft.attachments.length > 0 && (
            <ul>
              {draft.attachments.map((file, index) => (
                <li key={index}>
                  <span>{file.filename}</span>
                  <button
                    type="button"
                    disabled={pending}
                    onClick={() =>
                      setDraft({
                        ...draft,
                        attachments: draft.attachments.filter(
                          (_, position) => position !== index,
                        ),
                      })
                    }
                  >
                    Remove {file.filename}
                  </button>
                </li>
              ))}
            </ul>
          )}
          <div className="coding-composer-actions">
            {files.api && (
              <label>
                Attach file
                <input
                  type="file"
                  disabled={
                    pending ||
                    attach.isPending ||
                    draft.attachments.length >= 32
                  }
                  onChange={(event) => {
                    const file = event.currentTarget.files?.[0];
                    if (file) attach.mutate(file);
                    event.currentTarget.value = "";
                  }}
                />
              </label>
            )}
            <button
              type="submit"
              className="primary"
              disabled={
                send.isPending ||
                attach.isPending ||
                (!pending &&
                  (!canSend ||
                    (!draft.text.trim() && !draft.attachments.length)))
              }
            >
              {send.isPending
                ? "Submitting…"
                : pending
                  ? "Retry submission"
                  : "Send"}
            </button>
          </div>
          {!canSend && !pending && !turnInProgress(turn?.state) && (
            <p className="coding-note">
              This instance is unavailable for a new turn.
            </p>
          )}
          {sendError && <p role="alert">{sendError}</p>}
          {attach.error && <p role="alert">{attach.error.message}</p>}
          <ErrorNotice error={files.error} retry={() => files.retry()} />
        </form>
      )}
    </div>
  );
}

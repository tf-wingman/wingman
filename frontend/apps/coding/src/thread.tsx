import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUp } from "lucide-react";
import { ApiError, ErrorNotice, useConnection } from "@wingman/ui";
import { AttachmentList, AttachmentPicker } from "./attachment-fields";
import {
  commandKey,
  isRejected,
  post,
  turnInProgress,
  useAttachmentUpload,
  useConfiguredService,
  useStoredSubmission,
} from "./coding-api";
import { FormationLink } from "./formation";
import { useLiveCoding } from "./live";
import { ManagedWork } from "./managed-work";
import {
  type Attachment,
  type CodingState,
  type Instance,
  type TurnReceipt,
  provider,
  words,
} from "./models";
import { modelName, ThreadSettings } from "./model-settings";
import { Transcript } from "./transcript";
import { TurnControls } from "./turn-controls";

type Draft = { text: string; attachments: Attachment[] };
type Submission = { key: string; draft: Draft };
const emptyDraft: Draft = { text: "", attachments: [] };

export function Thread({ instance }: { instance: Instance }) {
  const { api } = useConnection();
  const id = instance.id;
  const conversation = instance.conversation_id;
  const turnPath = `instances/${id}/turns`;
  const codingPath = `instances/${id}/coding`;
  const codingKey = [api.base, codingPath];
  const storageKey = `wingman-coding-pending:${api.base}/${id}`;
  const [submission, saveSubmission] =
    useStoredSubmission<Submission>(storageKey);
  const [savedDraft, saveDraft] = useStoredSubmission<Draft>(
    `wingman-coding-draft:${api.base}/${id}`,
  );
  const draft = savedDraft ?? submission?.draft ?? emptyDraft;
  const editor = useRef<HTMLTextAreaElement>(null);
  const focused = useRef(false);
  const [sendError, setSendError] = useState<string | null>(null);
  const cache = useQueryClient();
  const files = useConfiguredService("file_store");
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
      saveDraft(null);
      void cache.invalidateQueries({ queryKey: codingKey, exact: true });
    },
    onError: (error) => {
      if (isRejected(error)) saveSubmission(null);
      setSendError(error.message);
    },
  });

  const attach = useAttachmentUpload(files.api, (file) => {
    saveDraft((saved) => {
      const previous = saved ?? submission?.draft ?? emptyDraft;
      return { ...previous, attachments: [...previous.attachments, file] };
    });
  });

  const waitingForSnapshot =
    send.data &&
    send.data.request_id !== turnRequest &&
    (!turn || turn.created_at < send.data.created_at);
  const canSend =
    (state?.actions.includes("send") ?? false) && !waitingForSnapshot;
  const pending = submission !== null;
  const direct = ["direct", "wingman", "coordinator"].includes(
    instance.base_group,
  );
  const role =
    instance.template?.label ||
    instance.group.label ||
    words(instance.base_group);
  useEffect(() => {
    if (!canSend || pending || focused.current) return;
    const active = document.activeElement;
    if (active === document.body || active?.closest(".coding-instances")) {
      editor.current?.focus({ preventScroll: true });
    }
    focused.current = true;
  }, [canSend, pending]);
  return (
    <div className="coding-thread">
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
          instanceId={id}
          fileStore={files.api}
          live={
            turn
              ? {
                  text: live.snapshot?.text ?? "",
                  work: live.snapshot?.work,
                  outputId: turnOutput,
                  active: turnInProgress(turnState) && !live.error,
                }
              : undefined
          }
        />
      ) : (
        <p className="coding-note">This instance has no conversation.</p>
      )}
      <div className="coding-thread-actions">
        {turn && (turn.error_code || turn.stop_reason === "cancelled") && (
          <p role="status" className="coding-turn-status">
            Turn{" "}
            {turn.stop_reason === "cancelled"
              ? "cancelled"
              : words(turn.state).toLowerCase()}
            {turn.error_code && ` · ${words(turn.error_code)}`}
          </p>
        )}
        {turn?.project_launch && (
          <div
            className="coding-managed-result"
            aria-label="Project creation receipt"
          >
            <FormationLink kind="projects" id={turn.project_launch.project_id}>
              Project created · {turn.project_launch.name}
            </FormationLink>
            <p role="status">
              Manager request ·{" "}
              {words(
                turn.project_launch.delegation_state ?? "none",
              ).toLowerCase()}
              {turn.project_launch.delegation_error &&
                ` · ${words(turn.project_launch.delegation_error).toLowerCase()}`}
            </p>
          </div>
        )}
        <TurnControls
          instanceId={id}
          state={state}
          refresh={() => coding.refetch()}
        />
        <ManagedWork
          instance={instance}
          taskId={state?.task_id ?? null}
          files={files}
        />
      </div>
      {(pending || (direct && !instance.ended_at)) && (
        <form
          className="coding-composer coding-session-composer"
          onSubmit={(event) => {
            event.preventDefault();
            if (send.isPending || attach.isPending || (!canSend && !submission))
              return;
            setSendError(null);
            if (submission) {
              send.mutate({ request: submission, recover: true });
            } else {
              if (!draft.text.trim() && !draft.attachments.length) return;
              const request = { key: commandKey(), draft };
              saveSubmission(request);
              send.mutate({ request, recover: false });
            }
          }}
        >
          <label>
            <span className="coding-visually-hidden">Message</span>
            <textarea
              ref={editor}
              placeholder={turn ? "Ask a follow-up…" : "Message this thread…"}
              rows={1}
              value={draft.text}
              maxLength={150000}
              readOnly={pending || send.isPending}
              onKeyDown={(event) => {
                if (
                  event.key === "Enter" &&
                  (event.ctrlKey || event.metaKey) &&
                  !event.nativeEvent.isComposing
                ) {
                  event.preventDefault();
                  event.currentTarget.form?.requestSubmit();
                }
              }}
              onChange={(event) =>
                saveDraft({ ...draft, text: event.target.value })
              }
            />
          </label>
          <AttachmentList
            attachments={draft.attachments}
            disabled={pending}
            remove={(index) =>
              saveDraft({
                ...draft,
                attachments: draft.attachments.filter(
                  (_, position) => position !== index,
                ),
              })
            }
          />
          <div className="coding-composer-actions">
            {files.api && (
              <AttachmentPicker
                disabled={pending || draft.attachments.length >= 32}
                upload={attach}
                compact
              />
            )}
            <span className="coding-role" title={role}>
              {role}
            </span>
            {["codex", "opencode"].includes(instance.connector) ? (
              <ThreadSettings
                instance={instance}
                disabled={!canSend || pending || send.isPending}
                focusEditor={() => editor.current?.focus()}
              />
            ) : (
              <span className="coding-role">
                {provider(instance.connector)} · {modelName(instance.model)} ·{" "}
                {words(instance.effort || "default")}
              </span>
            )}
            <button
              type="submit"
              className="primary coding-send"
              aria-label={
                send.isPending
                  ? "Submitting"
                  : pending
                    ? "Retry submission"
                    : "Send"
              }
              title={pending ? "Retry submission" : "Send · Ctrl+Enter"}
              disabled={
                send.isPending ||
                attach.isPending ||
                (!pending &&
                  (!canSend ||
                    (!draft.text.trim() && !draft.attachments.length)))
              }
            >
              {send.isPending ? (
                "Submitting…"
              ) : pending ? (
                "Retry submission"
              ) : (
                <ArrowUp size={16} aria-hidden="true" />
              )}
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

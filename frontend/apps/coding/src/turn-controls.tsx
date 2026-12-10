import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { useConnection } from "@wingman/ui";
import {
  commandKey,
  isRejected,
  post,
  useStoredSubmission,
} from "./coding-api";
import {
  type ControlReceipt,
  type CodingState,
  type Decision,
  words,
} from "./models";

type Intent = {
  turn: string;
} & (
  | { action: "interrupt"; body: Record<string, never> }
  | { action: "steer"; body: { text: string } }
  | { action: "answer"; request: string; body: { choice: string } }
);

type Command = Intent & { key: string };

const outcomeMessage = {
  requested: "Interrupt requested",
  delivered: "Update delivered",
  target_finished: "The targeted turn already finished",
  unsupported: "The provider does not support this action",
  uncertain: "Hangar could not confirm the control outcome",
};

export function TurnControls({
  instanceId,
  state,
  refresh,
}: {
  instanceId: string;
  state?: CodingState;
  refresh: () => void;
}) {
  const { api } = useConnection();
  const [pending, remember] = useStoredSubmission<Command>(
    `wingman-coding-control:${api.base}/${instanceId}`,
  );
  const [decision, setDecision] = useState<Decision>();
  const [result, setResult] = useState<string>();
  const command = useMutation({
    mutationFn: async (request: Command) => {
      const path = `instances/${instanceId}/turns/${request.turn}`;
      if (request.action === "answer") {
        const { data } = await post<Decision>(
          api,
          `${path}/requests/${request.request}/answer`,
          request.key,
          request.body,
        );
        if (
          data.id !== request.request ||
          data.request_id !== request.turn ||
          !data.closed
        ) {
          throw new Error("Hangar returned a different request.");
        }
        return data;
      }
      const { data } = await post<ControlReceipt>(
        api,
        `${path}/${request.action}`,
        request.key,
        request.body,
      );
      if (
        data.request_id !== request.turn ||
        data.instance_id !== instanceId ||
        data.action !== request.action
      ) {
        throw new Error("Hangar returned a different control receipt.");
      }
      return data;
    },
    onSuccess: (receipt) => {
      remember(null);
      if ("closed" in receipt) setDecision(receipt);
      else setResult(outcomeMessage[receipt.state]);
      refresh();
    },
    onError: (error) => {
      if (isRejected(error)) remember(null);
      refresh();
    },
  });
  function submit(intent: Intent) {
    if (pending || command.isPending) return;
    const request = { ...intent, key: commandKey() };
    setResult(undefined);
    remember(request);
    command.mutate(request);
  }

  const turn = state?.turn;
  const actions = state?.actions ?? [];
  const requests = (state?.requests ?? []).map((request) =>
    request.id === decision?.id && !request.closed ? decision : request,
  );
  const past = requests.filter((request) => request.closed);
  const decisionView = (current: Decision) => (
    <DecisionView
      key={current.id}
      decision={current}
      available={actions.includes("answer") && !pending && !command.isPending}
      answer={(choice) =>
        submit({
          action: "answer",
          turn: current.request_id,
          request: current.id,
          body: { choice },
        })
      }
    />
  );
  if (
    !pending &&
    !result &&
    !command.error &&
    !requests.length &&
    !actions.includes("steer") &&
    !actions.includes("interrupt")
  )
    return null;
  return (
    <section className="coding-turn-controls" aria-label="Turn controls">
      {requests.filter((request) => !request.closed).map(decisionView)}
      {past.length > 0 && (
        <details className="coding-past-decisions">
          <summary>Past decisions · {past.length}</summary>
          {past.map(decisionView)}
        </details>
      )}
      {turn && actions.includes("steer") && (
        <Steer
          key={turn.request_id}
          disabled={!!pending || command.isPending}
          send={(text) =>
            submit({ action: "steer", turn: turn.request_id, body: { text } })
          }
        />
      )}
      {turn && actions.includes("interrupt") && (
        <button
          type="button"
          disabled={!!pending || command.isPending}
          onClick={() =>
            submit({ action: "interrupt", turn: turn.request_id, body: {} })
          }
        >
          Interrupt turn
        </button>
      )}
      {pending && !command.isPending && (
        <button type="button" onClick={() => command.mutate(pending)}>
          Retry {pending.action} · {pending.turn.slice(0, 8)}
        </button>
      )}
      {command.isPending && <p role="status">Submitting turn action…</p>}
      {command.error && (
        <p role="alert">
          {command.error.message}
          {pending &&
            " The outcome is unconfirmed. Retry targets the original turn."}
        </p>
      )}
      {result && <p role="status">{result}</p>}
    </section>
  );
}

function Steer({
  send,
  disabled,
}: {
  send: (text: string) => void;
  disabled: boolean;
}) {
  const [text, setText] = useState("");
  return (
    <form
      className="coding-turn-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (!text.trim() || disabled) return;
        send(text);
        setText("");
      }}
    >
      <label>
        Steer turn
        <input
          value={text}
          maxLength={150000}
          onChange={(event) => setText(event.target.value)}
        />
      </label>
      <button type="submit" disabled={disabled || !text.trim()}>
        Send update
      </button>
    </form>
  );
}

function DecisionView({
  decision,
  available,
  answer,
}: {
  decision: Decision;
  available: boolean;
  answer: (choice: string) => void;
}) {
  const [text, setText] = useState("");
  const { prompt } = decision;
  const chosen = prompt.choices.find(({ id }) => id === decision.choice);
  return (
    <article className="coding-decision" aria-label={prompt.title}>
      <h4>{prompt.title}</h4>
      {prompt.detail && <p className="coding-message-text">{prompt.detail}</p>}
      {decision.closed ? (
        <p>
          {decision.choice === null
            ? "Request closed"
            : `Answered · ${chosen?.label ?? decision.choice}`}
        </p>
      ) : (
        <>
          <div className="coding-page-controls">
            {prompt.choices.map(({ id, label }) => (
              <button
                type="button"
                key={id}
                disabled={!available}
                onClick={() => answer(id)}
              >
                {label || words(id)}
              </button>
            ))}
          </div>
          {prompt.allow_text && (
            <form
              className="coding-turn-form"
              onSubmit={(event) => {
                event.preventDefault();
                if (available && text.trim()) answer(text);
              }}
            >
              <label>
                Answer
                <input
                  value={text}
                  maxLength={2000}
                  onChange={(event) => setText(event.target.value)}
                />
              </label>
              <button type="submit" disabled={!available || !text.trim()}>
                Send answer
              </button>
            </form>
          )}
        </>
      )}
    </article>
  );
}

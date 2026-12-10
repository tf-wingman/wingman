import { useEffect, useState } from "react";
import type { CodingSnapshot } from "./models";

type LiveState = {
  snapshot: CodingSnapshot | null;
  error: string | null;
};

export function useLiveCoding(endpoint: string | null, instanceId: string) {
  const [state, setState] = useState<LiveState>({
    snapshot: null,
    error: null,
  });
  useEffect(() => {
    if (!endpoint) return;
    let source: EventSource;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let delay = 500;

    function reconnect(message: string) {
      if (timer !== undefined) return;
      source.close();
      setState({ snapshot: null, error: message });
      timer = setTimeout(connect, delay);
      delay = Math.min(delay * 2, 10000);
    }

    function connect() {
      timer = undefined;
      source = new EventSource(endpoint!);
      source.addEventListener("snapshot", (event: MessageEvent<string>) => {
        let next: CodingSnapshot;
        try {
          next = JSON.parse(event.data);
          if (
            !Array.isArray(next.actions) ||
            typeof next.text !== "string" ||
            (next.turn && next.turn.instance_id !== instanceId)
          ) {
            throw new Error("Invalid Coding snapshot");
          }
        } catch {
          reconnect("Hangar returned an invalid live update.");
          return;
        }
        delay = 500;
        setState((previous) => ({
          snapshot: {
            ...next,
            work:
              next.work ??
              (next.turn?.output_entry_id &&
              next.turn.request_id === previous.snapshot?.turn?.request_id
                ? previous.snapshot.work
                : undefined),
            text:
              next.text ||
              (next.turn?.output_entry_id &&
              next.turn.request_id === previous.snapshot?.turn?.request_id
                ? previous.snapshot.text
                : ""),
          },
          error: null,
        }));
      });
      source.addEventListener("unavailable", (event: MessageEvent<string>) => {
        let message = "The owning Hangar could not provide live updates.";
        try {
          const body = JSON.parse(event.data);
          if (typeof body.message === "string" && body.message.trim())
            message = body.message;
        } catch {
          // Preserve the default when the owner gives no readable error.
        }
        reconnect(message);
      });
      source.onerror = () => reconnect("The live connection was interrupted.");
    }

    connect();
    return () => {
      source.close();
      clearTimeout(timer);
    };
  }, [endpoint, instanceId]);
  return endpoint ? state : { snapshot: null, error: null };
}

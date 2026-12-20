"use client";

import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import type { WorkflowEvent } from "@ssquare/contracts";
import { streamRunEvents } from "./sse";
import { emptyRun, reduceEvent, type RunView } from "./run-state";

type Action = { type: "reset" } | { type: "event"; ev: WorkflowEvent };

const TERMINAL_VIEW_STATUS = new Set<RunView["status"]>(["completed", "failed", "rejected"]);

function reducer(state: RunView, a: Action): RunView {
  return a.type === "reset" ? emptyRun() : reduceEvent(state, a.ev);
}

/** Streams a run's events from the beginning (so a browser refresh rebuilds the full view) and
 * keeps reconnecting with Last-Event-ID until the run ends. */
export function useRun(runId: string | null) {
  const [view, dispatch] = useReducer(reducer, undefined, emptyRun);
  const [connection, setConnection] = useState<string>("closed");
  const [generation, setGeneration] = useState(0);
  const prevRunIdRef = useRef<string | null>(null);
  const lastEventIdRef = useRef<string | undefined>(undefined);
  const connectionRef = useRef<string>("closed");
  const statusRef = useRef<RunView["status"]>("idle");

  statusRef.current = view.status;

  useEffect(() => {
    const runChanged = prevRunIdRef.current !== runId;
    prevRunIdRef.current = runId;
    if (runChanged) {
      lastEventIdRef.current = undefined;
      dispatch({ type: "reset" });
    }
    if (!runId) {
      connectionRef.current = "closed";
      setConnection("closed");
      return;
    }
    const ctl = new AbortController();
    void streamRunEvents(
      runId,
      {
        onEvent: (ev) => {
          if (ctl.signal.aborted) return;
          lastEventIdRef.current = ev.id;
          dispatch({ type: "event", ev });
        },
        onStatus: (s) => {
          if (ctl.signal.aborted) return;
          connectionRef.current = s;
          setConnection(s);
        },
      },
      { lastEventId: runChanged ? undefined : lastEventIdRef.current, signal: ctl.signal },
    );
    return () => ctl.abort();
  }, [runId, generation]);

  /** Re-open the stream from the last received event when it is not already live on a non-terminal run. */
  const reconnect = useCallback(() => {
    if (connectionRef.current === "open" && !TERMINAL_VIEW_STATUS.has(statusRef.current)) return;
    setGeneration((g) => g + 1);
  }, []);

  return { view, connection, reconnect };
}

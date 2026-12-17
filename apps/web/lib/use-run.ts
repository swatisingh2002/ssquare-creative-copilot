"use client";

import { useEffect, useReducer, useState } from "react";
import type { WorkflowEvent } from "@ssquare/contracts";
import { streamRunEvents } from "./sse";
import { emptyRun, reduceEvent, type RunView } from "./run-state";

type Action = { type: "reset" } | { type: "event"; ev: WorkflowEvent };

function reducer(state: RunView, a: Action): RunView {
  return a.type === "reset" ? emptyRun() : reduceEvent(state, a.ev);
}

/** Streams a run's events from the beginning (so a browser refresh rebuilds the full view) and
 * keeps reconnecting with Last-Event-ID until the run ends. */
export function useRun(runId: string | null) {
  const [view, dispatch] = useReducer(reducer, undefined, emptyRun);
  const [connection, setConnection] = useState<string>("closed");
  const [generation, setGeneration] = useState(0);
  useEffect(() => {
    dispatch({ type: "reset" });
    if (!runId) return;
    const ctl = new AbortController();
    void streamRunEvents(runId, { onEvent: (ev) => dispatch({ type: "event", ev }), onStatus: setConnection }, { signal: ctl.signal });
    return () => ctl.abort();
  }, [runId, generation]);
  /** Re-open the stream after an action that resumes a run whose stream already ended. */
  const reconnect = () => setGeneration((g) => g + 1);
  return { view, connection, reconnect };
}

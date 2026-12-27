import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from "react";
import { api } from "../api/client";
import type { BusinessWorkflowType, HarnessEvent, TaskRecord } from "../types/api";

export const isRunning = (task: TaskRecord | null) => task?.status === "running" || task?.status === "pending";

interface RunningTask {
  id: string;
  workflow: BusinessWorkflowType;
  projectId: string;
}

const sessionKey = "devstudio.runningTask";

// Only retain the pointer in this tab. Diffs, prompts and outputs stay on the server.
export function readRunningTask(): RunningTask | null {
  try {
    const item = JSON.parse(sessionStorage.getItem(sessionKey) || "null");
    if (item && typeof item.id === "string" && typeof item.projectId === "string" &&
        ["pr_review", "onboarding", "architecture_governance"].includes(item.workflow)) return item;
  } catch { /* Storage may be disabled. */ }
  return null;
}

export function rememberRunningTask(item: RunningTask) {
  try {
    sessionStorage.setItem(sessionKey, JSON.stringify(item));
  } catch { /* The task remains available in the task list. */ }
}

export function forgetRunningTask(id: string) {
  if (readRunningTask()?.id === id) sessionStorage.removeItem(sessionKey);
}

type TaskSetter = Dispatch<SetStateAction<TaskRecord | null>>;

// Events are append-only and may be replayed by EventSource or included in a
// slower HTTP snapshot. A late snapshot must not erase newer messages.
function mergeEvents(current: HarnessEvent[] = [], incoming: HarnessEvent[] = []) {
  const events = new Map(current.map(event => [event.seq, event]));
  for (const event of incoming) events.set(event.seq, event);
  return Array.from(events.values()).sort((a, b) => a.seq - b.seq);
}

export function useLiveTask(task: TaskRecord | null, setTask: TaskSetter, onSettled: (record: TaskRecord) => void) {
  const id = isRunning(task) ? task?.id : undefined;
  const [unreachable, setUnreachable] = useState(false);
  const settled = useRef(onSettled);
  useEffect(() => { settled.current = onSettled; }, [onSettled]);

  useEffect(() => {
    setUnreachable(false);
    if (!id) return;

    let disposed = false;
    let stream: EventSource | undefined;
    let timer: number;
    let request: AbortController | undefined;
    let refreshAgain = false;

    // Status is only a hint. Fetch the canonical task for its approval, report,
    // error and any events committed just as the stream closed.
    const refresh = async () => {
      if (disposed) return;
      if (request) {
        refreshAgain = true;
        return;
      }
      window.clearTimeout(timer);
      const controller = new AbortController();
      request = controller;
      const timeout = window.setTimeout(() => controller.abort(), 10000);
      try {
        const snapshot = await api.getTask(id, controller.signal);
        if (disposed || snapshot.id !== id) return;
        setUnreachable(false);
        setTask(current => current?.id === id && isRunning(current)
          ? { ...snapshot, events: mergeEvents(current.events, snapshot.events) }
          : current);
        if (!isRunning(snapshot)) {
          disposed = true;
          stream?.close();
          forgetRunningTask(id);
          settled.current(snapshot);
        }
      } catch {
        if (!disposed) setUnreachable(true);
      } finally {
        window.clearTimeout(timeout);
        request = undefined;
        if (!disposed) {
          const delay = stream?.readyState === 1 ? 5000 : 1500;
          timer = window.setTimeout(refresh, refreshAgain ? 0 : delay);
          refreshAgain = false;
        }
      }
    };

    if (typeof EventSource !== "undefined") {
      stream = new EventSource(`/api/tasks/${encodeURIComponent(id)}/events/stream`);
      stream.onmessage = ({ data }) => {
        if (disposed) return;
        let event: HarnessEvent;
        try {
          event = JSON.parse(data);
        } catch {
          return;
        }
        if (event?.task_id !== id || !Number.isSafeInteger(event.seq)) return;
        setUnreachable(false);
        setTask(current => {
          if (current?.id !== id || !isRunning(current) || current.events?.some(e => e.seq === event.seq)) return current;
          return { ...current, events: mergeEvents(current.events, [event]) };
        });
      };
      stream.addEventListener("status", () => {
        stream?.close();
        void refresh();
      });
      stream.onerror = () => { void refresh(); };
    }
    // Also reconcile when a proxy buffers the stream or doesn't support SSE.
    timer = window.setTimeout(refresh, 1500);
    return () => {
      disposed = true;
      stream?.close();
      request?.abort();
      window.clearTimeout(timer);
    };
  }, [id, setTask]);

  return unreachable;
}

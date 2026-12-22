"use client";

import { useEffect, useState } from "react";
import { API_URL } from "@/lib/api";

const SHOW_AFTER_MS = 2000;

/**
 * Free hosting (Render) puts the backend to sleep after 15 minutes without visitors, and the
 * first request then takes up to a minute. This pings the backend as soon as the page opens,
 * which starts the wake-up early, and explains the wait if it's slow, so visitors don't
 * think the site is broken.
 */
export function ServerWakeNotice() {
  const [state, setState] = useState<"checking" | "slow" | "up" | "down">("checking");

  useEffect(() => {
    let finished = false;
    const timer = setTimeout(() => {
      if (!finished) setState("slow");
    }, SHOW_AFTER_MS);

    fetch(`${API_URL}/api/health`)
      .then((res) => setState(res.ok ? "up" : "down"))
      .catch(() => setState("down"))
      .finally(() => {
        finished = true;
        clearTimeout(timer);
      });

    return () => {
      finished = true;
      clearTimeout(timer);
    };
  }, []);

  if (state === "slow") {
    return (
      <div role="status" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-800">
        <span
          aria-hidden
          className="mr-2 inline-block h-3 w-3 animate-spin rounded-full border-2 border-amber-500 border-t-transparent"
        />
        Waking up the server. It sleeps when nobody has used it for a while (free hosting), so
        this can take up to a minute.
      </div>
    );
  }
  if (state === "down") {
    return (
      <div role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">
        Can&apos;t reach the server right now. Please try again in a minute.
      </div>
    );
  }
  return null;
}

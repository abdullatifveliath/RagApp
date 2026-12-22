"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, type DocumentInfo } from "@/lib/api";

const STATUS_STYLES: Record<DocumentInfo["status"], string> = {
  queued: "bg-gray-100 text-gray-700",
  processing: "bg-amber-100 text-amber-800",
  ready: "bg-emerald-100 text-emerald-800",
  failed: "bg-red-100 text-red-800",
};

interface Props {
  selected: string[];
  onSelectedChange: (ids: string[]) => void;
}

export function DocumentPanel({ selected, onSelectedChange }: Props) {
  const [docs, setDocs] = useState<DocumentInfo[]>([]);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const refresh = useCallback(async () => {
    try {
      setDocs(await api.listDocuments());
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial fetch on mount
    refresh();
  }, [refresh]);

  // While anything is still being processed by the worker, poll every 2 seconds.
  const pending = docs.some((d) => d.status === "queued" || d.status === "processing");
  useEffect(() => {
    if (!pending) return;
    const id = setInterval(refresh, 2000);
    return () => clearInterval(id);
  }, [pending, refresh]);

  async function handleFiles(files: FileList | null) {
    if (!files?.length) return;
    setUploading(true);
    setError(null);
    try {
      for (const file of Array.from(files)) await api.uploadDocument(file);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = "";
      refresh();
    }
  }

  async function handleDelete(id: string) {
    await api.deleteDocument(id);
    onSelectedChange(selected.filter((s) => s !== id));
    refresh();
  }

  function toggle(id: string) {
    onSelectedChange(selected.includes(id) ? selected.filter((s) => s !== id) : [...selected, id]);
  }

  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-sm font-semibold uppercase tracking-wide text-gray-500">Documents</h2>

      <label
        className="flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed border-gray-300 p-4 text-center text-sm text-gray-600 hover:border-indigo-400 hover:bg-indigo-50"
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          handleFiles(e.dataTransfer.files);
        }}
      >
        {uploading ? "Uploading…" : "Drop PDF, .txt or .md files here, or click to browse"}
        <input
          ref={inputRef}
          type="file"
          accept=".pdf,.txt,.md"
          multiple
          className="hidden"
          onChange={(e) => handleFiles(e.target.files)}
        />
      </label>

      {error && <p className="text-sm text-red-600">{error}</p>}

      {docs.length > 0 && (
        <p className="text-xs text-gray-500">
          {selected.length ? `Searching ${selected.length} selected` : "Searching all ready documents"}
        </p>
      )}

      <ul className="flex flex-col gap-2">
        {docs.map((d) => (
          <li key={d.id} className="rounded-md border border-gray-200 bg-white p-2 text-sm">
            <div className="flex items-start gap-2">
              <input
                type="checkbox"
                className="mt-1"
                disabled={d.status !== "ready"}
                checked={selected.includes(d.id)}
                onChange={() => toggle(d.id)}
                aria-label={`Limit search to ${d.filename}`}
              />
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium" title={d.filename}>
                  {d.filename}
                </p>
                <div className="mt-1 flex items-center gap-2 text-xs text-gray-500">
                  <span className={`rounded px-1.5 py-0.5 ${STATUS_STYLES[d.status]}`}>
                    {d.status}
                  </span>
                  {d.status === "ready" && <span>{d.num_chunks} chunks</span>}
                </div>
                {d.error && <p className="mt-1 text-xs text-red-600">{d.error}</p>}
              </div>
              <button
                onClick={() => handleDelete(d.id)}
                className="text-gray-400 hover:text-red-600"
                aria-label={`Delete ${d.filename}`}
              >
                ✕
              </button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

"use client";

import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import { streamChat, type ChatMessage, type Source } from "@/lib/api";

interface Props {
  conversationId: string | null;
  initialMessages: ChatMessage[];
  documentIds: string[];
  onConversationCreated: (id: string) => void;
}

export function ChatPanel({
  conversationId,
  initialMessages,
  documentIds,
  onConversationCreated,
}: Props) {
  const [messages, setMessages] = useState<ChatMessage[]>(initialMessages);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  // Update only the last (assistant) message while it streams in.
  function patchLast(patch: (m: ChatMessage) => ChatMessage) {
    setMessages((prev) => [...prev.slice(0, -1), patch(prev[prev.length - 1])]);
  }

  async function send(e: React.FormEvent) {
    e.preventDefault();
    const question = input.trim();
    if (!question || busy) return;
    setInput("");
    setBusy(true);
    setMessages((prev) => [
      ...prev,
      { role: "user", content: question },
      { role: "assistant", content: "", sources: [] },
    ]);

    await streamChat(
      {
        question,
        conversation_id: conversationId,
        document_ids: documentIds.length ? documentIds : null,
      },
      {
        onMeta: (id) => {
          if (id !== conversationId) onConversationCreated(id);
        },
        onSources: (sources) => patchLast((m) => ({ ...m, sources })),
        onToken: (text) => patchLast((m) => ({ ...m, content: m.content + text })),
        onDone: () => {},
        onError: (msg) => patchLast((m) => ({ ...m, content: `${m.content}\n\n⚠️ ${msg}` })),
      },
    ).catch((err) => patchLast((m) => ({ ...m, content: `⚠️ ${(err as Error).message}` })));
    setBusy(false);
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex-1 overflow-y-auto px-6 py-4">
        {messages.length === 0 && (
          <div className="mx-auto mt-24 max-w-md text-center text-gray-500">
            <p className="text-lg font-medium text-gray-700">Ask anything about your documents</p>
            <p className="mt-2 text-sm">
              Upload a PDF or notes on the left, wait until it shows <b>ready</b>, then ask a
              question. Answers cite the passages they came from.
            </p>
          </div>
        )}
        <div className="mx-auto flex max-w-3xl flex-col gap-4">
          {messages.map((m, i) => (
            <MessageBubble key={i} message={m} streaming={busy && i === messages.length - 1} />
          ))}
          <div ref={bottomRef} />
        </div>
      </div>

      <form onSubmit={send} className="border-t border-gray-200 bg-white p-4">
        <div className="mx-auto flex max-w-3xl gap-2">
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask a question about your documents…"
            className="flex-1 rounded-lg border border-gray-300 px-3 py-2 focus:border-indigo-500 focus:outline-none"
            disabled={busy}
          />
          <button
            type="submit"
            disabled={busy || !input.trim()}
            className="rounded-lg bg-indigo-600 px-4 py-2 font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            {busy ? "Thinking…" : "Send"}
          </button>
        </div>
      </form>
    </div>
  );
}

function MessageBubble({ message, streaming }: { message: ChatMessage; streaming: boolean }) {
  if (message.role === "user") {
    return (
      <div className="self-end rounded-2xl bg-indigo-600 px-4 py-2 text-white">
        {message.content}
      </div>
    );
  }
  return (
    <div className="self-start rounded-2xl border border-gray-200 bg-white px-4 py-3 shadow-sm">
      <div className="prose-answer text-gray-800">
        {message.content ? (
          <ReactMarkdown>{message.content}</ReactMarkdown>
        ) : (
          <span className="animate-pulse text-gray-400">
            {streaming ? "Searching documents…" : ""}
          </span>
        )}
      </div>
      {!!message.sources?.length && <Sources sources={message.sources} />}
    </div>
  );
}

function Sources({ sources }: { sources: Source[] }) {
  return (
    <details className="mt-3 text-sm">
      <summary className="cursor-pointer text-gray-500">Sources ({sources.length})</summary>
      <ol className="mt-2 flex flex-col gap-2">
        {sources.map((s) => (
          <li key={s.index} className="rounded-md bg-gray-50 p-2">
            <p className="text-xs font-medium text-gray-600">
              [{s.index}] {s.filename}
              {s.page != null && ` · page ${s.page}`} · relevance {s.score.toFixed(2)}
            </p>
            <p className="mt-1 line-clamp-4 whitespace-pre-wrap text-gray-700">{s.text}</p>
          </li>
        ))}
      </ol>
    </details>
  );
}

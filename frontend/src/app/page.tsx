"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { ChatPanel } from "@/components/ChatPanel";
import { DocumentPanel } from "@/components/DocumentPanel";
import { ServerWakeNotice } from "@/components/ServerWakeNotice";
import { api, auth, getToken, type ChatMessage, type Conversation, type User } from "@/lib/api";

/** Checks who is logged in before showing anything; sends everyone else to /login. */
export default function Home() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    // An expired token makes this 401, and the API client then redirects to /login.
    auth.me().then(setUser).catch(() => {});
  }, [router]);

  if (!user) {
    return (
      <main className="flex h-screen flex-col items-center justify-center gap-4 p-4 text-gray-400">
        Loading…
        <div className="max-w-sm">
          <ServerWakeNotice />
        </div>
      </main>
    );
  }
  return (
    <ChatApp
      user={user}
      onLogout={async () => {
        await auth.logout();
        router.replace("/login");
      }}
    />
  );
}

function ChatApp({ user, onLogout }: { user: User; onLogout: () => void }) {
  const [selectedDocs, setSelectedDocs] = useState<string[]>([]);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [history, setHistory] = useState<ChatMessage[]>([]);
  // Changing this key remounts ChatPanel, resetting its local state.
  const [chatKey, setChatKey] = useState(0);

  const refreshConversations = useCallback(() => {
    api.listConversations().then(setConversations).catch(() => {});
  }, []);

  useEffect(refreshConversations, [refreshConversations]);

  async function openConversation(id: string) {
    setHistory(await api.getMessages(id));
    setConversationId(id);
    setChatKey((k) => k + 1);
  }

  function newChat() {
    setHistory([]);
    setConversationId(null);
    setChatKey((k) => k + 1);
  }

  async function deleteConversation(id: string) {
    await api.deleteConversation(id);
    if (id === conversationId) newChat();
    refreshConversations();
  }

  return (
    <main className="flex h-screen bg-gray-50 text-gray-900">
      <aside className="flex w-80 shrink-0 flex-col gap-6 overflow-y-auto border-r border-gray-200 bg-white p-4">
        <h1 className="text-xl font-bold">
          Doc<span className="text-indigo-600">Chat</span>
        </h1>

        <DocumentPanel selected={selectedDocs} onSelectedChange={setSelectedDocs} />

        <section className="flex flex-col gap-2">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold uppercase tracking-wide text-gray-500">Chats</h2>
            <button onClick={newChat} className="text-sm text-indigo-600 hover:underline">
              + New
            </button>
          </div>
          <ul className="flex flex-col gap-1 text-sm">
            {conversations.map((c) => (
              <li key={c.id} className="group flex items-center gap-1">
                <button
                  onClick={() => openConversation(c.id)}
                  className={`flex-1 truncate rounded px-2 py-1 text-left hover:bg-gray-100 ${
                    c.id === conversationId ? "bg-indigo-50 text-indigo-700" : ""
                  }`}
                  title={c.title}
                >
                  {c.title}
                </button>
                <button
                  onClick={() => deleteConversation(c.id)}
                  className="invisible text-gray-400 hover:text-red-600 group-hover:visible"
                  aria-label="Delete chat"
                >
                  ✕
                </button>
              </li>
            ))}
          </ul>
        </section>

        <div className="mt-auto flex items-center justify-between gap-2 border-t border-gray-200 pt-4 text-sm">
          <span className="truncate text-gray-600" title={user.email}>
            {user.email}
          </span>
          <div className="flex shrink-0 gap-3">
            {user.is_admin && (
              <Link href="/admin" className="text-indigo-600 hover:underline">
                Admin
              </Link>
            )}
            <button onClick={onLogout} className="text-indigo-600 hover:underline">
              Log out
            </button>
          </div>
        </div>
      </aside>

      <div className="flex-1">
        <ChatPanel
          key={chatKey}
          conversationId={conversationId}
          initialMessages={history}
          documentIds={selectedDocs}
          onConversationCreated={(id) => {
            setConversationId(id);
            refreshConversations();
          }}
        />
      </div>
    </main>
  );
}

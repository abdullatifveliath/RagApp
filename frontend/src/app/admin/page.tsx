"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { admin, auth, getToken, type AdminUser, type User } from "@/lib/api";

/** User management. Only the admin gets past the check; everyone else goes back to the app.
 *  (The backend enforces this too: this check only decides what to show.) */
export default function AdminPage() {
  const router = useRouter();
  const [me, setMe] = useState<User | null>(null);

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    auth
      .me()
      .then((user) => (user.is_admin ? setMe(user) : router.replace("/")))
      .catch(() => {});
  }, [router]);

  if (!me) {
    return (
      <main className="flex h-screen items-center justify-center text-gray-400">Loading…</main>
    );
  }
  return <UserTable me={me} />;
}

function UserTable({ me }: { me: User }) {
  const [users, setUsers] = useState<AdminUser[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);

  const refresh = useCallback(() => {
    admin
      .listUsers()
      .then(setUsers)
      .catch((e) => setError((e as Error).message));
  }, []);

  useEffect(refresh, [refresh]);

  async function remove(user: AdminUser) {
    const ok = window.confirm(
      `Delete ${user.email}?\n\nThis permanently removes the account, its ` +
        `${user.num_documents} document(s) and ${user.num_conversations} chat(s).`,
    );
    if (!ok) return;
    setDeleting(user.id);
    setError(null);
    try {
      await admin.deleteUser(user.id);
      refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setDeleting(null);
    }
  }

  return (
    <main className="min-h-screen bg-gray-50 p-8 text-gray-900">
      <div className="mx-auto max-w-4xl">
        <div className="flex items-center justify-between">
          <h1 className="text-2xl font-bold">
            Doc<span className="text-indigo-600">Chat</span> admin
          </h1>
          <Link href="/" className="text-sm text-indigo-600 hover:underline">
            ← Back to chats
          </Link>
        </div>
        <p className="mt-1 text-sm text-gray-500">Logged in as {me.email}</p>

        {error && (
          <p role="alert" className="mt-4 text-sm text-red-600">
            {error}
          </p>
        )}

        <section className="mt-6 overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
          <div className="border-b border-gray-200 px-4 py-3">
            <h2 className="font-semibold">
              Users{users && <span className="ml-2 text-gray-400">{users.length}</span>}
            </h2>
          </div>
          {users === null ? (
            <p className="p-4 text-sm text-gray-400">Loading users…</p>
          ) : (
            <table className="w-full text-left text-sm">
              <thead className="bg-gray-50 text-xs uppercase tracking-wide text-gray-500">
                <tr>
                  <th className="px-4 py-2 font-medium">Email</th>
                  <th className="px-4 py-2 font-medium">Joined</th>
                  <th className="px-4 py-2 text-right font-medium">Documents</th>
                  <th className="px-4 py-2 text-right font-medium">Chats</th>
                  <th className="px-4 py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {users.map((u) => (
                  <tr key={u.id}>
                    <td className="px-4 py-2">
                      {u.email}
                      {u.is_admin && (
                        <span className="ml-2 rounded bg-indigo-100 px-1.5 py-0.5 text-xs text-indigo-700">
                          admin
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2 text-gray-500">
                      {new Date(u.created_at).toLocaleDateString()}
                    </td>
                    <td className="px-4 py-2 text-right tabular-nums">{u.num_documents}</td>
                    <td className="px-4 py-2 text-right tabular-nums">{u.num_conversations}</td>
                    <td className="px-4 py-2 text-right">
                      {!u.is_admin && (
                        <button
                          onClick={() => remove(u)}
                          disabled={deleting === u.id}
                          className="rounded-md px-2 py-1 text-red-600 hover:bg-red-50 disabled:opacity-50"
                        >
                          {deleting === u.id ? "Deleting…" : "Delete"}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </div>
    </main>
  );
}

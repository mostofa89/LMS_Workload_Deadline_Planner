"use client";

// Feature F1 / FR-01 — User Authentication: manage passkeys (Settings > Security).
// Adding one asks for the current password first (accounts without a password: sign in again within 15 minutes),
// then the browser creates the passkey and the server stores only its public key. GET/POST/DELETE /auth/passkeys.

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Fingerprint, Loader2, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { authApi, errorMessage } from "@/lib/api";
import { createPasskey, passkeyErrorMessage, passkeysSupported } from "@/lib/passkeys";

function defaultName(): string {
  if (typeof navigator === "undefined") return "Passkey";
  const ua = navigator.userAgent;
  const os = /iPhone|iPad/.test(ua) ? "iPhone" : /Android/.test(ua) ? "Android" : /Mac/.test(ua) ? "Mac" : /Windows/.test(ua) ? "Windows PC" : "This device";
  const browser = /Edg\//.test(ua) ? "Edge" : /Chrome\//.test(ua) ? "Chrome" : /Firefox\//.test(ua) ? "Firefox" : /Safari\//.test(ua) ? "Safari" : "";
  return browser ? `${os} · ${browser}` : os;
}

export function PasskeysCard() {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["passkeys"], queryFn: authApi.passkeys });
  const [adding, setAdding] = useState(false);
  const [password, setPassword] = useState("");
  const [name, setName] = useState(defaultName);

  const add = useMutation({
    mutationFn: async () => {
      const { challenge_id, options } = await authApi.passkeyRegisterOptions(password);
      const credential = await createPasskey(options);
      return authApi.passkeyRegister(challenge_id, credential, name.trim());
    },
    onSuccess: (row) => {
      toast.success("Passkey added", { description: `“${row.name}” can now sign you in.` });
      setAdding(false);
      setPassword("");
      void qc.invalidateQueries({ queryKey: ["passkeys"] });
    },
    onError: (e) => {
      const message = e instanceof DOMException ? passkeyErrorMessage(e) : errorMessage(e);
      if (message) toast.error("Couldn't add the passkey", { description: message });
    },
  });
  const remove = useMutation({
    mutationFn: authApi.deletePasskey,
    onSuccess: () => { toast.success("Passkey removed"); void qc.invalidateQueries({ queryKey: ["passkeys"] }); },
    onError: (e) => toast.error(errorMessage(e)),
  });

  const supported = passkeysSupported();
  return (
    <Card className="shadow-card lg:col-span-2">
      <CardHeader className="flex-row items-center justify-between space-y-0 pb-3">
        <CardTitle className="flex items-center gap-2 text-sm text-foreground"><Fingerprint className="h-4 w-4 text-brand" /> Passkeys</CardTitle>
        {!adding && (
          <Button size="sm" variant="outline" className="h-8 bg-card text-xs" disabled={!supported} onClick={() => setAdding(true)}
            title={supported ? undefined : "This browser can't create passkeys."}>
            Add a passkey
          </Button>
        )}
      </CardHeader>
      <CardContent className="space-y-3 text-xs">
        <p className="text-muted-foreground">
          Sign in with your fingerprint, face or device PIN instead of a password. A passkey counts as two-step
          verification and can&apos;t be phished. Only its public key is stored.
        </p>
        {adding && (
          <form
            className="grid gap-3 rounded-lg border border-border p-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end"
            onSubmit={(e) => { e.preventDefault(); add.mutate(); }}
          >
            <div className="space-y-1.5">
              <Label htmlFor="pk-name" className="text-xs">Name</Label>
              <Input id="pk-name" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} className="bg-card" />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="pk-password" className="text-xs">Current password</Label>
              <Input id="pk-password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} className="bg-card" />
            </div>
            <div className="flex gap-2">
              <Button type="submit" size="sm" disabled={add.isPending}>
                {add.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : "Create passkey"}
              </Button>
              <Button type="button" size="sm" variant="ghost" onClick={() => { setAdding(false); setPassword(""); }}>Cancel</Button>
            </div>
            <p className="text-[11px] text-muted-foreground sm:col-span-3">Signed up with Google or Apple and have no password? Leave it empty; you need to have signed in within the last 15 minutes.</p>
          </form>
        )}
        {list.isLoading && <Skeleton className="h-12 w-full" />}
        {list.isError && <p className="text-danger">{errorMessage(list.error)}</p>}
        {list.data?.length === 0 && !adding && <p>No passkeys yet.</p>}
        <ul className="divide-y divide-border/60">
          {(list.data ?? []).map((k) => (
            <li key={k.id} className="flex items-center justify-between gap-3 py-2">
              <span className="min-w-0">
                <span className="block truncate font-medium">{k.name}</span>
                <span className="text-[11px] text-muted-foreground">
                  Added {new Date(k.created_at).toLocaleDateString()} · {k.last_used_at ? `last used ${new Date(k.last_used_at).toLocaleString()}` : "not used yet"}
                  {k.backed_up ? " · synced" : ""}
                </span>
              </span>
              <Button size="sm" variant="ghost" className="h-7 gap-1 text-[11px] text-danger" disabled={remove.isPending} onClick={() => remove.mutate(k.id)}>
                <Trash2 className="h-3.5 w-3.5" /> Remove
              </Button>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

// Feature F1 / FR-01 — User Authentication: passkeys (WebAuthn)
//
// The server sends WebAuthn options as JSON (binary fields base64url-encoded) and expects the browser's answer
// back as JSON. This file does that conversion and calls navigator.credentials. It uses the browser's own JSON
// helpers when they exist (PublicKeyCredential.parse*OptionsFromJSON, credential.toJSON) and falls back to a
// manual conversion otherwise. No secrets live here: the private key never leaves the device.

type Json = Record<string, unknown>;

export function passkeysSupported(): boolean {
  return typeof window !== "undefined" && typeof window.PublicKeyCredential === "function" && !!navigator.credentials;
}

function fromB64url(value: string): ArrayBuffer {
  const b64 = value.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(value.length / 4) * 4, "=");
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out.buffer;
}

function toB64url(buf: ArrayBuffer | null | undefined): string | undefined {
  if (!buf) return undefined;
  const bytes = new Uint8Array(buf);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function descriptors(list: unknown): PublicKeyCredentialDescriptor[] | undefined {
  if (!Array.isArray(list)) return undefined;
  return list.map((d: Json) => ({ ...(d as object), id: fromB64url(String(d.id)) }) as PublicKeyCredentialDescriptor);
}

type JsonAware = typeof PublicKeyCredential & {
  parseCreationOptionsFromJSON?: (o: Json) => PublicKeyCredentialCreationOptions;
  parseRequestOptionsFromJSON?: (o: Json) => PublicKeyCredentialRequestOptions;
};

function creationOptions(o: Json): PublicKeyCredentialCreationOptions {
  const PKC = window.PublicKeyCredential as JsonAware;
  if (PKC.parseCreationOptionsFromJSON) return PKC.parseCreationOptionsFromJSON(o);
  const user = o.user as Json;
  return {
    ...(o as object),
    challenge: fromB64url(String(o.challenge)),
    user: { ...(user as object), id: fromB64url(String(user.id)) },
    excludeCredentials: descriptors(o.excludeCredentials),
  } as PublicKeyCredentialCreationOptions;
}

function requestOptions(o: Json): PublicKeyCredentialRequestOptions {
  const PKC = window.PublicKeyCredential as JsonAware;
  if (PKC.parseRequestOptionsFromJSON) return PKC.parseRequestOptionsFromJSON(o);
  return {
    ...(o as object),
    challenge: fromB64url(String(o.challenge)),
    allowCredentials: descriptors(o.allowCredentials),
  } as PublicKeyCredentialRequestOptions;
}

function credentialJson(cred: PublicKeyCredential): Json {
  const withJson = cred as PublicKeyCredential & { toJSON?: () => Json };
  if (typeof withJson.toJSON === "function") return withJson.toJSON();
  const r = cred.response as AuthenticatorAttestationResponse & AuthenticatorAssertionResponse;
  const response: Json = { clientDataJSON: toB64url(r.clientDataJSON) };
  if ("attestationObject" in r && r.attestationObject) {
    response.attestationObject = toB64url(r.attestationObject);
    response.transports = typeof r.getTransports === "function" ? r.getTransports() : [];
  } else {
    response.authenticatorData = toB64url(r.authenticatorData);
    response.signature = toB64url(r.signature);
    response.userHandle = toB64url(r.userHandle);
  }
  return {
    id: cred.id,
    rawId: toB64url(cred.rawId),
    type: cred.type,
    response,
    clientExtensionResults: cred.getClientExtensionResults?.() ?? {},
    authenticatorAttachment: cred.authenticatorAttachment ?? undefined,
  };
}

/** Plain-language message for the browser's WebAuthn errors (cancelled, timed out, not allowed here...). */
export function passkeyErrorMessage(e: unknown): string | null {
  const name = e instanceof DOMException ? e.name : "";
  if (name === "NotAllowedError" || name === "AbortError") return null; // the person cancelled: say nothing
  if (name === "InvalidStateError") return "This device already has a passkey for your account.";
  if (name === "SecurityError") return "Passkeys aren't available on this address. Use the app's normal web address.";
  if (name === "NotSupportedError") return "This browser or device can't create passkeys.";
  return e instanceof Error ? e.message : "The passkey didn't work. Try again.";
}

/** Create a passkey from registration options; returns the credential JSON for the server. */
export async function createPasskey(options: Json): Promise<Json> {
  const cred = (await navigator.credentials.create({ publicKey: creationOptions(options) })) as PublicKeyCredential | null;
  if (!cred) throw new DOMException("No passkey was created.", "NotAllowedError");
  return credentialJson(cred);
}

/** Ask the browser for one of this site's passkeys; returns the assertion JSON for the server. */
export async function getPasskey(options: Json): Promise<Json> {
  const cred = (await navigator.credentials.get({ publicKey: requestOptions(options) })) as PublicKeyCredential | null;
  if (!cred) throw new DOMException("No passkey was chosen.", "NotAllowedError");
  return credentialJson(cred);
}

// Security keys in the browser (WebAuthn): turns the options of the server into what
// navigator.credentials wants and the answer back into JSON. Binary values are base64url.

import { ApiError, api } from "./api";

export interface KeyChallenge {
  id: string;
  options: Record<string, unknown>;
}

/** Sent with changes that must be confirmed (password, key or recovery code). */
export interface Confirmation {
  password?: string;
  challenge_id?: string;
  credential?: unknown;
  recovery_code?: string;
}

export function decode(text: string): Uint8Array<ArrayBuffer> {
  const plain = atob(text.replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(plain, (c) => c.charCodeAt(0));
}

export function encode(buffer: ArrayBuffer): string {
  const plain = String.fromCharCode(...new Uint8Array(buffer));
  return btoa(plain).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function decodeIds(list: unknown): PublicKeyCredentialDescriptor[] {
  return ((list as { id: string }[] | undefined) ?? []).map((key) => ({ ...key, id: decode(key.id) }) as unknown as PublicKeyCredentialDescriptor);
}

/** Runs a call of navigator.credentials; its errors get a code with a translated text. */
async function ask(call: () => Promise<Credential | null>): Promise<PublicKeyCredential> {
  if (!window.PublicKeyCredential) throw new ApiError(0, "No WebAuthn", "key_unsupported");
  try {
    const credential = await call();
    if (credential) return credential as PublicKeyCredential;
  } catch (exc) {
    const name = (exc as { name?: string } | null)?.name ?? "";
    const code = name === "InvalidStateError" ? "key_known" : name === "SecurityError" ? "key_unsupported" : "key_cancelled";
    throw new ApiError(0, name, code);
  }
  throw new ApiError(0, "No credential", "key_cancelled");
}

export async function createKey({ options }: KeyChallenge): Promise<unknown> {
  const user = options.user as { id: string };
  const publicKey = {
    ...options,
    challenge: decode(options.challenge as string),
    user: { ...user, id: decode(user.id) },
    excludeCredentials: decodeIds(options.excludeCredentials),
  } as unknown as PublicKeyCredentialCreationOptions;
  const credential = await ask(() => navigator.credentials.create({ publicKey }));
  const response = credential.response as AuthenticatorAttestationResponse;
  return {
    id: encode(credential.rawId),
    rawId: encode(credential.rawId),
    type: credential.type,
    response: {
      clientDataJSON: encode(response.clientDataJSON),
      attestationObject: encode(response.attestationObject),
      transports: response.getTransports?.() ?? [],
    },
  };
}

/** Asks for one of the user's keys and returns its answer for the next change. */
export async function confirmWithKey(): Promise<Confirmation> {
  const { id, options } = await api<KeyChallenge>("/me/second-factor/challenge", { method: "POST" });
  const publicKey = {
    ...options,
    challenge: decode(options.challenge as string),
    allowCredentials: decodeIds(options.allowCredentials),
  } as unknown as PublicKeyCredentialRequestOptions;
  const credential = await ask(() => navigator.credentials.get({ publicKey }));
  const response = credential.response as AuthenticatorAssertionResponse;
  return {
    challenge_id: id,
    credential: {
      id: encode(credential.rawId),
      rawId: encode(credential.rawId),
      type: credential.type,
      response: {
        clientDataJSON: encode(response.clientDataJSON),
        authenticatorData: encode(response.authenticatorData),
        signature: encode(response.signature),
      },
    },
  };
}

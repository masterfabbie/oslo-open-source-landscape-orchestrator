import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "./api";
import { errorMessage } from "./forms";
import { createKey, decode, encode } from "./webauthn";

const OPTIONS = { challenge: "AQID", user: { id: "MQ", name: "olga" }, rp: { id: "localhost" } };

function browser(create: (options: CredentialCreationOptions) => Promise<unknown>) {
  vi.stubGlobal("PublicKeyCredential", class {});
  vi.stubGlobal("navigator", { credentials: { create } });
}

afterEach(() => vi.unstubAllGlobals());

describe("webauthn", () => {
  it("encodes binary values as base64url without padding", () => {
    const bytes = new Uint8Array([251, 255, 254, 0, 1]);
    expect(encode(bytes.buffer)).toBe("-__-AAE");
    expect([...decode("-__-AAE")]).toEqual([...bytes]);
  });

  it("creates a key and returns its answer as JSON", async () => {
    let asked: PublicKeyCredentialCreationOptions | undefined;
    const buffer = (...values: number[]) => new Uint8Array(values).buffer;
    browser(async (options) => {
      asked = options.publicKey;
      return { rawId: buffer(9), type: "public-key", response: { clientDataJSON: buffer(1), attestationObject: buffer(2), getTransports: () => ["usb"] } };
    });
    const answer = await createKey({ id: "c", options: { ...OPTIONS, excludeCredentials: [{ type: "public-key", id: "BA" }] } });
    expect([...(asked?.challenge as Uint8Array)]).toEqual([1, 2, 3]);
    expect([...(asked?.excludeCredentials?.[0].id as Uint8Array)]).toEqual([4]);
    expect(answer).toEqual({ id: "CQ", rawId: "CQ", type: "public-key", response: { clientDataJSON: "AQ", attestationObject: "Ag", transports: ["usb"] } });
  });

  it.each([
    ["InvalidStateError", "key_known"],
    ["SecurityError", "key_unsupported"],
    ["NotAllowedError", "key_cancelled"],
  ])("explains %s", async (name, code) => {
    browser(() => Promise.reject(new DOMException("x", name)));
    const error = await createKey({ id: "c", options: OPTIONS }).catch((exc: unknown) => exc);
    expect((error as ApiError).code).toBe(code);
    expect(errorMessage(error, (key) => `<${key}>`)).toBe(`<error.${code}>`);
  });

  it("says when the browser has no WebAuthn", async () => {
    const error = await createKey({ id: "c", options: OPTIONS }).catch((exc: unknown) => exc);
    expect((error as ApiError).code).toBe("key_unsupported");
  });
});

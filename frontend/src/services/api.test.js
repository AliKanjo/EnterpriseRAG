import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, errorMessage, request, setToken, setUnauthorizedHandler } from "./api";

afterEach(() => {
  vi.restoreAllMocks();
  setToken(null);
});

const json = (status, body) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("errorMessage", () => {
  it("reads plain and validation errors", () => {
    expect(errorMessage({ detail: "Document not found." }, 404)).toBe("Document not found.");
    expect(errorMessage({ detail: [{ loc: ["body", "question"], msg: "too short" }] }, 422)).toBe("question: too short");
    expect(errorMessage(null, 500)).toBe("Request failed (500).");
  });
});

describe("request", () => {
  it("sends the token and parses JSON", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(json(200, { ok: true }));
    setToken("abc");
    expect(await request("/auth/me")).toEqual({ ok: true });
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe("Bearer abc");
  });

  it("logs out on 401 and raises ApiError", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(json(401, { detail: "Not authenticated." }));
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    setToken("expired");
    await expect(request("/auth/me")).rejects.toEqual(new ApiError(401, "Not authenticated."));
    expect(handler).toHaveBeenCalled();
    expect(sessionStorage.getItem("rag_token")).toBeNull();
  });

  it("reports network failures clearly", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));
    await expect(request("/health")).rejects.toThrow("Cannot reach the server");
  });

  it("sends login as an OAuth2 form", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(json(200, { access_token: "t" }));
    await api.login("a@b.c", "pw");
    const body = fetchMock.mock.calls[0][1].body;
    expect(body).toBeInstanceOf(URLSearchParams);
    expect(body.get("username")).toBe("a@b.c");
  });

  it("only includes optional chat fields when set", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(json(200, {}));
    await api.ask("How many days?", null, null);
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ question: "How many days?" });
  });
});

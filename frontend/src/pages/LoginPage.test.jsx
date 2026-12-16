import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { setToken } from "../services/api";
import { AuthProvider } from "../services/auth";
import LoginPage from "./LoginPage";

afterEach(() => {
  vi.restoreAllMocks();
  setToken(null);
});

function renderLogin() {
  render(
    <MemoryRouter initialEntries={["/login"]}>
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/" element={<p>Chat page</p>} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  );
}

const json = (status, body) => new Response(JSON.stringify(body), { status });

// The page first asks for the demo login; every test answers that call with `demo`.
function mockServer(loginResponse, demo = {}) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (url) =>
    String(url).endsWith("/auth/demo-login") ? json(200, demo) : loginResponse(),
  );
}

it("shows the server's error for a wrong password", async () => {
  mockServer(() => json(401, { detail: "Incorrect e-mail or password." }));
  renderLogin();
  await userEvent.type(screen.getByLabelText("E-mail"), "a@acme.example");
  await userEvent.type(screen.getByLabelText("Password"), "wrong");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect e-mail or password.");
});

it("goes to the chat after a successful login", async () => {
  mockServer(() =>
    json(200, { access_token: "t", user: { id: 1, email: "a@acme.example", full_name: "A", role: "employee" } }),
  );
  renderLogin();
  await userEvent.type(screen.getByLabelText("E-mail"), "a@acme.example");
  await userEvent.type(screen.getByLabelText("Password"), "Right-Pass-123");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByText("Chat page")).toBeInTheDocument();
  expect(sessionStorage.getItem("rag_token")).toBe("t");
});

it("offers the demo login when the server publishes one", async () => {
  const fetch = mockServer(
    () => json(200, { access_token: "t", user: { id: 2, email: "demo@acme.example", full_name: "D", role: "employee" } }),
    { email: "demo@acme.example", password: "Demo-Pass-123" },
  );
  renderLogin();
  expect(await screen.findByText(/demo@acme.example \/ Demo-Pass-123/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Fill in" }));
  expect(screen.getByLabelText("E-mail")).toHaveValue("demo@acme.example");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByText("Chat page")).toBeInTheDocument();
  const body = fetch.mock.calls.find(([url]) => String(url).endsWith("/auth/login"))[1].body;
  expect(body.get("password")).toBe("Demo-Pass-123");
});

it("shows no demo box when the server has none", async () => {
  mockServer(() => json(401, {}));
  renderLogin();
  await screen.findByLabelText("E-mail");
  await new Promise((r) => setTimeout(r, 0));
  expect(screen.queryByText(/Try the demo/)).not.toBeInTheDocument();
});

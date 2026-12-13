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

it("shows the server's error for a wrong password", async () => {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(json(401, { detail: "Incorrect e-mail or password." }));
  renderLogin();
  await userEvent.type(screen.getByLabelText("E-mail"), "a@acme.example");
  await userEvent.type(screen.getByLabelText("Password"), "wrong");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect e-mail or password.");
});

it("goes to the chat after a successful login", async () => {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(
    json(200, { access_token: "t", user: { id: 1, email: "a@acme.example", full_name: "A", role: "employee" } }),
  );
  renderLogin();
  await userEvent.type(screen.getByLabelText("E-mail"), "a@acme.example");
  await userEvent.type(screen.getByLabelText("Password"), "Right-Pass-123");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByText("Chat page")).toBeInTheDocument();
  expect(sessionStorage.getItem("rag_token")).toBe("t");
});

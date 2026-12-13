import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import AnswerCard from "./AnswerCard";

const citation = (overrides = {}) => ({
  source_id: "S1",
  chunk_id: "doc_a_c0001",
  document: "HR_Policy_2026.txt",
  document_id: "doc_a",
  page: 12,
  section: "4.2 Annual Leave",
  quote: "20 working days of annual leave",
  effective_date: "2026-01-01",
  status: "active",
  ...overrides,
});

const supported = {
  status: "answered",
  answer: "Full-time employees get 20 days. Leave starts after probation.",
  claims: [
    { text: "Full-time employees get 20 days.", citations: [citation()] },
    { text: "Leave starts after probation.", citations: [citation({ chunk_id: "doc_a_c0002", quote: "after the probation period" })] },
  ],
  citations: [citation(), citation({ chunk_id: "doc_a_c0002", quote: "after the probation period" })],
  conflicts: [],
  warnings: [],
  explanation: null,
  sources: [{ source_id: "S1", chunk_id: "doc_a_c0001", document: "HR_Policy_2026.txt", page: 12, section: "4.2 Annual Leave", score: 0.81, rerank_score: null }],
  steps: ["validate", "retrieve", "respond"],
};

afterEach(() => vi.restoreAllMocks());

describe("AnswerCard", () => {
  it("shows a supported answer with numbered citations and quotes", () => {
    render(<AnswerCard answer={supported} messageId={5} />);
    expect(screen.getByText("Supported")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Source 1" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Source 2" })).toBeInTheDocument();
    const first = document.getElementById("cite-1");
    expect(within(first).getByText("HR_Policy_2026.txt")).toBeInTheDocument();
    expect(within(first).getByText(/Page 12 · 4.2 Annual Leave · effective 2026-01-01/)).toBeInTheDocument();
    expect(within(first).getByText("“20 working days of annual leave”")).toBeInTheDocument();
  });

  it("highlights a citation when its chip is clicked", async () => {
    Element.prototype.scrollIntoView = vi.fn();
    render(<AnswerCard answer={supported} messageId={5} />);
    await userEvent.click(screen.getByRole("button", { name: "Source 2" }));
    expect(document.getElementById("cite-2")).toHaveClass("citation-highlight");
  });

  it("shows a refusal without sources", () => {
    const refused = { ...supported, status: "insufficient_evidence", answer: null, claims: [], citations: [],
      explanation: "I couldn't find sufficient evidence in the available company documents." };
    render(<AnswerCard answer={refused} messageId={6} />);
    expect(screen.getByText("Insufficient evidence")).toBeInTheDocument();
    expect(screen.getByText(/couldn't find sufficient evidence/)).toBeInTheDocument();
    expect(screen.queryByText("Supporting sources")).not.toBeInTheDocument();
    expect(screen.queryByText("Copy answer")).not.toBeInTheDocument();
  });

  it("shows warnings, conflicts and superseded sources", () => {
    const answer = {
      ...supported,
      citations: [citation({ status: "superseded", document: "HR_Policy_2024.txt" })],
      claims: [{ text: "Old rule.", citations: [citation({ status: "superseded", document: "HR_Policy_2024.txt" })] }],
      warnings: ["HR_Policy_2024.txt is marked as superseded; information from it may be outdated."],
      conflicts: [{ description: "Remote days per week differ", sources: [
        { source_id: "S1", document: "HR_Policy_2026.txt", document_id: "a", effective_date: "2026-01-01", status: "active" },
        { source_id: "S2", document: "Remote_Work_Guidelines_2026.txt", document_id: "b", effective_date: "2026-03-01", status: "active" },
      ] }],
    };
    render(<AnswerCard answer={answer} messageId={7} />);
    expect(screen.getByText(/marked as superseded/)).toBeInTheDocument();
    expect(screen.getByText("Conflicting sources")).toBeInTheDocument();
    expect(screen.getByText("Remote days per week differ")).toBeInTheDocument();
    expect(screen.getAllByText("Superseded").length).toBeGreaterThan(0);
  });

  it("sends feedback", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(null, { status: 204 }));
    render(<AnswerCard answer={supported} messageId={9} />);
    await userEvent.click(screen.getByRole("button", { name: "Helpful" }));
    expect(fetchMock).toHaveBeenCalledWith("/api/chat/messages/9/feedback", expect.objectContaining({ method: "POST" }));
    expect(screen.getByRole("button", { name: "Helpful" })).toHaveAttribute("aria-pressed", "true");
  });
});

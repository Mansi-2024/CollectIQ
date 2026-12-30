import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "@/features/auth/AuthContext";
import { DemoWorkspaceBanner, LoadDemoWorkspaceCard } from "@/features/demo/DemoWorkspaceControls";

describe("Hackathon Demo Workspace Controls", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it("renders Load Demo Workspace button with exact copy when enabled and allowed", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/demo/status")) {
        return new Response(
          JSON.stringify({
            enabled: true,
            allowlist_configured: true,
            is_allowed: true,
            is_current_org_demo: false,
            has_demo_workspace: false,
            demo_organization_id: null,
            demo_organization_name: null,
            files: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <AuthProvider>
            <LoadDemoWorkspaceCard />
          </AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Load Demo Workspace/i })).toBeInTheDocument();
    });
    expect(
      screen.getByText(
        /Explore CollectIQ with realistic sample invoices, customers, payments and collection scenarios\./i,
      ),
    ).toBeInTheDocument();
  });

  it("shows Demo workspace · Sample data banner for demo organization", async () => {
    localStorage.setItem("collectiq_access_token", "fake-token");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) {
        return new Response(
          JSON.stringify({
            user: { id: "u1", email: "demo@example.com", full_name: "Demo Owner" },
            organization: {
              id: "org-demo",
              name: "Sahyadri Precision Components",
              legal_name: "Sahyadri Precision Components Pvt Ltd",
              gstin: "27AABCS0000A1Z5",
              default_currency: "INR",
              timezone: "Asia/Kolkata",
              default_credit_terms_days: 30,
              is_demo: true,
              available_cash: "320000.00",
            },
            role: "owner",
            memberships: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/api/v1/demo/status")) {
        return new Response(
          JSON.stringify({
            enabled: true,
            allowlist_configured: true,
            is_allowed: true,
            is_current_org_demo: true,
            has_demo_workspace: true,
            demo_organization_id: "org-demo",
            demo_organization_name: "Sahyadri Precision Components",
            files: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <AuthProvider>
            <DemoWorkspaceBanner />
          </AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText(/Demo workspace · Sample data/i)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /Reset Demo Data/i })).toBeInTheDocument();
    });
  });

  it("renders Explore Demo Workspace CTA in all_authenticated mode", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/demo/status")) {
        return new Response(
          JSON.stringify({
            enabled: true,
            access_mode: "all_authenticated",
            allowlist_configured: false,
            is_allowed: true,
            is_current_org_demo: false,
            has_demo_workspace: false,
            demo_organization_id: null,
            demo_organization_name: null,
            files: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <AuthProvider>
            <LoadDemoWorkspaceCard compact />
          </AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Explore Demo Workspace/i })).toBeInTheDocument();
    });
  });
});

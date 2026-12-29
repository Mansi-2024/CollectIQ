---
name: collectiq-ui-system
description: >-
  Use this skill whenever building, styling, reviewing, or refactoring CollectIQ's
  React frontend, design tokens, Tailwind theme, layouts, navigation, dashboards,
  financial data tables, forms, authentication screens, charts, empty/loading/error
  states, accessibility, and responsive breakpoints. Enforces the blue-first fintech
  visual identity and prevents generic AI dashboard slop.
---

# CollectIQ UI Design System

CollectIQ uses **BLUE** as its primary brand colour.
**Never use green as the primary branding, CTA, or dominant navigation colour.**
Green (`#16A34A`) is strictly reserved for positive semantic states (e.g., paid invoices,
successful payments, kept commitments).

## Visual Direction (Reference-Inspired, Not Copied)

- **Public marketing website**: Inspired by **RazorpayX** (crisp blue-white fintech
  authority, clear navigation, confident CTAs) and **Tesorio** (selective dark navy
  `#0F172A` editorial sections, sharp typography, AI-agent positioning).
- **Authentication screens**: Inspired by **Float** (clean split-screen layout, spacious
  forms, restrained presentation, clear trust context).
- **Internal workspace**: Inspired by **Agicap** (clear cash-flow charts, disciplined
  financial layout) and **Chaser** (practical receivables tables, workflow-first actions).

Do NOT copy proprietary logos, trademarks, copy, or exact layouts from reference products.

## Colour Tokens

| Token | Hex | CSS Variable | Usage |
| :--- | :--- | :--- | :--- |
| Primary Blue | `#2563EB` | `--color-primary` | Brand actions, primary buttons, active links, key focus rings |
| Primary Hover | `#1D4ED8` | `--color-primary-hover` | Hover/active state for primary blue controls |
| Secondary Blue | `#60A5FA` | `--color-primary-light` | Secondary chart series, subtle highlights |
| Light Blue | `#EFF6FF` | `--color-primary-tint` | Active nav pill, subtle info banners, selected row tint |
| Dark Navy | `#0F172A` | `--color-navy` | High-contrast dark sections, sidebar accents if used, strong headers |
| Main Background | `#FFFFFF` | `--color-bg-main` | Primary content cards, tables, modals, forms |
| Secondary Background | `#F8FAFC` | `--color-bg-subtle` | Workspace canvas, table headers, subtle containers |
| Primary Text | `#111827` | `--color-text-primary` | Headings, table primary cells, financial figures |
| Secondary Text | `#64748B` | `--color-text-secondary` | Labels, helper text, metadata, captions |
| Border | `#E2E8F0` | `--color-border` | Hairline dividers, table borders, input outlines |
| Success | `#16A34A` | `--color-success` | Paid status, payment reconciled, positive delta ONLY |
| Warning | `#D97706` | `--color-warning` | At-risk, due soon, partial payment, pending approval |
| Danger | `#DC2626` | `--color-danger` | Overdue critical, broken commitment, open dispute, errors |

## Typography

- **Headings**: `Manrope` (weights 600, 700, 800; tight tracking on large headings).
- **Body & UI**: `Inter` (weights 400, 500, 600).
- **Financial numbers**: Always apply `font-variant-numeric: tabular-nums;` (`tabular-nums`)
  on currency columns, aging figures, DPD, percentages, and chart KPIs so digits align vertically.
- Format INR cleanly (`₹12,45,000` / `₹12,45,000.00`). Right-align numeric columns in tables.

## Anti-Slop Design Rules

1. No generic glowing gradients, purple/neon blobs, or glassmorphism cards.
2. No decorative cards without a concrete business decision or workflow attached.
3. No meaningless placeholder metrics, fake sparklines, or vanity counters.
4. No excessive icons beside every label—use Lucide icons purposefully for navigation,
   status clarity, and actions.
5. Keep border radii restrained (`rounded-md` / `rounded-lg`, e.g., 6px–8px for controls
   and cards; avoid oversized `rounded-3xl` bubbles everywhere).
6. Prefer crisp borders (`1px solid #E2E8F0`) and subtle surface separation over heavy
   drop shadows.
7. Prefer **structured, scannable data tables** over card grids for invoices, customers,
   payments, disputes, and commitments.
8. Every interactive button, filter, tab, and link MUST perform a real action—no dead
   placeholder controls in completed features.

## Layout & Navigation Standards

- Clear, consistent left sidebar (collapsible on tablet/mobile drawer) with crisp active
  indicator (`#EFF6FF` bg + `#2563EB` text/indicator).
- Compact top header with page title, contextual search/action bar, and account controls.
- Respect responsive breakpoints: desktop (`>= 1280px`), laptop (`1024px`), tablet
  (`768px`), mobile (`375px`). Tables scroll horizontally inside a bordered container
  with sticky primary column when needed rather than overflowing the viewport.

## Required UI States

Every data-driven screen and async action MUST implement all four states cleanly:
1. **Loading**: Structural skeleton matching the table/chart layout (avoid full-page spinner flashes).
2. **Empty**: Clear explanation of *why* it is empty + single primary blue CTA (e.g., "Import Tally/CSV Invoices").
3. **Error**: Honest, actionable error message with retry option (never swallow API failures or show fake success).
4. **Success**: Subtle confirmation toast/inline feedback after confirmed backend completion.

## Accessibility & Keyboard Standards

- WCAG AA contrast (`>= 4.5:1` for body text, `>= 3:1` for large text and UI controls).
- Semantic HTML (`<main>`, `<nav>`, `<table>`, `<th>`, `<button>`—never clickable `<div>`).
- Visible keyboard focus rings (`focus-visible:ring-2 focus-visible:ring-blue-600`).
- Proper `<label>` associations and `aria-describedby` error messages on all forms
  (React Hook Form + Zod).
- Status badges MUST include text labels, not colour dots alone.

## Testing Expectations

- Component tests (Vitest + React Testing Library) covering loading, empty, error,
  populated states, form validation, and keyboard interaction.
- End-to-end tests (Playwright) covering critical user journeys across desktop and
  mobile viewports with zero console errors or horizontal overflow.
- Check contrast and focus order before marking UI screens complete.

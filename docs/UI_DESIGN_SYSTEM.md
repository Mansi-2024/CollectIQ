# CollectIQ UI Design System

> **Status:** `Configured` (Design tokens, Tailwind CSS theme, typography, and minimal shell configured in Phase 1; full screens are `Planned` for Prompts 2–3.)

This document supersedes any previous green-primary design instructions. **Blue (`#2563EB`) is CollectIQ's primary brand colour.** Green (`#16A34A`) is strictly reserved for positive semantic states (e.g., paid invoices, reconciled payments).

## 1. Visual Reference Direction (Inspiration Only — Never Copy)

- **Public Website:** Inspired by **RazorpayX** (blue-white fintech authority, confident CTAs) and **Tesorio** (selective dark navy `#0F172A` editorial contrast, AI-agent positioning).
- **Authentication:** Inspired by **Float** (clean split-screen layout, spacious forms, restrained UI).
- **Internal Workspace:** Inspired by **Agicap** (crisp cash-flow charts and financial clarity) and **Chaser** (workflow-focused receivables tables).

## 2. Colour Tokens

| Token | Hex | CSS Variable | Purpose |
| :--- | :--- | :--- | :--- |
| Primary Blue | `#2563EB` | `--color-primary` | Brand CTAs, active nav, primary links, focus rings |
| Primary Hover | `#1D4ED8` | `--color-primary-hover` | Hover / active states |
| Secondary Blue | `#60A5FA` | `--color-primary-light` | Secondary chart series, subtle highlights |
| Light Blue | `#EFF6FF` | `--color-primary-tint` | Active nav background, selected row tint, info panels |
| Dark Navy | `#0F172A` | `--color-navy` | High-contrast dark sections and brand accents |
| Main Background | `#FFFFFF` | `--color-bg-main` | Primary surfaces, tables, forms, modals |
| Secondary Background | `#F8FAFC` | `--color-bg-subtle` | App canvas, table headers, subtle sections |
| Primary Text | `#111827` | `--color-text-primary` | Headings, primary copy, financial totals |
| Secondary Text | `#64748B` | `--color-text-secondary` | Labels, metadata, helper text |
| Border | `#E2E8F0` | `--color-border` | Hairline borders, dividers, input outlines |
| Success | `#16A34A` | `--color-success` | Paid/reconciled/positive delta ONLY |
| Warning | `#D97706` | `--color-warning` | At-risk, due soon, partial payment, pending approval |
| Danger | `#DC2626` | `--color-danger` | Critical overdue, broken commitment, open dispute, error |

## 3. Typography

- **Headings:** `Manrope` (600, 700, 800)
- **Body / UI:** `Inter` (400, 500, 600)
- **Financial Figures:** `tabular-nums` (`font-variant-numeric: tabular-nums;`) with right-aligned currency columns and Indian numbering (`₹12,45,000.00`).

## 4. Core Component & Layout Principles

- Crisp `1px` borders (`#E2E8F0`), restrained border radius (`6px–8px`), minimal shadows.
- No glowing gradients, decorative AI filler cards, vanity statistics, or placeholder buttons.
- Structured data tables preferred over card grids for invoices, customers, payments, disputes, and commitments.
- Mandatory async UI states on every data view: **Loading** (skeleton), **Empty** (clear next action), **Error** (honest message + retry), **Success**.

## 5. Accessibility & Responsiveness

- WCAG AA contrast (`>= 4.5:1` text, `>= 3:1` UI elements).
- Semantic HTML landmarks, keyboard focus rings (`focus-visible`), labeled form controls with `aria-describedby` errors.
- Status badges always carry explicit text labels (never colour alone).
- Verified responsive breakpoints: `1280px+` desktop, `1024px` laptop, `768px` tablet, `375px` mobile.

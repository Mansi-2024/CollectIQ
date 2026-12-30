export interface PaginationMeta {
  total: number;
  limit: number;
  offset: number;
}

export interface PaginatedResponse<T> {
  items: T[];
  pagination: PaginationMeta;
}

export interface OrganizationSummary {
  id: string;
  name: string;
  legal_name: string | null;
  gstin: string | null;
  default_currency: string;
  timezone: string;
  default_credit_terms_days: number;
  is_demo?: boolean;
  demo_key?: string | null;
  available_cash?: string | null;
}

export interface DemoFileItem {
  filename: string;
  label: string;
  category: string;
  media_type: string;
  description: string;
}

export interface DemoStatusResponse {
  enabled: boolean;
  access_mode?: "restricted" | "all_authenticated";
  allowlist_configured: boolean;
  is_allowed: boolean;
  is_current_org_demo: boolean;
  has_demo_workspace: boolean;
  demo_organization_id: string | null;
  demo_organization_name: string | null;
  files: DemoFileItem[];
}

export interface DemoWorkspaceResponse {
  created: boolean;
  auth: AuthResponse;
  summary: {
    organization_id: string;
    organization_name: string;
    is_demo: boolean;
    counts: Record<string, number>;
    financials: {
      currency: string;
      total_outstanding: string;
      total_overdue: string;
      available_cash: string;
      upcoming_salary_obligation: string;
      aging_reconciled: boolean;
      open_invoices_count: number;
      overdue_invoices_count: number;
    };
    intelligence: {
      predictiq_status: string;
      invoices_scored: number;
      drift_alerts_count: number | null;
      cashiq_forecast: {
        total_expected_inflow: string;
        total_upcoming_obligations: string;
        projected_net_position: string;
        no_double_counting_verified: boolean;
      } | null;
    };
  };
}

export interface UserSummary {
  id: string;
  email: string;
  full_name: string;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: UserSummary;
  organization: OrganizationSummary;
  role: string;
}

export interface MeResponse {
  user: UserSummary;
  organization: OrganizationSummary;
  role: string;
  memberships: Array<{ organization: OrganizationSummary; role: string }>;
}

export interface CustomerItem {
  id: string;
  organization_id: string;
  display_name: string;
  legal_name: string | null;
  gstin: string | null;
  pan: string | null;
  email: string | null;
  phone_e164: string | null;
  state_code: string | null;
  credit_terms_days: number;
  credit_limit: string | null;
  notes: string | null;
  is_active: boolean;
  open_invoices_count: number;
  outstanding_balance: string;
  overdue_balance: string;
  created_at: string;
  updated_at: string;
}

export interface InvoiceItem {
  id: string;
  organization_id: string;
  customer_id: string;
  customer_name: string;
  invoice_number: string;
  invoice_date: string;
  due_date: string;
  currency: string;
  subtotal_amount: string;
  cgst_amount: string;
  sgst_amount: string;
  igst_amount: string;
  tax_amount: string;
  total_amount: string;
  credit_notes_amount: string;
  tds_deducted_amount: string;
  paid_amount: string;
  outstanding_amount: string;
  status: string;
  effective_status: string;
  days_past_due: number;
  aging_bucket: string;
  source: string;
  external_reference: string | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface PaymentAllocationItem {
  id: string;
  payment_id: string;
  invoice_id: string;
  invoice_number: string;
  allocated_amount: string;
  status: string;
  reversed_at: string | null;
  reversal_reason: string | null;
  created_at: string;
}

export interface PaymentItem {
  id: string;
  organization_id: string;
  customer_id: string;
  customer_name: string;
  payment_date: string;
  amount: string;
  allocated_amount: string;
  unallocated_amount: string;
  currency: string;
  payment_mode: string;
  reference_number: string | null;
  status: string;
  notes: string | null;
  reversed_at: string | null;
  reversal_reason: string | null;
  allocations: PaymentAllocationItem[];
  created_at: string;
}

export interface AgingBucketSummary {
  bucket: string;
  label: string;
  invoice_count: number;
  amount: string;
}

export interface ReceivablesOverview {
  as_of_date: string;
  timezone: string;
  currency: string;
  total_customers: number;
  open_invoices_count: number;
  overdue_invoices_count: number;
  total_outstanding: string;
  total_overdue: string;
  total_collected_mtd: string;
  total_unallocated_payments: string;
  aging_buckets: AgingBucketSummary[];
  aging_reconciled: boolean;
}

export interface ImportJobItem {
  id: string;
  organization_id: string;
  file_name: string;
  file_type: string;
  file_hash_sha256: string | null;
  import_type: string;
  source_preset: string;
  status: string;
  sheet_names: string[];
  selected_sheet: string | null;
  detected_headers: string[];
  column_mapping: Record<string, string>;
  mapping_confidence: Record<string, string>;
  total_rows: number;
  valid_rows: number;
  duplicate_rows: number;
  warning_rows: number;
  error_rows: number;
  preview_rows: Array<Record<string, unknown>>;
  validation_errors: Array<{ row: number; severity?: string; field: string; message: string }>;
  extracted_pdf_fields: {
    page_count?: number;
    fields?: Record<string, string>;
    field_confidence?: Record<string, string>;
  } | null;
  committed_summary: {
    import_type?: string;
    customers_created?: number;
    customers_matched?: number;
    invoices_created?: number;
    invoices_skipped_duplicate?: number;
    payments_created?: number;
    matched_allocations?: number;
    manual_review_count?: number;
    skipped_duplicates?: number;
    validation_errors_count?: number;
  } | null;
  ocr_used: boolean;
  ocr_available: boolean;
  is_duplicate_file: boolean;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface AuditLogItem {
  id: string;
  actor_type: string;
  actor_id: string | null;
  action: string;
  entity_type: string;
  entity_id: string | null;
  request_id: string | null;
  before_summary: Record<string, unknown> | null;
  after_summary: Record<string, unknown> | null;
  created_at: string;
}

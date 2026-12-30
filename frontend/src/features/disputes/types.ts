export interface DisputeSummaryKPIs {
  open_issues_count: number;
  amount_under_dispute: string;
  eligible_for_recovery: string;
  waiting_for_customer_count: number;
}

export interface DisputeListItem {
  id: string;
  customer_id: string;
  customer_name: string;
  invoice_id: string | null;
  invoice_number: string | null;
  invoice_outstanding: string | null;
  category: string;
  categories: string[];
  description: string;
  disputed_amount: string | null;
  confirmed_disputed_amount: string | null;
  eligible_collection_amount: string | null;
  disputed_quantity: string | null;
  priority: string;
  status: string;
  status_label: string;
  pause_reminders: boolean;
  partial_recovery_authorized: boolean;
  evidence_count: number;
  has_pending_approval: boolean;
  age_days: number;
  resolution_notes: string | null;
  last_activity_at: string;
  created_at: string;
}

export interface DisputeListResponse {
  summary: DisputeSummaryKPIs;
  total: number;
  page: number;
  limit: number;
  items: DisputeListItem[];
}

export interface InvoiceLineItemDto {
  id: string;
  line_number: number;
  description: string;
  quantity: string;
  unit: string;
  unit_price: string;
  discount_pct: string;
  discount_amount: string;
  tax_rate_pct: string;
  tax_amount: string;
  final_line_amount: string;
  delivered_quantity: string | null;
}

export interface DisputeEvidenceItem {
  id: string;
  checklist_key: string;
  original_filename: string;
  mime_type: string;
  file_size_bytes: number;
  uploaded_by_type: string;
  description: string | null;
  is_customer_visible: boolean;
  is_synthetic: boolean;
  created_at: string;
}

export interface DisputeChecklist {
  category: string;
  total_items: number;
  received_count: number;
  progress_label: string;
  items: Array<{ key: string; label: string; required: boolean; received: boolean }>;
}

export interface DisputeRecommendation {
  option_type: string;
  label: string;
  reason: string;
  evidence_available: string[];
  evidence_required: string[];
  potentially_recoverable_amount: string | null;
  cash_flow_impact_summary: string;
  requires_approval: boolean;
  uncertainty_note: string;
}

export interface DisputeProposal {
  id: string;
  option_type: string;
  title: string;
  proposed_immediate_payment: string | null;
  estimated_replacement_cost: string | null;
  estimated_transport_cost: string | null;
  estimated_inspection_cost: string | null;
  proposed_adjustment_amount: string | null;
  expected_resolution_date: string | null;
  customer_agreed_payment_date: string | null;
  rationale: string | null;
  status: string;
  is_customer_visible: boolean;
  customer_response_note: string | null;
  version: number;
  created_at: string;
}

export interface DisputeComm {
  id: string;
  language: string;
  tone: string;
  subject: string | null;
  body_text: string;
  provider_name: string;
  status: string;
  approval_request_id: string | null;
  created_at: string;
}

export interface DisputeTimelineEvent {
  id: string;
  actor_type: string;
  actor_name: string;
  source: string;
  event_type: string;
  from_status: string | null;
  to_status: string | null;
  amount: string | null;
  summary: string;
  is_customer_visible: boolean;
  created_at: string;
}

export interface DisputeDetail {
  id: string;
  customer_id: string;
  customer_name: string;
  invoice_id: string | null;
  invoice_number: string | null;
  invoice_status: string | null;
  invoice_due_date: string | null;
  invoice_days_overdue: number;
  category: string;
  categories: string[];
  description: string;
  priority: string;
  status: string;
  status_label: string;
  requested_resolution: string | null;
  source_channel: string;
  source_message: {
    id: string;
    raw_text: string;
    language: string | null;
    message_timestamp: string | null;
  } | null;
  pause_reminders: boolean;
  partial_recovery_authorized: boolean;
  partial_recovery_authorized_amount: string | null;
  partial_recovery_authorized_at: string | null;
  disputed_amount: string | null;
  confirmed_disputed_amount: string | null;
  eligible_collection_amount: string | null;
  resolution_notes: string | null;
  reopened_count: number;
  age_days: number;
  created_at: string;
  resolved_at: string | null;
  financial_summary: {
    invoice_total: string | null;
    posted_payments: string | null;
    approved_credits: string | null;
    outstanding_balance: string | null;
    other_active_disputed_amount: string;
    calculation_basis: string;
    calculation_note?: string | null;
    disputed_quantity?: string | null;
    claimed_disputed_amount: string | null;
    potentially_undisputed_amount: string | null;
    requires_review: boolean;
    flags: string[];
    line_details: Array<{
      line_id: string | null;
      description: string;
      line_quantity: string;
      claimed_amount: string;
      disputed_quantity?: string;
      billed_unit_price?: string;
      claimed_unit_price?: string;
      basis: string;
    }>;
  };
  invoice_line_items: InvoiceLineItemDto[];
  evidence_storage_configured: boolean;
  evidence_storage_backend: string;
  evidence_checklist: DisputeChecklist;
  evidence: DisputeEvidenceItem[];
  recommendations: DisputeRecommendation[];
  proposals: DisputeProposal[];
  communications: DisputeComm[];
  timeline: DisputeTimelineEvent[];
}

export interface ComparisonResult {
  scenario_only: boolean;
  note: string;
  options: Array<{
    option_type: string;
    label: string;
    potential_immediate_payment: string | null;
    total_cash_expenditure: string | null;
    proposed_receivable_adjustment: string | null;
    net_scenario_cash_effect: string | null;
    remaining_unresolved_amount: string | null;
    assumptions_label: string;
  }>;
}

export interface FinancialImpactResponse {
  dispute_id: string;
  invoice_number: string | null;
  affected_collection_goals: Array<{
    goal_id: string;
    goal_name: string;
    plan_version: number;
    previously_planned_amount: string;
    eligible_after_dispute: string;
    potential_additional_gap: string;
    disputed_amount: string;
    needs_replan: boolean;
  }>;
  cash_flow_note: string;
}

export const DISPUTE_CATEGORY_LABELS: Record<string, string> = {
  damaged_goods: "Damaged goods",
  quantity_mismatch: "Quantity mismatch",
  missing_items: "Missing items",
  pricing_mismatch: "Pricing mismatch",
  quality_complaint: "Quality complaint",
  incorrect_invoice: "Incorrect invoice",
  tax_discrepancy: "Tax / GST discrepancy",
  discount_disagreement: "Discount disagreement",
  delivery_delay: "Delivery delay",
  duplicate_invoice: "Duplicate invoice",
  payment_already_made: "Payment already made",
  missing_documents: "Missing documents",
  product_return_request: "Product return request",
  service_dissatisfaction: "Service dissatisfaction",
  other: "Other issue",
};

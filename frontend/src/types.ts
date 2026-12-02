export type Stage = 'collect' | 'recommend' | 'identity' | 'review' | 'inspection' | 'payment' | 'issued' | 'human';
export type Coverage = 'compulsory' | 'third_party' | 'damage' | 'driver' | 'passenger' | 'medical';
export interface User { id: string; name: string; role: 'customer' | 'salesperson' | 'auditor'; salesperson_id: string }
export interface Session { token: string; user: User; demo: boolean }
export interface Vehicle {
  plate: string; vin: string; owner_name: string; brand: string; registration_date: string;
  use_type: string; vehicle_type: string; seats: number; energy: string; battery_type: string;
  is_loan: boolean; lender: string; is_transfer: boolean; transfer_date?: string | null;
  modified: boolean; previous_claims: number; previous_insurer: string; license_valid_until: string;
}
export interface Identity {
  owner_id: string; applicant_name: string; applicant_id: string; insured_name: string; insured_id: string;
  phone: string; relation: string; insured_relation: string;
}
export interface Plan {
  insurer?: string; coverages?: Coverage[]; third_party_amount?: number | null; damage_amount?: number | null;
  seat_amount?: number | null; medical_amount?: number | null; start_date?: string | null; existing_compulsory_end?: string | null;
}
export interface Quote { id: string; total_cents: number; premium_cents: number; tax_cents: number; items: { code: string; name: string; premium_cents: number }[]; expires_at: string; demo?: boolean; note?: string }
export interface Source { id: string; file: string; sheet: string; row: number; text: string; fields: Record<string, string>; reviewed: boolean; chunk_id?: string; revision_id?: string; score?: number; rerank_score?: number }
export interface Document { id: string; name: string; kind: string; mime: string; size: number; ocr: { demo?: boolean; fields: Record<string, unknown> } }
export interface Ticket { id: string; status: string; reason: string; resolution?: string; resume_stage: Stage }
export interface Policy { number: string; issued_at: string; effective_at: string; expires_at: string; identity: Identity; vehicle: Vehicle; plan: Plan; quote: Quote; maintenance: string[]; demo?: boolean }
export interface Payment { id: string; status: string; token: string; url: string; amount_cents: number; mode?: string; collector?: string; reference?: string; demo?: boolean }
export interface CaseSummary { id: string; title: string; stage: Stage; updated_at: string; salesperson_id: string; premium_cents?: number; handoff?: Ticket; vehicle_confirmed: boolean; plan_confirmed: boolean; info_confirmed: boolean }
export interface MotorCase extends CaseSummary {
  version: number; vehicle: Partial<Vehicle>; identity: Partial<Identity>; plan: Plan; documents: Record<string, Document>;
  messages: { id: string; role: string; content: string; created_at: string; sources: Source[] }[];
  identity_confirmed: boolean; renewal: null | { plan: Plan; expires_on: string; previous_policy_number: string };
  quote: Quote | null; estimate?: Quote | null; underwriting: null | { status: string; reason: string };
  payment: Payment | null; policy: Policy | null; events: { action: string; detail: string; at: string }[];
  recommendation?: { plan: Plan; reason: string; estimate: Quote | null } | null;
}
export interface ChatResult { case: MotorCase; case_ids: string[]; reply: string }
export const STAGES: Record<Stage, string> = { collect: '收集信息', recommend: '智能推荐', identity: '身份材料', review: '报价确认', inspection: '核保补件', payment: '支付', issued: '保单明细', human: '人工接管' };
export const COVERAGES: Record<Coverage, string> = { compulsory: '交强险', third_party: '第三者责任险', damage: '机动车损失险', driver: '司机责任险', passenger: '乘客责任险', medical: '三者医保外医疗费用责任险' };
export const money = (cents?: number | null) => cents == null ? '待报价' : `¥${(cents / 100).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
export const mask = (value?: string) => value ? value.slice(0, 3) + '••••••' + value.slice(-4) : '待填写';

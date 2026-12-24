export type Role = "viewer" | "editor" | "approver" | "owner";

export interface FieldSpec {
  key: string;
  label: string;
  kind: "text" | "textarea" | "list";
  max_length: number | null;
  required: boolean;
  help: string;
}
export interface PlatformSpec {
  key: string;
  label: string;
  media_note: string;
  creates_images: boolean;
  fields: FieldSpec[];
}
export interface Config {
  demo_ai: boolean;
  google_login: boolean;
  linkedin: boolean;
  find_links: boolean;
  create_images: boolean;
  privacy_policy_url: string;
  dev_login: boolean;
  platforms: PlatformSpec[];
}
export interface Me {
  id: string;
  email: string;
  name: string;
  csrf: string;
  organizations: { id: string; name: string; role: Role }[];
}
export interface Brand {
  id: string;
  name: string;
  timezone: string;
  organization: { id: string; name: string };
  role: Role;
  is_placeholder: boolean;
  description: string;
  industry: string;
  audience: string;
  tone: string;
  website: string;
  topics: string[];
  competitors: string[];
  banned_words: string[];
}
export interface FoundLinks {
  searches: string[];
  links: { url: string; title: string; site: string; text: string }[];
}
export interface Finding {
  kind: string;
  title: string;
  summary: string;
  sources: { title: string; url: string }[];
}
export interface ItemSummary {
  id: string;
  brand_id: string;
  campaign_id: string;
  title: string;
  angle: string;
  pillar: string;
  status: string;
  utility: { total?: number; learned_factor?: number; scores?: Record<string, number> };
  error: string;
  platforms: string[];
  variants: { id: string; platform: string; status: string }[];
}
export interface Campaign {
  id: string;
  brand_id: string;
  goal: string;
  links: { url: string; read: boolean | null }[];
  notes: string;
  platforms: string[];
  post_count: number;
  status: string;
  summary: string;
  plan: { rationale?: string; not_chosen?: { title: string; utility: { total: number } }[] };
  error: string;
  created_at: string;
}
export interface Run {
  id: string;
  agent: string;
  item_id: string | null;
  status: string;
  model: string;
  input_tokens: number;
  output_tokens: number;
  error: string;
}
export interface CampaignDetail extends Campaign {
  research: Finding[];
  items: ItemSummary[];
  runs: Run[];
}
export type Content = Record<string, string | string[]>;
export interface Media {
  id: string;
  filename: string;
  content_type: string;
  alt?: string;
  ai?: boolean;
}
export interface Connection {
  platform: string;
  real: boolean;
  account: string;
  connected_by: string | null;
  connected_at: string | null;
  expires_at: string | null;
}
export interface Variant {
  id: string;
  real_account: string | null;
  item_id: string;
  platform: string;
  status: string;
  content: Content;
  content_hash: string;
  preview: string;
  media: Media[];
  qa: { passed?: boolean; edited?: boolean; issues?: { severity: string; source: string; message: string }[] };
  blocking: string[];
  time_suggestions: Suggestion[];
  publish_at: string | null;
  approval: { by: string; at: string } | null;
  publication: { status: string; published_at: string | null; url: string; simulated: boolean; error: string } | null;
  /** An approved edit that no style suggestion has used yet. */
  teaches_style?: boolean;
  /** Only when one post is opened. */
  visibility?: Record<
    string,
    { label: string; score: number | null; checks: { label: string; points: number; passed: boolean }[] }
  >;
  title?: string;
}
export interface Suggestion {
  publish_at: string;
  reason: string;
}
export interface Item extends Omit<ItemSummary, "variants"> {
  campaign_goal: string;
  optimization: {
    /** Of the main draft, before and after the changes. */
    draft_scores?: Record<string, [number | null, number | null]>;
    applied?: { skill: string; change: string; reason: string }[];
  };
  review_notes: string;
  research: Finding[];
  variants: Variant[];
  history: { action: string; platform: string; by: string; at: string }[];
}
export interface Group {
  key: string;
  label: string;
  posts: number;
  impressions: number;
  engagement_rate: number;
}
export interface Analytics {
  simulated: boolean;
  totals: { posts: number; impressions: number; engagements: number };
  by_platform: Group[];
  by_topic: Group[];
  posts: {
    variant_id: string;
    item_id: string;
    title: string;
    platform: string;
    published_at: string;
    impressions: number;
    likes: number;
    comments: number;
    shares: number;
    clicks: number;
    rate: number;
  }[];
  insights: { id: string; title: string; body: string }[];
}
export interface Dashboard {
  counts: Record<string, number>;
  upcoming: { id: string; item_id: string; platform: string; title: string; publish_at: string }[];
  campaigns: { id: string; goal: string; status: string }[];
}
export interface WebsiteCheck {
  skill: string;
  label: string;
  fix: string;
  points: number;
  of: number;
  passed: number;
  missed: string[];
}
export interface WebsiteAudit {
  url: string;
  created_at: string;
  scores: Record<string, { label: string; score: number }>;
  checks: WebsiteCheck[];
  pages: { url: string; title: string }[];
  skipped: number;
}

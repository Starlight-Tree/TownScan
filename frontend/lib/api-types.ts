// API の型（docs/spec-prototype.md §4.4・§4.5 が契約）。仕様を変えるときは先に仕様を直す。

export const CANDIDATE_CLASSES = ['confirmed_new', 'existing_omission', 'uncertain'] as const;
export type CandidateClass = (typeof CANDIDATE_CLASSES)[number];

export const CANDIDATE_REASONS = ['new_absent_2014', 'present_2014', 'rebuilt', 'ambiguous', 'edge', 'small'] as const;
export type CandidateReason = (typeof CANDIDATE_REASONS)[number];

export type BBox = [west: number, south: number, east: number, north: number];
export type LonLat = [lon: number, lat: number];
export type RunKind = 'real' | 'synthetic';

// ---- /api/health ----

export interface RunInfo {
  run_id: string;
  kind: RunKind;
  created_at: string;
}

export interface HealthResponse {
  status: string;
  db: string;
  llm: string;
  run: RunInfo | null;
  counts: { areas: number; candidates: number; buildings: number };
}

// ---- /api/areas ----

export interface ClassCounts {
  confirmed_new: number;
  existing_omission: number;
  uncertain: number;
  total: number;
}

export interface AreaSummary {
  id: string;
  name: string;
  ward: string;
  bbox: BBox;
  centroid: LonLat;
  counts: ClassCounts;
  /** 太陽光パネルを調べた解析結果だけにある（0 でもある）。無いのは「調べていない」で、0 ではない */
  panels?: {
    /** パネルを見つけた建物の数（候補でない建物も入る） */
    buildings: number;
    /** そのうち候補である物の、分類ごとの数 */
    candidates: ClassCounts;
  };
}

// ---- /api/candidates ----

export interface CandidateSummary {
  id: string;
  area_id: string;
  class: CandidateClass;
  area_m2: number;
  bbox: BBox;
  centroid: LonLat;
  reason?: CandidateReason;
  /** 実 API は地区名も一緒に返す（仕様には無い追加。無くても動く） */
  area_name?: string;
  ward?: string;
}

export interface CandidateList {
  total: number;
  items: CandidateSummary[];
}

export interface CandidateEvidence {
  prob_2024_mean: number;
  ov_2014: number;
  prob_2014_p90: number;
  ov_kiban: number;
  edge_touch: boolean;
  /** 建て替えの候補だけ: 面積のうち、前後の写真を見比べるモデルが「変わった」と見た割合（仕様 §5.3） */
  change_share?: number;
  /** 間の年（2018・2021 年）を調べた解析結果だけ（仕様 §5.2）。first_year は、モデルが最初に見つけた年。null は決められない */
  ov_2018?: number;
  ov_2021?: number;
  first_year?: number | null;
}

export interface Provenance {
  source: string;
  photo_years: number[];
  model: string;
  metric?: string;
  run_id: string;
  run_kind: RunKind;
  note?: string;
}

export interface CandidateImage {
  year: number;
  url: string;
}

export interface CandidateDetail extends CandidateSummary {
  reason: CandidateReason;
  evidence: CandidateEvidence;
  /** 説明文のキー。画面側が文言を持つ（未知のキーは分類の説明で代える） */
  explanation_key?: string;
  /** 実 API が説明文も返すとき（仕様には無い追加）。画面が文言を持たないキーのときの代わりに使う */
  explanation?: string;
  /** 屋根の太陽光パネル（2024 年の写真）。null は見つけていない、項目が無いのは調べていない解析結果 */
  panel?: { area_m2: number } | null;
  images: CandidateImage[];
  provenance: Provenance;
}

// ---- /api/candidates.geojson ----

export interface CandidateGeometry {
  type: 'Polygon' | 'MultiPolygon';
  // Polygon: [ring][point][lon,lat] / MultiPolygon: [polygon][ring][point][lon,lat]
  coordinates: number[][][] | number[][][][];
}

export interface CandidateFeatureProperties {
  id: string;
  class: CandidateClass;
  area_m2: number;
  area_id: string;
  reason?: CandidateReason;
  /** モデルがパネルを見つけた候補か。パネルを調べた解析結果だけにある */
  has_panel?: boolean;
}

export interface CandidateFeature {
  type: 'Feature';
  id?: string;
  geometry: CandidateGeometry;
  properties: CandidateFeatureProperties;
}

export interface CandidateFeatureCollection {
  type: 'FeatureCollection';
  features: CandidateFeature[];
}

// ---- /api/panels.geojson（パネルを調べた解析結果だけ。建物に結びついた物だけ） ----

export interface PanelFeature {
  type: 'Feature';
  geometry: CandidateGeometry;
  properties: { area_id: string; candidate_id: string | null; area_m2: number };
}

export interface PanelFeatureCollection {
  type: 'FeatureCollection';
  features: PanelFeature[];
}

// ---- /api/metrics（eval.json の内容 + provenance。pipeline が細部を決めるため、数値の入れ物は緩く持つ） ----

export type MetricBlock = Record<string, number | null | undefined>;

export interface SplitMetrics {
  pixel?: MetricBlock;
  object?: MetricBlock;
  [key: string]: unknown;
}

export interface MetricsResponse {
  reference?: string;
  split?: { tune?: string[]; holdout?: string[] };
  sweep?: Array<Record<string, number | null | undefined>>;
  chosen?: { scale?: number; threshold?: number; selected_by?: string };
  holdout?: SplitMetrics;
  tune?: SplitMetrics;
  per_area?: Array<Record<string, unknown>>;
  excluded_edge_objects?: number | Record<string, number> | null;
  /**
   * 任意項目（pipeline が足した。仕様 §6）。無くても動く。形は画面側（lib/accuracy.ts）が確かめて読む。
   * protocol: {year, compare_year, edge_overlap_min, ...} / year_compare: 比べる年の写真での指標 /
   * existing_absent_in_2014: 既存の建物のうち 2014 年の抽出が何も見ていない棟の割合 /
   * excluded_edge_by_split・excluded_edge_detail: 縁で外した数の区分別・内訳
   */
  protocol?: unknown;
  year_compare?: unknown;
  existing_absent_in_2014?: unknown;
  excluded_edge_by_split?: unknown;
  excluded_edge_detail?: unknown;
  /** 正解になる新築のデータが無いので null（画面は「未測定」と出す） */
  new_building_recall: number | null;
  notes?: string[];
  provenance?: Partial<Provenance>;
  /** 太陽光パネルを調べたモデルと設定。調べた解析結果だけにある */
  panels?: { model?: string; model_revision?: string; core_threshold?: number; min_core_m2?: number };
  [key: string]: unknown;
}

// ---- /api/chat ----

export interface ChatRequestMessage {
  role: 'user' | 'assistant';
  content: string;
}

export interface ToolCall {
  name: string;
  args: Record<string, unknown>;
}

export type TableCell = string | number | boolean | null;
export type TableRow = { id?: string } & Record<string, TableCell | undefined>;

/**
 * 回答の絞り込み条件（API の chat/results.go の FilterInfo）。地区が 1 つなら area_id、2 つ以上（区など）なら area_ids、全地区なら両方とも無い。
 * scope は表示用の名前（「中央区」「全地区」など）で、API の値をそのまま出す
 */
export interface ResultFilter {
  area_id?: string | null;
  area_ids?: string[] | null;
  cls?: CandidateClass | null;
  /** パネルがある候補だけに絞ったとき（true のときだけ付く） */
  with_panels?: boolean;
  scope?: string | null;
}

export interface CountResult {
  type: 'count';
  title: string;
  total: number;
  breakdown: Array<{ key: string; label: string; value: number }>;
  /** 分類で絞ったときだけ: 同じ地区の候補の全体と、うち未判定（古い保存済みの回答には無い） */
  overall?: { total: number; uncertain: number };
  /** 未判定を理由で分けた内訳（未判定を数えないとき・古い保存済みの回答には無い） */
  held?: Array<{ key: string; label: string; value: number }>;
  /** with_panels のときだけ: パネルで絞る前の件数と、区画の境で切れて 2 回数えている建物の数（どちらも本文が言う） */
  before_panels?: number;
  split_buildings?: number;
  filter: ResultFilter;
  provenance: Provenance;
}

export interface TableResult {
  type: 'table';
  title: string;
  columns: Array<{ key: string; label: string }>;
  rows: TableRow[];
  total: number;
  shown: number;
  provenance: Provenance;
  /** backend は表にも付ける（古い応答には無い） */
  filter?: ResultFilter;
}

export interface CompareResult {
  type: 'compare';
  title: string;
  items: Array<{ area_id: string; name: string; counts: Record<string, number> }>;
  provenance: Provenance;
  /** backend は比較にも付ける（古い応答には無い）。cls は並べ替えの分類 */
  filter?: ResultFilter;
}

export interface MapFocusResult {
  type: 'map_focus';
  title: string;
  bbox: BBox;
  candidate_ids: string[];
  provenance: Provenance;
}

export interface DetectionImageResult {
  type: 'detection_image';
  title: string;
  candidate_id: string;
  class: CandidateClass;
  images: CandidateImage[];
  caption: string;
  provenance: Provenance;
}

export interface AccuracyResult {
  type: 'accuracy';
  title: string;
  metrics: Array<{ key: string; label: string; value: number | null; note: string }>;
  provenance: Provenance;
}

/** 太陽光パネルを見つけた建物の数（2024 年の写真だけ） */
export interface PanelCountResult {
  type: 'panel_count';
  title: string;
  total: number;
  photo_year: number;
  areas_searched: number;
  areas_with_panels: number;
  /** 区画の境で切れて、対象の中で 2 回数えている建物の数 */
  split_buildings: number;
  tile_side_m: number;
  /** パネルの面積の合計（参考値。整数に丸めてある） */
  panel_area_m2: number;
  /** パネルを見つけた地区の、枠つきの写真（多い順）。1 地区だけの質問では、0 棟でもその地区が入る */
  photos: Array<{ area_id: string; name: string; buildings: number; url: string }>;
  filter: ResultFilter;
  provenance: Provenance;
}

export const REFUSAL_REASONS = ['out_of_scope', 'no_photo_period', 'not_implemented', 'no_data', 'not_examined'] as const;
export type RefusalReason = (typeof REFUSAL_REASONS)[number];

export interface RefusalResult {
  type: 'refusal';
  reason: RefusalReason;
  message: string;
  suggestions: string[];
}

export type ToolResult =
  | CountResult
  | TableResult
  | CompareResult
  | MapFocusResult
  | DetectionImageResult
  | AccuracyResult
  | PanelCountResult
  | RefusalResult;

export type ToolResultType = ToolResult['type'];

export interface AssistantMessage {
  role: 'assistant';
  content: string;
  results: ToolResult[];
  tool_calls: ToolCall[];
}

export interface ChatResponse {
  message: AssistantMessage;
}

// ---- /api/conversations（会話の履歴。ログイン中だけ。仕様 §2.3・§4.4。Go の API だけ） ----

/** GET /api/conversations の 1 件。時刻の表記（+00:00 か Z）は固定されない（Date.parse で読む） */
export interface ConversationSummary {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

/**
 * GET /api/conversations/{id}/messages の 1 件（古い順）。ユーザーの発言は role・content だけ。
 * 回答は、その回答を返した POST /api/chat の message と JSON として等しい content・results・tool_calls に、履歴だけの run_created_at
 * （その回答を作ったときの run の created_at。run が無かった回答は null。仕様 §7.1.5）
 */
export type StoredMessage =
  | { role: 'user'; content: string }
  | { role: 'assistant'; content: string; results: ToolResult[]; tool_calls: ToolCall[]; run_created_at: string | null };

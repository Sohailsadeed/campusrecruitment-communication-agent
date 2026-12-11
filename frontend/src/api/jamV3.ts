import { apiClient } from "./client";

export type JamDimension = "fluency" | "pace" | "pausing" | "sustain" | "prosody" | "confidence" | "content";

export interface JamV3Improvement {
  dimension: string;
  issue: string;
  drill: string;
  window?: number | null;
}

export interface JamV3Rewrite {
  quote: string;
  better: string;
  tip: string;
  start_s?: number | null;
}

export interface JamV3Narrative {
  summary: string;
  strengths: string[];
  improvements: JamV3Improvement[];
  content_score?: number | null;
  topic_adherence?: number | null;
  rewrites?: JamV3Rewrite[];
}

export interface JamV3Result {
  session_id: number;
  pipeline: string | null;
  dimensions: Record<JamDimension, number | null>;
  overall: number | null;
  legacy_score: number | null;
  evidence: Partial<Record<JamDimension, number[]>> | null;
  narrative: JamV3Narrative | null;
  transcript?: string | null;
  metrics: Record<string, any> | null;
  stages: Record<string, string> | null;
  providers: { stt: string | null; llm: string | null };
}

export interface JamV3Window {
  idx: number;
  start_s: number;
  end_s: number;
  metrics: Record<string, any>;
  arousal: number | null;
  dominance: number | null;
  valence: number | null;
  state: string | null;
}

/** Returns null while the v3 job hasn't produced a result for this session (404). */
export async function getJamV3(id: number): Promise<JamV3Result | null> {
  try {
    const { data } = await apiClient.get<JamV3Result>(`/api/sessions/${id}/v3`);
    return data;
  } catch (err: any) {
    if (err?.response?.status === 404) return null;
    throw err;
  }
}

export interface JamV3Progress {
  session_id: number;
  /** started | speech | voice | done | failed */
  stage: string;
  dimensions: Partial<Record<JamDimension, number>>;
  overall?: number | null;
  done: boolean;
}

/** Dimensions scored so far while the v3 job runs; null before it starts (404). */
export async function getJamV3Progress(id: number): Promise<JamV3Progress | null> {
  try {
    const { data } = await apiClient.get<JamV3Progress>(`/api/sessions/${id}/v3/progress`);
    return data;
  } catch (err: any) {
    if (err?.response?.status === 404) return null;
    throw err;
  }
}

export async function getJamV3Windows(id: number): Promise<JamV3Window[]> {
  const { data } = await apiClient.get<{ windows: JamV3Window[] }>(`/api/sessions/${id}/windows`);
  return data.windows;
}

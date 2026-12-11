import { apiClient } from "./client";

export interface LiveKitJoin {
  url: string;
  token: string;
  room: string;
  expires_in: number;
}

export async function getLiveKitToken(sessionId: number): Promise<LiveKitJoin> {
  const { data } = await apiClient.post<LiveKitJoin>("/api/livekit/token", {
    session_id: sessionId,
  });
  return data;
}

export type InterviewRound = "technical" | "hr" | "guesstimate";

/** Join a Technical / HR / Guesstimate room; the `interview-stt` agent transcribes the mic. */
export async function getInterviewLiveKitToken(
  round: InterviewRound,
  sessionId: number
): Promise<LiveKitJoin> {
  const { data } = await apiClient.post<LiveKitJoin>("/api/livekit/interview-token", {
    round,
    session_id: sessionId,
  });
  return data;
}

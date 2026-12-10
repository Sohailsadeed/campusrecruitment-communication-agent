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

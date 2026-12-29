import { z } from "zod";

const envSchema = z.object({
  VITE_API_BASE_URL: z.string().url().default("http://127.0.0.1:8000"),
  VITE_APP_NAME: z.string().min(1).default("CollectIQ"),
});

export const appEnv = envSchema.parse({
  VITE_API_BASE_URL: import.meta.env.VITE_API_BASE_URL || undefined,
  VITE_APP_NAME: import.meta.env.VITE_APP_NAME || undefined,
});

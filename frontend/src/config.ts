import { request } from './api';

export interface AppConfig {
  demo: boolean;
  demo_allowed: boolean;
  auth_mode: 'demo' | 'token';
  provider_mode: string;
}

// Fail closed: if /config is unreachable, never assume demo mode.
let current: AppConfig = {
  demo: false,
  demo_allowed: false,
  auth_mode: 'token',
  provider_mode: 'http',
};

export async function loadConfig(): Promise<void> {
  try {
    current = await request<AppConfig>('/config');
  } catch {
    // keep fail-closed defaults
  }
}

export function isDemo(): boolean {
  return current.demo;
}

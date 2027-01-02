import { createClient } from '@supabase/supabase-js';
import { assertValidPreviewConfig } from '../config/previewIsolation';

// Access environment variables in Vite using import.meta.env
const supabaseUrl = import.meta.env.VITE_SUPABASE_URL || '';
const supabaseAnonKey = import.meta.env.VITE_SUPABASE_ANON_KEY || '';
const isPreview = import.meta.env.VITE_IS_VERCEL_PREVIEW === '1';

if (isPreview) {
  assertValidPreviewConfig({
    VITE_VERCEL_ENV: 'preview',
    VITE_API_BASE_URL: import.meta.env.VITE_API_BASE_URL,
    VITE_SUPABASE_URL: supabaseUrl,
    VITE_SUPABASE_ANON_KEY: supabaseAnonKey,
    VITE_PREVIEW_ALLOWED_API_ORIGINS: import.meta.env.VITE_PREVIEW_ALLOWED_API_ORIGINS,
    VITE_PREVIEW_ALLOWED_SUPABASE_URLS: import.meta.env.VITE_PREVIEW_ALLOWED_SUPABASE_URLS,
  });
} else if (!supabaseUrl || !supabaseAnonKey) {
  console.warn(
    'Supabase credentials are missing. Please add VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY to your .env file.'
  );
}

// Create a single supabase client for interacting with your database
export const supabase = createClient(supabaseUrl, supabaseAnonKey);

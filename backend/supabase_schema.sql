-- RivalIQ Supabase PostgreSQL schema for persistent JSON knowledge base documents.
-- Run this once in your Supabase SQL Editor before booting the backend with
-- KNOWLEDGE_BASE_STORAGE=supabase.

create table if not exists public.knowledge_base_documents (
  doc_key text primary key,
  content jsonb not null,
  updated_at timestamptz not null default now()
);

-- Enable Row Level Security so browser/anonymous clients cannot read or mutate
-- curated knowledge-base documents directly. The FastAPI backend connects using
-- SUPABASE_SERVICE_ROLE_KEY strictly on the server side.
alter table public.knowledge_base_documents enable row level security;

revoke all on table public.knowledge_base_documents from public, anon, authenticated;

grant select, insert, update, delete on table public.knowledge_base_documents to service_role;

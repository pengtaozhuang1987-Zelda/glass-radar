-- Glass Radar / Supabase PostgreSQL schema
-- Run once in the Supabase SQL editor. Public clients get read-only access to published rows.

create extension if not exists pgcrypto;

create table if not exists public.sources (
  id text primary key,
  title text not null,
  publisher text not null,
  url text not null unique,
  source_type text not null,
  quality text not null check (quality in ('Primary','Secondary')),
  first_seen_at timestamptz not null default now(),
  last_checked_at timestamptz not null default now()
);

create table if not exists public.signals (
  id text primary key,
  source_id text not null references public.sources(id) on delete restrict,
  title text not null,
  published_at date not null,
  organisation text not null,
  region text,
  confidence text not null,
  maturity text,
  what_changed text not null,
  why_matters text not null,
  practical_implication text not null,
  watch_next text not null,
  fact text not null,
  interpretation text not null,
  publication_mode text not null default 'automatic' check (publication_mode = 'automatic'),
  published boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.themes (
  id text primary key,
  name text not null unique,
  category text not null,
  status text not null check (status in ('Candidate','Emerging','Accelerating','Mature','Weakening','Dormant')),
  score integer not null check (score between 0 and 100),
  previous_score integer check (previous_score between 0 and 100),
  summary text not null,
  why_label text not null,
  published boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.signal_theme_links (
  signal_id text not null references public.signals(id) on delete cascade,
  theme_id text not null references public.themes(id) on delete cascade,
  relevance numeric(4,3) not null default .8 check (relevance between 0 and 1),
  primary key (signal_id, theme_id)
);

create table if not exists public.trend_history (
  theme_id text not null references public.themes(id) on delete cascade,
  measured_on date not null,
  score integer not null check (score between 0 and 100),
  signal_count integer not null default 0,
  organisation_count integer not null default 0,
  source_quality_score numeric(6,3),
  maturity_score numeric(6,3),
  recency_score numeric(6,3),
  primary key (theme_id, measured_on)
);

create table if not exists public.monthly_reports (
  id text primary key,
  month date not null unique,
  title text not null,
  status text not null default 'published' check (status in ('published','archived')),
  content jsonb not null,
  published boolean not null default true,
  created_at timestamptz not null default now(),
  published_at timestamptz
);

create table if not exists public.watch_items (
  id text primary key,
  theme_id text references public.themes(id) on delete set null,
  title text not null,
  question text not null,
  priority text not null check (priority in ('Low','Medium','High')),
  next_check date,
  active boolean not null default true
);

create table if not exists public.pipeline_runs (
  id uuid primary key default gen_random_uuid(),
  started_at timestamptz not null default now(),
  finished_at timestamptz,
  status text not null default 'running',
  sources_scanned integer not null default 0,
  potential_signals integer not null default 0,
  accepted_signals integer not null default 0,
  error_log text
);

alter table public.sources enable row level security;
alter table public.signals enable row level security;
alter table public.themes enable row level security;
alter table public.signal_theme_links enable row level security;
alter table public.trend_history enable row level security;
alter table public.monthly_reports enable row level security;
alter table public.watch_items enable row level security;
alter table public.pipeline_runs enable row level security;

drop policy if exists "public read sources" on public.sources;
create policy "public read sources" on public.sources for select using (true);
drop policy if exists "public read published signals" on public.signals;
create policy "public read published signals" on public.signals for select using (published = true);
drop policy if exists "public read published themes" on public.themes;
create policy "public read published themes" on public.themes for select using (published = true);
drop policy if exists "public read published links" on public.signal_theme_links;
create policy "public read published links" on public.signal_theme_links for select using (
  exists (select 1 from public.signals s where s.id = signal_id and s.published = true)
  and exists (select 1 from public.themes t where t.id = theme_id and t.published = true)
);
drop policy if exists "public read trend history" on public.trend_history;
create policy "public read trend history" on public.trend_history for select using (true);
drop policy if exists "public read reports" on public.monthly_reports;
create policy "public read reports" on public.monthly_reports for select using (published = true);
drop policy if exists "public read active watch items" on public.watch_items;
create policy "public read active watch items" on public.watch_items for select using (active = true);

create index if not exists signals_published_at_idx on public.signals (published_at desc);
create index if not exists signals_org_idx on public.signals (organisation);
create index if not exists themes_status_score_idx on public.themes (status, score desc);
create index if not exists links_theme_idx on public.signal_theme_links (theme_id);

-- Writes use the server-side service role. Never expose SUPABASE_SERVICE_ROLE_KEY in browser code.

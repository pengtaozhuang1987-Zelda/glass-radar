-- Apply this once only if an earlier Glass Radar schema is already installed.

alter table public.signals add column if not exists publication_mode text not null default 'automatic';
update public.signals set publication_mode = 'automatic', published = true;
alter table public.signals drop column if exists review_status;
alter table public.signals alter column published set default true;
alter table public.signals drop constraint if exists signals_publication_mode_check;
alter table public.signals add constraint signals_publication_mode_check check (publication_mode = 'automatic');

alter table public.themes alter column published set default true;
update public.themes set published = true;

alter table public.monthly_reports drop constraint if exists monthly_reports_status_check;
update public.monthly_reports set status = 'published', published = true
  where status in ('draft','reviewed','published');
alter table public.monthly_reports alter column status set default 'published';
alter table public.monthly_reports alter column published set default true;
alter table public.monthly_reports add constraint monthly_reports_status_check
  check (status in ('published','archived'));

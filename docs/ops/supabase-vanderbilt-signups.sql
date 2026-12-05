-- Select this function as the Before User Created hook in StudySpot's Supabase project.
begin;

create or replace function public.studyspot_require_vanderbilt_email(event jsonb)
returns jsonb
language sql
stable
set search_path = ''
as $$
    select case
        when lower(btrim(coalesce(event #>> '{user,email}', ''))) collate pg_catalog."C"
            ~ '^[a-z0-9][a-z0-9._''-]{0,63}@vanderbilt[.]edu$'
        then '{}'::jsonb
        else jsonb_build_object(
            'error', jsonb_build_object('http_code', 403, 'message', 'Use your Vanderbilt email address.')
        )
    end;
$$;

revoke execute on function public.studyspot_require_vanderbilt_email(jsonb)
    from public, anon, authenticated;
grant usage on schema public to supabase_auth_admin;
grant execute on function public.studyspot_require_vanderbilt_email(jsonb)
    to supabase_auth_admin;

commit;

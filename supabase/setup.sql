-- super-wrapped: database for shared Wrapped data.
-- Run this in your Supabase project: Dashboard -> SQL Editor -> New query -> paste -> Run.
-- It can be run again at any time (e.g. after an update): existing data is kept.
--
-- Security model: the app ships with the project's *publishable* key, which anyone can read.
-- That key gets NO direct access to the tables (RLS on, no policies, privileges revoked).
-- It may only call the four functions below. Uploads are tied to a random participant id
-- plus a secret token that only the participant's own computer knows (stored here as a hash).

create table if not exists public.participants (
    participant_id  uuid primary key,
    token_hash      text not null,
    consent_version text not null,
    consented_at    timestamptz not null default now(),
    app_version     text
);

create table if not exists public.wrapped_entries (
    participant_id uuid not null references public.participants (participant_id) on delete cascade,
    year           int  not null,
    rank           int  not null,
    title          text,
    artists        jsonb not null default '[]'::jsonb,
    album          text,
    track_id       text,
    uploaded_at    timestamptz not null default now(),
    primary key (participant_id, year, rank)
);

-- the weights and formulas a participant had chosen when creating a playlist (added in 0.3)
create table if not exists public.settings_snapshots (
    id             bigint generated always as identity primary key,
    participant_id uuid not null references public.participants (participant_id) on delete cascade,
    created_at     timestamptz not null default now(),
    settings       jsonb not null
);

alter table public.participants enable row level security;
alter table public.wrapped_entries enable row level security;
alter table public.settings_snapshots enable row level security;
revoke all on public.participants, public.wrapped_entries, public.settings_snapshots from anon, authenticated;


-- 1) consent given: register (or re-confirm) a participant
create or replace function public.register_participant(p_id uuid, p_token text, p_consent_version text, p_app_version text)
returns boolean
language plpgsql security definer set search_path = public
as $$
begin
    if p_token is null or length(p_token) < 32 or length(p_token) > 200 then
        raise exception 'invalid token';
    end if;
    insert into participants (participant_id, token_hash, consent_version, app_version)
    values (p_id, encode(sha256(convert_to(p_token, 'UTF8')), 'hex'), left(p_consent_version, 40), left(p_app_version, 40))
    on conflict (participant_id) do update
        set consent_version = excluded.consent_version, consented_at = now(), app_version = excluded.app_version
        where participants.token_hash = excluded.token_hash;
    return exists (select 1 from participants
                   where participant_id = p_id and token_hash = encode(sha256(convert_to(p_token, 'UTF8')), 'hex'));
end
$$;


-- 2) one Wrapped year (replaces what this participant sent for that year before)
create or replace function public.submit_playlist(p_id uuid, p_token text, p_year int, p_entries jsonb)
returns int
language plpgsql security definer set search_path = public
as $$
declare
    n int;
begin
    if not exists (select 1 from participants
                   where participant_id = p_id and token_hash = encode(sha256(convert_to(p_token, 'UTF8')), 'hex')) then
        raise exception 'unknown participant';
    end if;
    if p_year < 2010 or p_year > 2100 then
        raise exception 'invalid year';
    end if;
    if jsonb_typeof(p_entries) <> 'array' or jsonb_array_length(p_entries) > 300 or length(p_entries::text) > 300000 then
        raise exception 'invalid entries';
    end if;
    delete from wrapped_entries where participant_id = p_id and year = p_year;
    insert into wrapped_entries (participant_id, year, rank, title, artists, album, track_id)
    select p_id, p_year, (e ->> 'rank')::int, left(e ->> 'title', 300),
           case when jsonb_typeof(e -> 'artists') = 'array' then e -> 'artists' else '[]'::jsonb end,
           left(e ->> 'album', 300), left(e ->> 'track_id', 40)
    from jsonb_array_elements(p_entries) as e
    where (e ->> 'rank') ~ '^[0-9]{1,3}$';
    get diagnostics n = row_count;
    return n;
end
$$;


-- 3) the chosen weights and formulas when a playlist is created
create or replace function public.submit_settings(p_id uuid, p_token text, p_settings jsonb)
returns boolean
language plpgsql security definer set search_path = public
as $$
begin
    if not exists (select 1 from participants
                   where participant_id = p_id and token_hash = encode(sha256(convert_to(p_token, 'UTF8')), 'hex')) then
        raise exception 'unknown participant';
    end if;
    if jsonb_typeof(p_settings) <> 'object' or length(p_settings::text) > 20000 then
        raise exception 'invalid settings';
    end if;
    insert into settings_snapshots (participant_id, settings) values (p_id, p_settings);
    return true;
end
$$;


-- 4) consent withdrawn: delete everything of this participant
create or replace function public.withdraw_participant(p_id uuid, p_token text)
returns boolean
language plpgsql security definer set search_path = public
as $$
begin
    delete from participants
    where participant_id = p_id and token_hash = encode(sha256(convert_to(p_token, 'UTF8')), 'hex');
    return found;
end
$$;


revoke all on function public.register_participant(uuid, text, text, text) from public;
revoke all on function public.submit_playlist(uuid, text, int, jsonb) from public;
revoke all on function public.submit_settings(uuid, text, jsonb) from public;
revoke all on function public.withdraw_participant(uuid, text) from public;
grant execute on function public.register_participant(uuid, text, text, text) to anon, authenticated;
grant execute on function public.submit_playlist(uuid, text, int, jsonb) to anon, authenticated;
grant execute on function public.submit_settings(uuid, text, jsonb) to anon, authenticated;
grant execute on function public.withdraw_participant(uuid, text) to anon, authenticated;

notify pgrst, 'reload schema';

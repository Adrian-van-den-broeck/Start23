-- joren-planning-ruleset-3 (owner decision 2026-11-30): ruleset 2 plus two daily
-- placement caps, enforced in the deterministic planning domain. The database
-- accepts the new provenance next to ruleset 2 so the migration and the backend
-- deploy can land in either order. Historical revisions and drafts keep their
-- recorded ruleset; nothing is rewritten.

create or replace function public.create_weekly_plan_proposal_v3(
  p_athlete_id uuid, p_payload jsonb
)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  v_result jsonb;
  v_planning_version text := p_payload ->> 'planning_ruleset_version';
begin
  if coalesce((select auth.jwt() ->> 'role'), '') <> 'service_role' then
    raise exception 'trusted backend authorization required' using errcode = '42501';
  end if;
  if p_payload ->> 'ruleset_version' <> 'phase-13-joren-ruleset-1'
     or v_planning_version is null
     or v_planning_version not in (
       'joren-planning-ruleset-2', 'joren-planning-ruleset-3'
     ) then
    raise exception 'planning ruleset provenance is invalid'
      using errcode = '23514';
  end if;
  if jsonb_typeof(coalesce(p_payload -> 'cross_training_opt_ins', '[]'::jsonb))
     <> 'array' then
    raise exception 'cross-training choice is invalid' using errcode = '23514';
  end if;
  v_result := public.create_weekly_plan_proposal_v2(p_athlete_id, p_payload);
  perform set_config('start23.critical_write', 'on', true);
  update public.plan_revisions
  set planning_ruleset_version = v_planning_version,
      cross_training_opt_ins = array(
        select jsonb_array_elements_text(
          coalesce(p_payload -> 'cross_training_opt_ins', '[]'::jsonb)
        )
      )
  where plan_id = (v_result ->> 'plan_id')::uuid
    and athlete_id = p_athlete_id
    and revision_number = (v_result ->> 'revision')::integer
    and (planning_ruleset_version is null
      or planning_ruleset_version = v_planning_version);
  if not found then
    raise exception 'planning revision provenance is invalid'
      using errcode = '23514';
  end if;
  return v_result;
end;
$$;
revoke all on function public.create_weekly_plan_proposal_v3(uuid, jsonb)
  from public, anon, authenticated, service_role;
grant execute on function public.create_weekly_plan_proposal_v3(uuid, jsonb)
  to service_role;

-- Ruleset 3 drafts follow the occurrence-based ruleset 2 draft validation:
-- repeated templates stay allowed with distinct occurrence identities.
alter table public.swipe_week_drafts
  drop constraint swipe_week_drafts_template_arrays_valid,
  add constraint swipe_week_drafts_template_arrays_valid check (
    cardinality(accepted_template_ids) <= target_workout_count
    and (
      ruleset_version in ('joren-planning-ruleset-2', 'joren-planning-ruleset-3')
      or (
        not (accepted_template_ids && passed_template_ids)
        and (current_template_id is null or (
          not current_template_id = any(accepted_template_ids)
          and not current_template_id = any(passed_template_ids)
        ))
      )
    )
  );

drop trigger swipe_week_drafts_validate on public.swipe_week_drafts;
create trigger swipe_week_drafts_validate
before insert or update on public.swipe_week_drafts
for each row when (
  new.ruleset_version not in ('joren-planning-ruleset-2', 'joren-planning-ruleset-3')
)
execute function private.validate_swipe_week_draft();

drop trigger swipe_week_drafts_validate_v2 on public.swipe_week_drafts;
create trigger swipe_week_drafts_validate_v2
before insert or update on public.swipe_week_drafts
for each row when (
  new.ruleset_version in ('joren-planning-ruleset-2', 'joren-planning-ruleset-3')
)
execute function private.validate_swipe_week_draft_v2();

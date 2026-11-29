-- Two-anchor run/bike calibration (owner decision with Joren, 2026-11-28).
--
-- New protocols start23_week1_{run,bike}_calibration_v2 measure the Zone 2
-- anchor and the LTHR directly. Their zone profiles carry zone model and
-- evidence version 'start23-two-anchor-hr-zones-1' while the load, onboarding
-- and planning ruleset stays 'phase-13-joren-ruleset-1'. Run/bike v1 become
-- historical: existing rows, active profiles and evaluations keep their
-- meaning; only new v1 writes and activations are closed, as for the other
-- historical protocols. Forward-only: function bodies are the latest applied
-- definitions with the two-anchor additions.

insert into private.calibration_protocol_lifecycle (
  protocol_id, discipline, protocol_type, lifecycle
) values
  ('start23_week1_run_calibration_v2', 'run', 'submaximal_calibration',
   'current_selectable'),
  ('start23_week1_bike_calibration_v2', 'bike', 'submaximal_calibration',
   'current_selectable');

update private.calibration_protocol_lifecycle
set lifecycle = 'historical_read_only'
where protocol_id in (
  'start23_week1_run_calibration_v1',
  'start23_week1_bike_calibration_v1'
);

alter table public.discipline_zone_setups
  drop constraint discipline_zone_setups_protocol_valid;
alter table public.discipline_zone_setups
  add constraint discipline_zone_setups_protocol_valid check (
    protocol_id is null
    or (
      discipline = 'run'
      and protocol_id in (
        'start23_run_threshold_30min_v1',
        'start23_week1_run_calibration_v1',
        'start23_week1_run_calibration_v2'
      )
    )
    or (
      discipline = 'bike'
      and protocol_id in (
        'start23_bike_ftp_30min_v1',
        'start23_bike_fthr_20min_v1',
        'start23_week1_bike_calibration_v1',
        'start23_week1_bike_calibration_v2'
      )
    )
    or (
      discipline = 'swim'
      and protocol_id in (
        'start23_swim_css_400_200_v1',
        'start23_week1_swim_calibration_v1'
      )
    )
  );

alter table public.calibration_observations
  drop constraint calibration_observations_protocol_segment_valid;
alter table public.calibration_observations
  add constraint calibration_observations_protocol_segment_valid check (
    (
      discipline = 'run'
      and (
        (
          protocol_id = 'start23_run_threshold_30min_v1'
          and segment_id in ('warmup', 'strides', 'test_30min', 'cooldown')
        )
        or (
          protocol_id = 'start23_week1_run_calibration_v1'
          and segment_id in (
            'warmup', 'comfortable_20min', 'steady_8min_optional', 'cooldown'
          )
        )
        or (
          protocol_id = 'start23_week1_run_calibration_v2'
          and segment_id in ('warmup', 'comfortable_20min', 'max_20min', 'cooldown')
        )
      )
    )
    or (
      discipline = 'bike'
      and (
        (
          protocol_id = 'start23_bike_ftp_30min_v1'
          and segment_id in ('warmup', 'test_30min', 'cooldown')
        )
        or (
          protocol_id = 'start23_bike_fthr_20min_v1'
          and segment_id in ('warmup', 'test_20min', 'cooldown')
        )
        or (
          protocol_id = 'start23_week1_bike_calibration_v1'
          and segment_id in (
            'warmup', 'comfortable_20min', 'steady_10min_optional', 'cooldown'
          )
        )
        or (
          protocol_id = 'start23_week1_bike_calibration_v2'
          and segment_id in ('warmup', 'comfortable_20min', 'max_30min', 'cooldown')
        )
      )
    )
    or (
      discipline = 'swim'
      and (
        (
          protocol_id = 'start23_swim_css_400_200_v1'
          and segment_id in (
            'warmup', 'tt_400m', 'active_recovery', 'tt_200m', 'cooldown'
          )
        )
        or (
          protocol_id = 'start23_week1_swim_calibration_v1'
          and segment_id in (
            'warmup', '4x200_comfortable', '4x100_steady', 'cooldown'
          )
        )
      )
    )
  );

alter table public.calibration_evaluations
  drop constraint calibration_evaluations_protocol_valid;
alter table public.calibration_evaluations
  add constraint calibration_evaluations_protocol_valid check (
    (
      discipline = 'run'
      and protocol_id in (
        'start23_run_threshold_30min_v1',
        'start23_week1_run_calibration_v1',
        'start23_week1_run_calibration_v2'
      )
    )
    or (
      discipline = 'bike'
      and protocol_id in (
        'start23_bike_ftp_30min_v1',
        'start23_bike_fthr_20min_v1',
        'start23_week1_bike_calibration_v1',
        'start23_week1_bike_calibration_v2'
      )
    )
    or (
      discipline = 'swim'
      and protocol_id in (
        'start23_swim_css_400_200_v1',
        'start23_week1_swim_calibration_v1'
      )
    )
  );

alter table public.calibration_evaluations
  drop constraint calibration_evaluations_submaximal_no_threshold;
alter table public.calibration_evaluations
  add constraint calibration_evaluations_submaximal_no_threshold check (
    protocol_id not in (
      'start23_week1_run_calibration_v1',
      'start23_week1_bike_calibration_v1',
      'start23_week1_swim_calibration_v1',
      'start23_week1_run_calibration_v2',
      'start23_week1_bike_calibration_v2'
    )
    or status <> 'threshold_estimated'
    or ruleset_version = 'phase-13-joren-ruleset-1'
  );

alter table public.calibration_evaluations drop constraint calibration_evaluations_pending_consistent;
alter table public.calibration_evaluations add constraint calibration_evaluations_pending_consistent check ((
      (
        ruleset_version = 'start23-calibration-ruleset-v1'
        and status = 'threshold_estimated'
        and threshold_status = 'threshold_estimated'
        and zone_status = 'pending_protocol'
        and confidence = 'medium'
        and jsonb_array_length(thresholds) > 0
        and requires_athlete_confirmation
        and review_status = 'pending_athlete_confirmation'
        and 'zone_model_not_approved' = any(reason_codes)
        and zone_model_version is null
        and zone_profiles = '[]'::jsonb
      )
      or (
        ruleset_version = 'start23-calibration-ruleset-v2'
        and status = 'threshold_estimated'
        and threshold_status = 'threshold_estimated'
        and zone_status = 'pending_athlete_confirmation'
        and confidence = 'medium'
        and jsonb_array_length(thresholds) > 0
        and requires_athlete_confirmation
        and review_status = 'pending_athlete_confirmation'
        and 'zone_profile_pending_athlete_confirmation' = any(reason_codes)
        and zone_model_version = 'start23-zone-model-1.0'
        and jsonb_array_length(zone_profiles) between 1 and 2
      )
      or (
        status <> 'threshold_estimated'
        and threshold_status = 'unknown'
        and jsonb_array_length(thresholds) = 0
        and not requires_athlete_confirmation
        and review_status = 'not_applicable'
        and zone_model_version is null
        and zone_profiles = '[]'::jsonb
      )
    ) or (ruleset_version = 'phase-13-joren-ruleset-1'
    and status = 'threshold_estimated' and threshold_status = 'threshold_estimated'
    and zone_status = 'pending_athlete_confirmation' and confidence = 'medium'
    and requires_athlete_confirmation and review_status = 'pending_athlete_confirmation'
    and jsonb_array_length(thresholds) = 1 and jsonb_array_length(zone_profiles) = 1
    and (
      zone_model_version = 'phase-13-joren-ruleset-1'
      or (
        zone_model_version = 'start23-two-anchor-hr-zones-1'
        and protocol_id in (
          'start23_week1_run_calibration_v2',
          'start23_week1_bike_calibration_v2'
        )
      )
    )
    and 'zone_profile_pending_athlete_confirmation' = any(reason_codes)));

alter table public.calibration_evaluations
  add constraint calibration_evaluations_two_anchor_provenance check (
    protocol_id not in (
      'start23_week1_run_calibration_v2',
      'start23_week1_bike_calibration_v2'
    )
    or (
      ruleset_version = 'phase-13-joren-ruleset-1'
      and zone_model_version is not distinct from case
        when status = 'threshold_estimated' then 'start23-two-anchor-hr-zones-1'
      end
    )
  );

alter table public.zone_profile_versions
  drop constraint zone_profile_calculated_metadata_valid;

alter table public.zone_profile_versions
  add constraint zone_profile_calculated_metadata_valid check (
    (
      setup_method <> 'calculated'
      or (
        zone_model_version = 'start23-zone-model-1.0'
        and source_quality in (
          'athlete_entered', 'measured_lab', 'reviewed_field_threshold'
        )
        and calculated_at is not null
        and review_status in (
          'pending_athlete_confirmation',
          'confirmed_by_athlete',
          'rejected_by_athlete'
        )
        and evidence_version = 'voorstel-start23-zone-1-5-rekenmodel-v1.0'
        and jsonb_array_length(metric_profiles) between 1 and 2
        and calculation_fingerprint is not null
        and review_reason = 'athlete_confirmation_required'
        and ruleset_version = 'start23-zone-model-1.0'
      )
    )
    or (
      setup_method = 'calculated'
      and zone_model_version = 'phase-13-joren-ruleset-1'
      and ruleset_version = 'phase-13-joren-ruleset-1'
      and source_quality in (
        'reviewed_field_threshold', 'submaximal_calibration_estimate'
      )
      and calibration_evaluation_id is not null
      and calculated_at is not null
      and calculation_fingerprint is not null
      and evidence_version = 'phase-13-joren-ruleset-1'
      and review_reason = 'athlete_confirmation_required'
      and review_status in (
        'pending_athlete_confirmation',
        'confirmed_by_athlete',
        'rejected_by_athlete'
      )
      and jsonb_array_length(metric_profiles) = 1
    )
    or (
      setup_method = 'calculated'
      and zone_model_version = 'start23-two-anchor-hr-zones-1'
      and ruleset_version = 'phase-13-joren-ruleset-1'
      and (
        (discipline = 'run'
          and source_method is not distinct from 'start23_week1_run_calibration_v2')
        or (discipline = 'bike'
          and source_method is not distinct from 'start23_week1_bike_calibration_v2')
      )
      and source_quality in (
        'reviewed_field_threshold', 'submaximal_calibration_estimate'
      )
      and calibration_evaluation_id is not null
      and calculated_at is not null
      and calculation_fingerprint is not null
      and evidence_version = 'start23-two-anchor-hr-zones-1'
      and review_reason = 'athlete_confirmation_required'
      and review_status in (
        'pending_athlete_confirmation',
        'confirmed_by_athlete',
        'rejected_by_athlete'
      )
      and jsonb_array_length(metric_profiles) = 1
    )
  );

create or replace function private.require_trusted_zone_metadata()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
begin
  if new.setup_method = 'fallback' then
    if current_setting('start23.trusted_fallback', true) is distinct from 'on' then
      raise exception 'fallback zones require the trusted backend RPC'
        using errcode = '42501';
    end if;
    if new.requires_review is distinct from true
       or new.review_reason <> 'fallback_unvalidated'
       or new.ruleset_version <> 'phase-3-ruleset-2' then
      raise exception 'fallback review metadata is server-controlled'
        using errcode = '23514';
    end if;
    new.source_method := 'tanaka_karvonen_age_hrrest';
    new.source_quality := 'estimated';
    new.review_status := 'confirmed_by_athlete';
  elsif new.setup_method = 'manual' then
    if new.requires_review is distinct from true
       or new.review_reason <> 'soft_range_not_configured'
       or new.ruleset_version <> 'phase-3-ruleset-2' then
      raise exception 'manual zone review metadata is server-controlled'
        using errcode = '23514';
    end if;
    new.source_method := 'athlete_entered';
    new.source_quality := 'athlete_entered';
    new.review_status := 'confirmed_by_athlete';
  elsif new.setup_method = 'calculated' then
    if current_setting('start23.trusted_calculated_zone', true)
         is distinct from 'on' then
      raise exception 'calculated zones require the trusted backend RPC'
        using errcode = '42501';
    end if;
    if new.requires_review is distinct from true
       or new.review_reason <> 'athlete_confirmation_required'
       or not ((new.ruleset_version = 'start23-zone-model-1.0'
         and new.zone_model_version = 'start23-zone-model-1.0'
         and new.evidence_version = 'voorstel-start23-zone-1-5-rekenmodel-v1.0')
         or (new.ruleset_version = 'phase-13-joren-ruleset-1'
         and new.zone_model_version = 'phase-13-joren-ruleset-1'
         and new.evidence_version = 'phase-13-joren-ruleset-1')
         or (new.ruleset_version = 'phase-13-joren-ruleset-1'
         and new.zone_model_version = 'start23-two-anchor-hr-zones-1'
         and new.evidence_version = 'start23-two-anchor-hr-zones-1'))
       or new.review_status <> 'pending_athlete_confirmation' then
      raise exception 'calculated zone provenance is server-controlled'
        using errcode = '23514';
    end if;
  end if;
  return new;
end;
$$;

create or replace function public.save_calculated_zone_profile_r5(
  p_athlete_id uuid,
  p_profile jsonb
)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_model text := coalesce(p_profile -> 'metric_profiles' -> 0 ->> 'zone_model_version', '');
  v_profile public.zone_profile_versions;
  v_existing public.zone_profile_versions;
  v_evaluation public.calibration_evaluations;
  v_decision public.calibration_threshold_decisions;
  v_proposal public.change_proposals;
  v_metric jsonb;
  v_metric_count integer;
  v_primary_count integer := 0;
  v_active_id uuid;
  v_version integer;
  v_source_quality text;
  v_source_method text;
  v_evaluation_id uuid;
  v_original_trusted text :=
    current_setting('start23.trusted_calculated_zone', true);
  v_original_critical_write text :=
    current_setting('start23.critical_write', true);
begin
  if coalesce((select auth.jwt() ->> 'role'), '') <> 'service_role' then
    raise exception 'trusted backend authorization required'
      using errcode = '42501';
  end if;
  if p_athlete_id is null
     or not exists (select 1 from auth.users where id = p_athlete_id) then
    raise exception 'athlete not found' using errcode = 'P0002';
  end if;
  if jsonb_typeof(p_profile) <> 'object'
     or not p_profile ?& array[
       'discipline', 'source_method', 'source_quality', 'metric_profiles',
       'input_fingerprint', 'calibration_evaluation_id'
     ]
     or p_profile ?| array[
       'athlete_id', 'user_id', 'tss', 'rtss', 'planned_tss',
       'realized_tss', 'private_load', 'load'
     ]
     or p_profile ->> 'discipline' not in ('swim', 'bike', 'run')
     or p_profile ->> 'input_fingerprint' !~ '^[a-f0-9]{64}$'
     or jsonb_typeof(p_profile -> 'metric_profiles') <> 'array'
     or jsonb_array_length(p_profile -> 'metric_profiles') not between 1 and 2 then
    raise exception 'invalid calculated zone payload' using errcode = '23514';
  end if;

  v_source_quality := p_profile ->> 'source_quality';
  v_source_method := p_profile ->> 'source_method';
  v_evaluation_id := nullif(
    p_profile ->> 'calibration_evaluation_id',
    ''
  )::uuid;

  if v_model in ('phase-13-joren-ruleset-1', 'start23-two-anchor-hr-zones-1')
     and v_source_quality <> 'reviewed_field_threshold' then
    raise exception 'Phase 13 calibration requires attributable evaluation' using errcode = '23514';
  end if;
  if v_source_quality = 'athlete_entered' then
    if v_source_method <> 'athlete_entered' or v_evaluation_id is not null then
      raise exception 'athlete-entered zone provenance is inconsistent'
        using errcode = '23514';
    end if;
  elsif v_source_quality = 'reviewed_field_threshold' then
    if v_evaluation_id is null then
      raise exception 'field threshold requires an evaluation'
        using errcode = '23514';
    end if;
    select * into v_evaluation
    from public.calibration_evaluations
    where id = v_evaluation_id
      and athlete_id = p_athlete_id
      and discipline = p_profile ->> 'discipline'
      and status = 'threshold_estimated'
      and requires_athlete_confirmation
      and zone_model_version = v_model;
    if not found then
      raise exception 'pending calibration evaluation not found'
        using errcode = 'P0002';
    end if;
    if v_evaluation.zone_profiles is distinct from p_profile -> 'metric_profiles'
       or v_source_method is distinct from v_evaluation.protocol_id then
      raise exception 'field-test zone calculation does not match its evaluation'
        using errcode = '23514';
    end if;
  else
    raise exception 'unsupported calculated zone source quality'
      using errcode = '23514';
  end if;

  v_metric_count := jsonb_array_length(p_profile -> 'metric_profiles');
  for v_metric in
    select value from jsonb_array_elements(p_profile -> 'metric_profiles')
  loop
    if jsonb_typeof(v_metric) <> 'object'
       or not v_metric ?& array[
         'metric_kind', 'source_value', 'is_primary', 'boundary_source',
         'zone_model_version', 'boundaries'
       ]
       or v_metric ->> 'zone_model_version' <> v_model
       or v_model not in (
         'start23-zone-model-1.0',
         'phase-13-joren-ruleset-1',
         'start23-two-anchor-hr-zones-1'
       )
       or v_metric ->> 'boundary_source'
          not in ('model_derived', 'athlete_entered')
       or (v_metric ->> 'source_value')::numeric <= 0
       or jsonb_typeof(v_metric -> 'boundaries') <> 'array'
       or jsonb_array_length(v_metric -> 'boundaries') <> 5
       or (
         select count(distinct (boundary ->> 'zone_number')::integer)
         from jsonb_array_elements(v_metric -> 'boundaries') boundary
         where (boundary ->> 'zone_number')::integer between 1 and 5
       ) <> 5 then
      raise exception 'invalid calculated metric profile'
        using errcode = '23514';
    end if;
    if (v_metric ->> 'is_primary')::boolean then
      v_primary_count := v_primary_count + 1;
    end if;
    if not (
      (
        p_profile ->> 'discipline' = 'swim'
        and v_metric ->> 'metric_kind' = 'swim_css_seconds_per_100m'
      )
      or (
        p_profile ->> 'discipline' = 'bike'
        and v_metric ->> 'metric_kind' in (
          'bike_ftp_watts', 'bike_threshold_heart_rate_bpm'
        )
      )
      or (
        p_profile ->> 'discipline' = 'run'
        and v_metric ->> 'metric_kind' in (
          'run_threshold_pace_seconds_per_km', 'run_lthr_bpm'
        )
      )
    ) then
      raise exception 'calculated metric does not belong to discipline'
        using errcode = '23514';
    end if;
  end loop;
  if v_primary_count <> 1 then
    raise exception 'exactly one calculated metric must be primary'
      using errcode = '23514';
  end if;

  perform pg_advisory_xact_lock(hashtextextended(
    p_athlete_id::text || ':' || (p_profile ->> 'discipline'),
    0
  ));

  select * into v_existing
  from public.zone_profile_versions
  where athlete_id = p_athlete_id
    and discipline = p_profile ->> 'discipline'
    and setup_method = 'calculated'
    and status in ('pending', 'active')
    and calculation_fingerprint = p_profile ->> 'input_fingerprint';
  if found then
    select * into v_proposal
    from public.change_proposals
    where target_zone_profile_id = v_existing.id
      and athlete_id = p_athlete_id;
    if v_evaluation_id is not null then
      select * into v_decision
      from public.calibration_threshold_decisions
      where evaluation_id = v_evaluation_id
        and athlete_id = p_athlete_id;
    end if;
    return jsonb_build_object(
      'profile_id', v_existing.id,
      'version', v_existing.version,
      'status', v_existing.status,
      'proposal_id', v_proposal.id,
      'evaluation_id', v_evaluation_id,
      'state', case when v_evaluation_id is null then null else 'accepted' end,
      'zone_profile_id', v_existing.id,
      'zone_proposal_id', v_proposal.id,
      'base_zone_profile_id', v_proposal.base_zone_profile_id,
      'decided_at', v_decision.decided_at
    );
  end if;

  if v_evaluation_id is not null then
    select * into v_decision
    from public.calibration_threshold_decisions
    where evaluation_id = v_evaluation_id
      and athlete_id = p_athlete_id;
    if found then
      return to_jsonb(v_decision) - 'athlete_id';
    end if;
  end if;

  select id into v_active_id
  from public.zone_profile_versions
  where athlete_id = p_athlete_id
    and discipline = p_profile ->> 'discipline'
    and status = 'active'
  for update;

  select coalesce(max(version), 0) + 1 into v_version
  from public.zone_profile_versions
  where athlete_id = p_athlete_id
    and discipline = p_profile ->> 'discipline';

  perform set_config('start23.critical_write', 'on', true);
  perform set_config('start23.trusted_calculated_zone', 'on', true);

  insert into public.zone_profile_versions (
    athlete_id,
    discipline,
    version,
    setup_method,
    status,
    validated,
    fallback_active,
    needs_testing,
    requires_review,
    review_reason,
    ruleset_version,
    zone_model_version,
    source_method,
    source_quality,
    calculated_at,
    review_status,
    evidence_version,
    metric_profiles,
    calculation_fingerprint,
    calibration_evaluation_id
  ) values (
    p_athlete_id,
    p_profile ->> 'discipline',
    v_version,
    'calculated',
    'pending',
    false,
    false,
    false,
    true,
    'athlete_confirmation_required',
    -- The two-anchor zone model runs under the Phase 13 load/planning ruleset.
    case when v_model = 'start23-two-anchor-hr-zones-1'
         then 'phase-13-joren-ruleset-1' else v_model end,
    v_model,
    v_source_method,
    v_source_quality,
    statement_timestamp(),
    'pending_athlete_confirmation',
    case when v_model in (
           'phase-13-joren-ruleset-1', 'start23-two-anchor-hr-zones-1'
         ) then v_model
         else 'voorstel-start23-zone-1-5-rekenmodel-v1.0' end,
    p_profile -> 'metric_profiles',
    p_profile ->> 'input_fingerprint',
    v_evaluation_id
  ) returning * into v_profile;

  insert into public.change_proposals (
    athlete_id,
    kind,
    target_zone_profile_id,
    base_zone_profile_id,
    reason_codes,
    public_explanation,
    ruleset_version
  ) values (
    p_athlete_id,
    'zone_update',
    v_profile.id,
    v_active_id,
    array['calculated_zone_profile_requires_approval'],
    'Nieuwe berekende zones staan klaar. Je actieve zones wijzigen pas na jouw bevestiging.',
    case when v_model = 'start23-two-anchor-hr-zones-1'
         then 'phase-13-joren-ruleset-1' else v_model end
  ) returning * into v_proposal;

  if v_evaluation_id is not null then
    insert into public.calibration_threshold_decisions (
      evaluation_id,
      athlete_id,
      state,
      zone_profile_id,
      zone_proposal_id,
      base_zone_profile_id
    ) values (
      v_evaluation_id,
      p_athlete_id,
      'accepted',
      v_profile.id,
      v_proposal.id,
      v_active_id
    ) returning * into v_decision;
  end if;

  perform set_config(
    'start23.trusted_calculated_zone',
    coalesce(v_original_trusted, ''),
    true
  );
  perform set_config(
    'start23.critical_write',
    coalesce(v_original_critical_write, ''),
    true
  );

  return jsonb_build_object(
    'profile_id', v_profile.id,
    'version', v_profile.version,
    'status', v_profile.status,
    'proposal_id', v_proposal.id,
    'evaluation_id', v_evaluation_id,
    'state', case when v_evaluation_id is null then null else 'accepted' end,
    'zone_profile_id', v_profile.id,
    'zone_proposal_id', v_proposal.id,
    'base_zone_profile_id', v_active_id,
    'decided_at', v_decision.decided_at
  );
end;
$$;

create or replace function public.save_calculated_zone_profile(
  p_athlete_id uuid,
  p_profile jsonb
)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_model text := coalesce(
    p_profile -> 'metric_profiles' -> 0 ->> 'zone_model_version',
    ''
  );
  v_source_quality text := p_profile ->> 'source_quality';
  v_source_method text := p_profile ->> 'source_method';
  v_discipline text := p_profile ->> 'discipline';
  v_evaluation_id uuid := nullif(
    p_profile ->> 'calibration_evaluation_id',
    ''
  )::uuid;
  v_evaluation public.calibration_evaluations;
  v_forward_profile jsonb := p_profile;
  v_result jsonb;
  v_original_trusted text :=
    current_setting('start23.trusted_calculated_zone', true);
  v_original_critical text :=
    current_setting('start23.critical_write', true);
begin
  if coalesce((select auth.jwt() ->> 'role'), '') <> 'service_role' then
    raise exception 'trusted backend authorization required'
      using errcode = '42501';
  end if;

  if v_model = 'phase-13-joren-ruleset-1'
     and v_source_quality not in (
       'reviewed_field_threshold', 'submaximal_calibration_estimate'
     ) then
    raise exception 'Phase 13 calibration requires attributable evaluation'
      using errcode = '23514';
  end if;

  if (v_model = 'start23-two-anchor-hr-zones-1' or v_source_method in (
        'start23_week1_run_calibration_v2', 'start23_week1_bike_calibration_v2'
      )) and v_source_quality is distinct from 'submaximal_calibration_estimate' then
    raise exception 'submaximal calibration provenance is inconsistent'
      using errcode = '23514';
  end if;

  if v_source_quality = 'submaximal_calibration_estimate' then
    -- v1 keeps the Phase 13 HR-anchor model; v2 (run/bike) must use the
    -- two-anchor model and nothing else may claim it.
    if v_evaluation_id is null
       or v_discipline not in ('swim', 'bike', 'run')
       or coalesce(v_source_method, '') not in (
         'start23_week1_' || v_discipline || '_calibration_v1',
         'start23_week1_' || v_discipline || '_calibration_v2'
       )
       or (v_model = 'start23-two-anchor-hr-zones-1')
          is distinct from (
            v_source_method = 'start23_week1_' || v_discipline || '_calibration_v2'
          ) then
      raise exception 'submaximal calibration provenance is inconsistent'
        using errcode = '23514';
    end if;

    select * into v_evaluation
    from public.calibration_evaluations evaluation
    where evaluation.id = v_evaluation_id
      and evaluation.athlete_id = p_athlete_id
      and evaluation.discipline = v_discipline
      and evaluation.protocol_id = v_source_method
      and evaluation.status = 'threshold_estimated'
      and evaluation.requires_athlete_confirmation
      and evaluation.zone_model_version = v_model;
    if not found then
      raise exception 'pending submaximal calibration evaluation not found'
        using errcode = 'P0002';
    end if;
    if v_evaluation.zone_profiles is distinct from p_profile -> 'metric_profiles' then
      raise exception 'submaximal zone calculation does not match its evaluation'
        using errcode = '23514';
    end if;

    v_forward_profile := jsonb_set(
      p_profile,
      '{source_quality}',
      to_jsonb('reviewed_field_threshold'::text),
      false
    );
  end if;

  v_result := public.save_calculated_zone_profile_r5(
    p_athlete_id,
    v_forward_profile
  );

  if v_source_quality = 'submaximal_calibration_estimate' then
    perform set_config('start23.trusted_calculated_zone', 'on', true);
    perform set_config('start23.critical_write', 'on', true);
    update public.zone_profile_versions
    set source_quality = 'submaximal_calibration_estimate'
    where id = (v_result ->> 'zone_profile_id')::uuid
      and athlete_id = p_athlete_id
      and calibration_evaluation_id = v_evaluation_id;
    if not found then
      raise exception 'calculated zone profile was not persisted'
        using errcode = 'P0002';
    end if;
    perform set_config(
      'start23.critical_write',
      coalesce(v_original_critical, ''),
      true
    );
    perform set_config(
      'start23.trusted_calculated_zone',
      coalesce(v_original_trusted, ''),
      true
    );
  end if;

  return v_result;
end;
$$;

create or replace function private.enforce_current_calibration_observation_contract()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
declare
  v_is_current_result boolean :=
    (
      new.protocol_id = 'start23_week1_run_calibration_v1'
      and new.discipline = 'run'
      and new.segment_id in ('comfortable_20min', 'steady_8min_optional')
    )
    or (
      new.protocol_id = 'start23_week1_bike_calibration_v1'
      and new.discipline = 'bike'
      and new.segment_id in ('comfortable_20min', 'steady_10min_optional')
    )
    or (
      new.protocol_id = 'start23_week1_run_calibration_v2'
      and new.discipline = 'run'
      and new.segment_id in ('comfortable_20min', 'max_20min')
    )
    or (
      new.protocol_id = 'start23_week1_bike_calibration_v2'
      and new.discipline = 'bike'
      and new.segment_id in ('comfortable_20min', 'max_30min')
    )
    or (
      new.protocol_id = 'start23_swim_css_400_200_v1'
      and new.discipline = 'swim'
      and new.segment_id in ('tt_400m', 'tt_200m')
    )
    or (
      new.protocol_id = 'start23_week1_swim_calibration_v1'
      and new.discipline = 'swim'
      and new.segment_id in ('4x200_comfortable', '4x100_steady')
    );
begin
  if not v_is_current_result
     or new.payload ->> 'completed' <> 'true'
     or new.payload ->> 'quality_status' <> 'sufficient' then
    return new;
  end if;

  if new.payload ->> 'reported_block_rpe' is null
     or (new.payload ->> 'reported_block_rpe')::integer not between 1 and 10 then
    raise exception 'current calibration result requires reported block RPE'
      using errcode = '23514';
  end if;

  if new.discipline in ('run', 'bike')
     and (
       new.payload ->> 'average_heart_rate_bpm' is null
       or (new.payload ->> 'average_heart_rate_bpm')::numeric <= 0
     ) then
    raise exception 'current run/bike calibration requires measured average HR'
      using errcode = '23514';
  end if;

  if new.discipline = 'swim'
     and (
       new.payload ->> 'elapsed_time_seconds' is null
       or (new.payload ->> 'elapsed_time_seconds')::numeric <= 0
       or new.payload ->> 'distance_meters' is null
       or (new.payload ->> 'distance_meters')::integer <= 0
     ) then
    raise exception 'current swim calibration requires elapsed time and distance'
      using errcode = '23514';
  end if;

  return new;
end;
$$;

comment on table private.calibration_protocol_lifecycle is
  'Registry mirror of current versus historical calibration protocols; run/bike v2 superseded v1 on 2026-11-28.';

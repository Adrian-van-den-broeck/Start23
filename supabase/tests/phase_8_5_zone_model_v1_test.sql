begin;

create extension if not exists pgtap with schema extensions;
set local search_path = public, extensions;
select no_plan();

select has_table(
  'public',
  'calibration_threshold_decisions',
  'threshold decisions are persisted separately from zone decisions'
);
select has_column(
  'public', 'zone_profile_versions', 'metric_profiles',
  'calculated multi-metric ranges are stored on the immutable zone version'
);
select has_column(
  'public', 'zone_profile_versions', 'evidence_version',
  'calculated zone evidence provenance is stored'
);
select has_column(
  'public', 'calibration_evaluations', 'zone_profiles',
  'field-test evaluations persist their deterministic candidates'
);

select ok(
  (
    select relrowsecurity and relforcerowsecurity
    from pg_class
    where oid = 'public.calibration_threshold_decisions'::regclass
  ),
  'threshold decisions have enabled and forced RLS'
);
select ok(
  not has_table_privilege(
    'anon', 'public.calibration_threshold_decisions', 'select'
  )
  and has_table_privilege(
    'authenticated', 'public.calibration_threshold_decisions', 'select'
  )
  and not has_table_privilege(
    'authenticated', 'public.calibration_threshold_decisions', 'insert'
  ),
  'threshold decisions expose owner reads but no direct athlete writes'
);
select ok(
  not has_function_privilege(
    'authenticated',
    'public.save_calculated_zone_profile(uuid,jsonb)',
    'execute'
  )
  and has_function_privilege(
    'service_role',
    'public.save_calculated_zone_profile(uuid,jsonb)',
    'execute'
  )
  and not has_function_privilege(
    'authenticated',
    'public.reject_calibration_threshold(uuid,uuid)',
    'execute'
  ),
  'calculated profile and threshold-decision writes remain backend-only'
);

insert into auth.users (id)
values
  ('a0000000-0000-0000-0000-000000000105'),
  ('b0000000-0000-0000-0000-000000000105');

insert into public.athlete_profiles (
  athlete_id, timezone, timezone_source, timezone_confirmed_at,
  onboarding_status
)
values
  (
    'a0000000-0000-0000-0000-000000000105', 'Europe/Amsterdam',
    'manual', statement_timestamp(), 'in_progress'
  ),
  (
    'b0000000-0000-0000-0000-000000000105', 'Europe/Amsterdam',
    'manual', statement_timestamp(), 'in_progress'
  );

select set_config('start23.critical_write', 'on', true);
insert into public.activities (
  id,
  athlete_id,
  idempotency_key,
  request_fingerprint,
  discipline,
  started_at,
  timezone,
  duration_minutes,
  match_status
) values (
  'aa000000-0000-0000-0000-000000000105',
  'a0000000-0000-0000-0000-000000000105',
  'aa100000-0000-0000-0000-000000000105',
  repeat('a', 64),
  'run',
  '2026-08-24T10:00:00Z',
  'Europe/Amsterdam',
  50,
  'unmatched'
);
select set_config('start23.critical_write', '', true);

create temporary table zone_model_fixture as
select jsonb_build_array(
  jsonb_build_object(
    'metric_kind', 'run_threshold_pace_seconds_per_km',
    'source_value', '300',
    'is_primary', true,
    'boundary_source', 'model_derived',
    'zone_model_version', 'start23-zone-model-1.0',
    'boundaries', jsonb_build_array(
      jsonb_build_object(
        'zone_number', 1, 'lower_value', '385', 'upper_value', null
      ),
      jsonb_build_object(
        'zone_number', 2, 'lower_value', '341', 'upper_value', '385'
      ),
      jsonb_build_object(
        'zone_number', 3, 'lower_value', '316', 'upper_value', '341'
      ),
      jsonb_build_object(
        'zone_number', 4, 'lower_value', '294', 'upper_value', '316'
      ),
      jsonb_build_object(
        'zone_number', 5, 'lower_value', '0', 'upper_value', '294'
      )
    )
  )
) as metric_profiles;
grant select on zone_model_fixture to service_role;

create temporary table two_anchor_calibration_fixture as
select jsonb_build_array(
  jsonb_build_object(
    'metric_kind', 'run_lthr_bpm',
    'source_value', '180',
    'is_primary', true,
    'boundary_source', 'model_derived',
    'zone_model_version', 'start23-two-anchor-hr-zones-1',
    'boundaries', jsonb_build_array(
      jsonb_build_object(
        'zone_number', 1, 'lower_value', null, 'upper_value', '129'
      ),
      jsonb_build_object(
        'zone_number', 2, 'lower_value', '130', 'upper_value', '145'
      ),
      jsonb_build_object(
        'zone_number', 3, 'lower_value', '146', 'upper_value', '162'
      ),
      jsonb_build_object(
        'zone_number', 4, 'lower_value', '163', 'upper_value', '180'
      ),
      jsonb_build_object(
        'zone_number', 5, 'lower_value', '181', 'upper_value', null
      )
    )
  )
) as metric_profiles;
grant select on two_anchor_calibration_fixture to service_role;

select set_config('request.jwt.claims', '{"role":"service_role"}', true);
set local role service_role;

create temporary table known_zone_result as
select public.save_calculated_zone_profile(
  'a0000000-0000-0000-0000-000000000105',
  jsonb_build_object(
    'discipline', 'run',
    'source_method', 'athlete_entered',
    'source_quality', 'athlete_entered',
    'metric_profiles', (select metric_profiles from zone_model_fixture),
    'input_fingerprint', repeat('b', 64),
    'calibration_evaluation_id', null
  )
) as result;
grant select on known_zone_result to authenticated, service_role;

reset role;
select is(
  (select result ->> 'status' from known_zone_result),
  'pending',
  'known thresholds produce a pending calculated zone version'
);
select is(
  (
    select count(*)::integer
    from public.zone_profile_versions
    where athlete_id = 'a0000000-0000-0000-0000-000000000105'
      and status = 'active'
  ),
  0,
  'a calculated version is never auto-activated, including the first version'
);
select is(
  (
    select base_zone_profile_id
    from public.change_proposals
    where id = (select (result ->> 'proposal_id')::uuid from known_zone_result)
  ),
  null,
  'the first calculated proposal records an explicit null base version'
);

select set_config(
  'request.jwt.claims',
  '{"sub":"a0000000-0000-0000-0000-000000000105","role":"authenticated"}',
  true
);
set local request.jwt.claim.sub =
  'a0000000-0000-0000-0000-000000000105';
set local role authenticated;

select is(
  public.approve_zone_proposal(
    (select (result ->> 'proposal_id')::uuid from known_zone_result),
    null
  ) ->> 'state',
  'applied',
  'explicit athlete confirmation activates the first calculated version'
);

reset role;
select is(
  (
    select review_status
    from public.zone_profile_versions
    where id = (select (result ->> 'profile_id')::uuid from known_zone_result)
  ),
  'confirmed_by_athlete',
  'activation records athlete review separately from calculation provenance'
);

select set_config(
  'request.jwt.claims',
  '{"sub":"a0000000-0000-0000-0000-000000000105","role":"authenticated"}',
  true
);
set local request.jwt.claim.sub =
  'a0000000-0000-0000-0000-000000000105';
set local role authenticated;
select lives_ok(
  $q$select public.save_calibration_observation(
    jsonb_build_object(
      'activity_id', 'aa000000-0000-0000-0000-000000000105',
      'planned_workout_id', null,
      'protocol_id', 'start23_week1_run_calibration_v2',
      'discipline', 'run',
      'segment_id', 'comfortable_20min',
      'performed_at', '2026-08-24T10:00:00Z',
      'completed', true,
      'interrupted', false,
      'quality_status', 'sufficient',
      'target_rpe', 4,
      'duration_seconds', 1200,
      'reported_block_rpe', 4,
      'reported_session_rpe', null,
      'steady_execution', 'yes',
      'average_heart_rate_bpm', 145,
      'ending_heart_rate_bpm', null,
      'average_heart_rate_last_20min_bpm', null,
      'average_power_watts', null,
      'average_power_last_20min_watts', null,
      'average_pace_seconds_per_km', null,
      'elapsed_time_seconds', null,
      'pool_length_meters', null,
      'stroke', null,
      'equipment', null,
      'rest_time_seconds', null,
      'data_completeness', null,
      'stable_segment', null,
      'power_source_calibrated', null,
      'repetitions', '[]'::jsonb
    ),
    repeat('f', 64)
  )$q$,
  'current run calibration observation can be persisted'
);
select throws_ok(
  $q$select public.save_calibration_observation(
    payload || jsonb_build_object(
      'segment_id', 'max_20min', 'performed_at', '2026-08-24T10:25:00Z',
      'target_rpe', 9, 'reported_block_rpe', null, 'average_heart_rate_bpm', 180
    ),
    repeat('a', 64)
  ) from public.calibration_observations
  where protocol_id = 'start23_week1_run_calibration_v2'
    and segment_id = 'comfortable_20min'$q$,
  '23514', 'current calibration result requires reported block RPE',
  'the maximal run anchor requires a reported block RPE'
);
select lives_ok(
  $q$select public.save_calibration_observation(
    payload || jsonb_build_object(
      'segment_id', 'max_20min', 'performed_at', '2026-08-24T10:25:00Z',
      'target_rpe', 9, 'reported_block_rpe', 9, 'average_heart_rate_bpm', 180
    ),
    repeat('a', 64)
  ) from public.calibration_observations
  where protocol_id = 'start23_week1_run_calibration_v2'
    and segment_id = 'comfortable_20min'$q$,
  'the second run anchor can be persisted for the same calibration activity'
);

reset role;

select set_config('request.jwt.claims', '{"role":"service_role"}', true);
set local role service_role;

create temporary table field_evaluation as
select public.save_calibration_evaluation(
  'a0000000-0000-0000-0000-000000000105',
  jsonb_build_object(
    'activity_id', 'aa000000-0000-0000-0000-000000000105',
    'protocol_id', 'start23_week1_run_calibration_v2',
    'discipline', 'run',
    'ruleset_version', 'phase-13-joren-ruleset-1',
    'status', 'threshold_estimated',
    'threshold_status', 'threshold_estimated',
    'zone_status', 'pending_athlete_confirmation',
    'confidence', 'medium',
    'reason_codes', jsonb_build_array(
      'zone_profile_pending_athlete_confirmation'
    ),
    'thresholds', jsonb_build_array(
      jsonb_build_object(
        'metric_kind', 'run_lthr_bpm', 'value', '180'
      )
    ),
    'zone_model_version', 'start23-two-anchor-hr-zones-1',
    'zone_profiles', (select metric_profiles from two_anchor_calibration_fixture),
    'requires_athlete_confirmation', true,
    'review_status', 'pending_athlete_confirmation'
  ),
  repeat('c', 64)
) as result;
grant select on field_evaluation to authenticated, service_role;

select throws_ok(
  $q$select public.save_calibration_evaluation(
    'a0000000-0000-0000-0000-000000000105',
    result || jsonb_build_object('zone_model_version', 'phase-13-joren-ruleset-1'),
    repeat('8', 64)
  ) from field_evaluation$q$,
  '23514',
  'new row for relation "calibration_evaluations" violates check constraint "calibration_evaluations_two_anchor_provenance"',
  'v2 evaluation persistence rejects the single-anchor zone model'
);

select throws_ok(
  $q$select public.save_calculated_zone_profile(
    'a0000000-0000-0000-0000-000000000105',
    jsonb_build_object(
      'discipline', 'run',
      'source_method', 'start23_week1_run_calibration_v2',
      'source_quality', 'reviewed_field_threshold',
      'metric_profiles', (select metric_profiles from two_anchor_calibration_fixture),
      'input_fingerprint', repeat('9', 64),
      'calibration_evaluation_id', (select result ->> 'id' from field_evaluation)
    )
  )$q$,
  '23514', 'submaximal calibration provenance is inconsistent',
  'two-anchor profiles cannot claim reviewed field-test provenance'
);

create temporary table threshold_acceptance as
select public.save_calculated_zone_profile(
  'a0000000-0000-0000-0000-000000000105',
  jsonb_build_object(
    'discipline', 'run',
    'source_method', 'start23_week1_run_calibration_v2',
    'source_quality', 'submaximal_calibration_estimate',
    'metric_profiles', (select metric_profiles from two_anchor_calibration_fixture),
    'input_fingerprint', repeat('d', 64),
    'calibration_evaluation_id',
      (select result ->> 'id' from field_evaluation)
  )
) as result;
grant select on threshold_acceptance to authenticated, service_role;

select is(
  (select result ->> 'state' from threshold_acceptance),
  'accepted',
  'threshold confirmation is persisted as its own decision'
);

reset role;
select is(
  (
    select count(*)::integer
    from public.zone_profile_versions
    where athlete_id = 'a0000000-0000-0000-0000-000000000105'
      and status = 'active'
  ),
  1,
  'confirming a threshold leaves the prior active zones unchanged'
);
select is(
  (
    select count(*)::integer
    from public.zone_profile_versions
    where athlete_id = 'a0000000-0000-0000-0000-000000000105'
      and status = 'pending'
  ),
  1,
  'threshold confirmation creates a separately pending zone proposal'
);

select set_config('request.jwt.claims', '{"role":"service_role"}', true);
set local role service_role;

create temporary table rejected_evaluation as
select public.save_calibration_evaluation(
  'a0000000-0000-0000-0000-000000000105',
  jsonb_build_object(
    'activity_id', 'aa000000-0000-0000-0000-000000000105',
    'protocol_id', 'start23_week1_run_calibration_v2',
    'discipline', 'run',
    'ruleset_version', 'phase-13-joren-ruleset-1',
    'status', 'threshold_estimated',
    'threshold_status', 'threshold_estimated',
    'zone_status', 'pending_athlete_confirmation',
    'confidence', 'medium',
    'reason_codes', jsonb_build_array(
      'zone_profile_pending_athlete_confirmation'
    ),
    'thresholds', jsonb_build_array(
      jsonb_build_object(
        'metric_kind', 'run_lthr_bpm', 'value', '180'
      )
    ),
    'zone_model_version', 'start23-two-anchor-hr-zones-1',
    'zone_profiles', (select metric_profiles from two_anchor_calibration_fixture),
    'requires_athlete_confirmation', true,
    'review_status', 'pending_athlete_confirmation'
  ),
  repeat('e', 64)
) as result;
grant select on rejected_evaluation to authenticated, service_role;

select is(
  public.reject_calibration_threshold(
    'a0000000-0000-0000-0000-000000000105',
    (select (result ->> 'id')::uuid from rejected_evaluation)
  ) ->> 'state',
  'rejected',
  'an athlete rejection is persisted without generating zones'
);

reset role;
select is(
  (
    select count(*)::integer
    from public.zone_profile_versions
    where calibration_evaluation_id = (
      select (result ->> 'id')::uuid from rejected_evaluation
    )
  ),
  0,
  'a rejected threshold has no calculated zone version'
);

select set_config(
  'request.jwt.claims',
  '{"sub":"b0000000-0000-0000-0000-000000000105","role":"authenticated"}',
  true
);
set local request.jwt.claim.sub =
  'b0000000-0000-0000-0000-000000000105';
set local role authenticated;
select is(
  (select count(*)::integer from public.calibration_threshold_decisions),
  0,
  'RLS hides another athlete threshold decisions'
);

reset role;
select ok(
  not exists (
    select 1
    from information_schema.columns
    where table_schema = 'public'
      and table_name in (
        'zone_profile_versions',
        'calibration_evaluations',
        'calibration_threshold_decisions'
      )
      and lower(column_name) like '%tss%'
  ),
  'the public zone lifecycle contains no TSS fields'
);

select * from finish();
rollback;

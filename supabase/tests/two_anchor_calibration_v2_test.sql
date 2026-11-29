-- Two-anchor run/bike calibration v2 (2026-11-28). Catalog-level contract:
-- v2 is current, run/bike v1 is historical, and every guard that names a
-- calibration protocol or zone model accepts exactly the new combination.
begin;

create extension if not exists pgtap with schema extensions;
set local search_path = public, extensions;
select plan(14);

select ok(
  private.is_current_calibration_protocol(
    'start23_week1_run_calibration_v2', 'run', 'submaximal_calibration'
  )
  and private.is_current_calibration_protocol(
    'start23_week1_bike_calibration_v2', 'bike', 'submaximal_calibration'
  ),
  'run and bike calibration v2 are current selectable protocols'
);

select ok(
  not private.is_current_calibration_protocol(
    'start23_week1_run_calibration_v1', 'run', 'submaximal_calibration'
  )
  and not private.is_current_calibration_protocol(
    'start23_week1_bike_calibration_v1', 'bike', 'submaximal_calibration'
  ),
  'run and bike calibration v1 are historical and read-only'
);

select ok(
  private.is_current_calibration_protocol(
    'start23_week1_swim_calibration_v1', 'swim', 'submaximal_calibration'
  )
  and private.is_current_calibration_protocol(
    'start23_swim_css_400_200_v1', 'swim', 'field_test'
  ),
  'swim calibration and the CSS field test stay current'
);

select ok(
  pg_get_constraintdef(oid) like '%start23_week1_run_calibration_v2%'
  and pg_get_constraintdef(oid) like '%start23_week1_bike_calibration_v2%',
  'zone setups accept the v2 protocols'
)
from pg_constraint
where conrelid = 'public.discipline_zone_setups'::regclass
  and conname = 'discipline_zone_setups_protocol_valid';

select ok(
  pg_get_constraintdef(oid) like '%max_20min%'
  and pg_get_constraintdef(oid) like '%max_30min%',
  'observations accept the v2 maximal block segments'
)
from pg_constraint
where conrelid = 'public.calibration_observations'::regclass
  and conname = 'calibration_observations_protocol_segment_valid';

select ok(
  pg_get_constraintdef(oid) like '%start23_week1_run_calibration_v2%',
  'evaluations accept the v2 protocols'
)
from pg_constraint
where conrelid = 'public.calibration_evaluations'::regclass
  and conname = 'calibration_evaluations_protocol_valid';

select ok(
  pg_get_constraintdef(oid) like '%start23-two-anchor-hr-zones-1%',
  'pending evaluations may carry the two-anchor zone model'
)
from pg_constraint
where conrelid = 'public.calibration_evaluations'::regclass
  and conname = 'calibration_evaluations_pending_consistent';

select ok(
  pg_get_constraintdef(oid) like '%start23-two-anchor-hr-zones-1%',
  'calculated profiles may carry the two-anchor zone model'
)
from pg_constraint
where conrelid = 'public.zone_profile_versions'::regclass
  and conname = 'zone_profile_calculated_metadata_valid';

select ok(
  exists (
    select 1 from pg_constraint
    where conrelid = 'public.zone_profile_versions'::regclass
      and conname = 'zone_profile_source_quality_valid'
  ),
  'the source quality constraint is untouched'
);

select ok(
  prosrc like '%start23-two-anchor-hr-zones-1%',
  'trusted zone metadata accepts the two-anchor evidence combination'
)
from pg_proc
where oid = 'private.require_trusted_zone_metadata()'::regprocedure;

select ok(
  prosrc like '%start23-two-anchor-hr-zones-1%'
  and prosrc like '%then ''phase-13-joren-ruleset-1'' else v_model end%',
  'two-anchor profiles persist under the Phase 13 ruleset'
)
from pg_proc
where oid = 'public.save_calculated_zone_profile_r5(uuid,jsonb)'::regprocedure;

select ok(
  prosrc like '%_calibration_v2%'
  and prosrc like '%is distinct from%',
  'the submaximal wrapper ties the two-anchor model to the v2 protocols'
)
from pg_proc
where oid = 'public.save_calculated_zone_profile(uuid,jsonb)'::regprocedure;

select ok(
  prosrc like '%max_20min%' and prosrc like '%max_30min%',
  'v2 maximal block results require measured average HR and block RPE'
)
from pg_proc
where oid = 'private.enforce_current_calibration_observation_contract()'::regprocedure;

select ok(
  has_function_privilege(
    'service_role', 'public.save_calculated_zone_profile(uuid,jsonb)', 'execute'
  )
  and not has_function_privilege(
    'authenticated', 'public.save_calculated_zone_profile(uuid,jsonb)', 'execute'
  )
  and not has_function_privilege(
    'service_role', 'public.save_calculated_zone_profile_r5(uuid,jsonb)', 'execute'
  ),
  'replacing the functions kept their grants'
);

select * from finish();
rollback;

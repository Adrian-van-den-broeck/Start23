begin;
create extension if not exists pgtap with schema extensions;
set local search_path = public, extensions;
select no_plan();

select has_trigger('public', 'swipe_week_drafts',
  'swipe_week_drafts_validate_v2', 'occurrence-based swipe validation remains');
select ok(
  (select pg_get_triggerdef(oid) like '%joren-planning-ruleset-3%'
   from pg_trigger
   where tgrelid = 'public.swipe_week_drafts'::regclass
     and tgname = 'swipe_week_drafts_validate_v2'),
  'ruleset 3 drafts use the occurrence-based validator'
);
select ok(
  (select pg_get_triggerdef(oid) like '%joren-planning-ruleset-3%'
   from pg_trigger
   where tgrelid = 'public.swipe_week_drafts'::regclass
     and tgname = 'swipe_week_drafts_validate'),
  'ruleset 3 drafts are excluded from the unique-template validator'
);
select ok(
  (select pg_get_constraintdef(oid) like '%joren-planning-ruleset-3%'
   from pg_constraint
   where conrelid = 'public.swipe_week_drafts'::regclass
     and conname = 'swipe_week_drafts_template_arrays_valid'),
  'ruleset 3 drafts may repeat a template'
);
select ok(
  has_function_privilege(
    'service_role', 'public.create_weekly_plan_proposal_v3(uuid,jsonb)', 'execute')
  and not has_function_privilege(
    'authenticated', 'public.create_weekly_plan_proposal_v3(uuid,jsonb)', 'execute'),
  'only the trusted backend can create a proposal'
);

select set_config('request.jwt.claims', '{"role":"service_role"}', true);
select throws_ok(
  $$select public.create_weekly_plan_proposal_v3(
    gen_random_uuid(),
    '{"ruleset_version":"phase-13-joren-ruleset-1",
      "planning_ruleset_version":"joren-planning-ruleset-9"}'::jsonb)$$,
  '23514',
  'planning ruleset provenance is invalid',
  'an unknown planning ruleset is rejected'
);
select throws_ok(
  $$select public.create_weekly_plan_proposal_v3(
    gen_random_uuid(),
    '{"ruleset_version":"phase-13-joren-ruleset-1"}'::jsonb)$$,
  '23514',
  'planning ruleset provenance is invalid',
  'a missing planning ruleset is rejected'
);

select * from finish();
rollback;

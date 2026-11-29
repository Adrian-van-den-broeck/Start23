"""Run the real-token MVP flow against an explicitly supplied staging URL.

Only tagged test Auth users are created, in the dedicated test project named in
START23_VERIFY_PROJECT_REF; the production project is refused before any write.
No response bodies or tokens are logged; failed gates report endpoint/status
and always clean up the test users this run created.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from r6_real_token_security import (
    ROOT,
    VerificationError,
    assert_no_private_load_keys,
    call,
    create_actor,
    delete_user,
    load_env,
    require_status,
)
from verification_target import require_test_project


def main() -> None:
    if len(sys.argv) != 2 or not sys.argv[1].startswith("https://r6-api-"):
        raise VerificationError("provide the explicit r6-api staging HTTPS URL")
    api = sys.argv[1].rstrip("/")
    env = load_env(ROOT / "backend" / ".env")
    db = require_test_project(env["START23_SUPABASE_URL"])
    project_ref = db.removeprefix("https://").removesuffix(".supabase.co")
    key = env["START23_SUPABASE_PUBLISHABLE_KEY"]
    secret = env["START23_SUPABASE_SECRET_KEY"]
    cli = os.environ.get("R6_SUPABASE_CLI")
    if not cli:
        raise VerificationError(
            "R6_SUPABASE_CLI is required for the guarded legacy fixture"
        )
    users: list[str] = []
    actors: list[tuple[str, str, str, str]] = []
    today = datetime.now(timezone.utc).date()
    monday = today - timedelta(days=today.weekday())

    def development_query(sql):
        result = subprocess.run(
            [
                cli,
                "db",
                "query",
                "--linked",
                "--project-ref",
                project_ref,
                sql,
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        payload = json.loads(result.stdout)
        if result.returncode or payload.get("_tag") == "Error":
            raise VerificationError("guarded development query failed")
        return payload["rows"]

    def request(token, method, path, body=None, statuses=None, headers=None):
        response = call(
            api,
            method,
            "/api/v1" + path,
            api_key=key,
            bearer=token,
            body=body,
            extra_headers=headers,
            timeout_seconds=20,
        )
        if response.status not in (statuses or {200, 201}):
            assert_no_private_load_keys(response.payload)
            error = (
                response.payload.get("error", {})
                if isinstance(response.payload, dict)
                else {}
            )
            if isinstance(error, dict):
                print("Public failure:", error.get("code"), error.get("message"))
        payload = require_status(response, statuses or {200, 201}, method + " " + path)
        assert_no_private_load_keys(payload)
        return payload

    try:
        for label in ("a", "b"):
            if label == "a":
                email = f"start23-r6-signup-{secrets.token_hex(10)}@example.com"
                password = f"R6!{secrets.token_urlsafe(32)}a9"
                signed_up = require_status(
                    call(
                        db,
                        "POST",
                        "/auth/v1/signup",
                        api_key=key,
                        bearer=key,
                        body={
                            "email": email,
                            "password": password,
                            "data": {"purpose": "phase-13-14-r6"},
                        },
                    ),
                    {200},
                    "client signup",
                )
                auth_id = str(signed_up["user"]["id"])
                users.append(auth_id)
                require_status(
                    call(
                        db,
                        "PUT",
                        f"/auth/v1/admin/users/{auth_id}",
                        api_key=secret,
                        bearer=secret,
                        body={"email_confirm": True},
                    ),
                    {200},
                    "confirm development signup fixture",
                )
                signed_in = require_status(
                    call(
                        db,
                        "POST",
                        "/auth/v1/token?grant_type=password",
                        api_key=key,
                        bearer=key,
                        body={"email": email, "password": password},
                    ),
                    {200},
                    "sign in client signup",
                )
                token = str(signed_in["access_token"])
            else:
                auth_id, token = create_actor(db, key, secret, label)
                users.append(auth_id)
            if label == "b":
                before_fixture = development_query(
                    "select exists(select 1 from auth.users "
                    f"where id = '{UUID(auth_id)}'::uuid) as auth_exists, "
                    "exists(select 1 from private.athlete_identity_map "
                    f"where auth_user_id = '{UUID(auth_id)}'::uuid) as mapping_exists"
                )
                if before_fixture != [{"auth_exists": True, "mapping_exists": True}]:
                    raise VerificationError("legacy fixture actor identity is missing")
                fixture = (
                    ROOT / "scripts" / "r6_legacy_onboarding_fixture.sql"
                ).read_text()
                fixture = "\n".join(
                    line
                    for line in fixture.splitlines()
                    if not line.lstrip().startswith("--")
                )
                with tempfile.NamedTemporaryFile(
                    mode="w", suffix=".sql", encoding="utf-8", delete=False
                ) as fixture_file:
                    fixture_file.write(
                        fixture.replace("__R6_AUTH_ID__", str(UUID(auth_id)))
                    )
                try:
                    result = subprocess.run(
                        [
                            cli,
                            "db",
                            "query",
                            "--linked",
                            "--project-ref",
                            project_ref,
                            "--file",
                            fixture_file.name,
                        ],
                        capture_output=True,
                        text=True,
                        timeout=30,
                        check=False,
                    )
                finally:
                    os.unlink(fixture_file.name)
                fixture_result = json.loads(result.stdout)
                if result.returncode or fixture_result.get("rows") != [
                    {"status": "completed"}
                ]:
                    raise VerificationError("guarded legacy fixture failed")
            initial = request(token, "GET", "/onboarding")
            if label == "b" and not initial["upgrade_required"]:
                rows = development_query(
                    "select session.status, session.completed_onboarding_version "
                    "from private.athlete_identity_map mapping "
                    "left join public.onboarding_sessions session "
                    "on session.internal_athlete_id = mapping.athlete_id "
                    f"where mapping.auth_user_id = '{UUID(auth_id)}'::uuid"
                )
                print("Legacy fixture diagnostic:", rows, initial["status"])
                raise VerificationError(
                    "legacy completion was incorrectly treated as current"
                )
            request(
                token,
                "PATCH",
                "/me/identifying-profile",
                {
                    "first_name": "R6",
                    "last_name": label,
                },
            )
            request(
                token,
                "PATCH",
                "/me/physiology-profile",
                {
                    "date_of_birth": "1990-01-01",
                    "resting_heart_rate_bpm": 55,
                },
            )
            request(
                token,
                "PATCH",
                "/me/operational-profile",
                {
                    "heart_rate_monitor_confirmed": True,
                    "timezone": "Europe/Amsterdam",
                    "timezone_source": "manual",
                    "timezone_confirmed": True,
                },
            )
            goal_body = {
                "race_type": "run",
                "race_name": "R6 staging race",
                "race_date": (
                    # Ordinary build-week fixture; the first-plan recovery
                    # baseline gap remains an explicit documented release gate.
                    monday + timedelta(weeks=26, days=6)
                ).isoformat(),
                "run_distance_meters": 10000,
                "total_target_time_seconds": 3600,
            }
            goal = request(token, "POST", "/me/goals", goal_body)
            request(
                token,
                "PUT",
                "/me/training-history",
                {
                    "entries": [
                        {"discipline": sport, "average_hours_per_week": hours}
                        for sport, hours in (("swim", 0), ("bike", 0), ("run", 3))
                    ]
                },
            )
            request(
                token,
                "PUT",
                "/onboarding/disciplines/run/setup",
                {
                    "setup_route": "calibration_week",
                    "guidance_mode": "heart_rate",
                },
            )
            now = datetime.now(timezone.utc).isoformat()
            summary = {
                "discipline": "run",
                "started_at": now,
                "timezone": "Europe/Amsterdam",
                "duration_minutes": 40,
                "distance_meters": 5000,
                "metrics": {
                    "average_heart_rate_bpm": 148,
                    "zone_minutes": [10, 15, 5, 0, 0],
                },
            }
            idem = {"Idempotency-Key": str(uuid4())}
            activity = request(token, "POST", "/activities", summary, headers=idem)
            replay = request(token, "POST", "/activities", summary, headers=idem)
            if activity["id"] != replay["id"]:
                raise VerificationError("activity retry is not idempotent")
            request(
                token,
                "POST",
                "/activities",
                {**summary, "distance_meters": 5100},
                statuses={409},
                headers=idem,
            )
            protocol = "start23_week1_run_calibration_v1"
            for segment, rpe, duration in (
                ("warmup", 3, 600),
                ("comfortable_20min", 4, 1200),
                ("cooldown", 2, 600),
            ):
                observation = {
                    "activity_id": activity["id"],
                    "protocol_id": protocol,
                    "discipline": "run",
                    "segment_id": segment,
                    "performed_at": now,
                    "completed": True,
                    "quality_status": "sufficient",
                    "target_rpe": rpe,
                    "duration_seconds": duration,
                }
                if segment == "comfortable_20min":
                    observation.update(
                        reported_block_rpe=4,
                        steady_execution="yes",
                        average_heart_rate_bpm=148,
                    )
                request(token, "POST", "/calibration/observations", observation)
            evaluation = request(
                token,
                "POST",
                "/calibration/evaluate",
                {
                    "activity_id": activity["id"],
                    "protocol_id": protocol,
                },
            )
            decision = request(
                token,
                "POST",
                f"/calibration/evaluations/{evaluation['id']}/threshold/confirm",
                {"confirmed": True},
            )
            if decision["zone_proposal_state"] != "pending":
                raise VerificationError("calibration did not remain pending")
            proposal_id = decision["zone_proposal_id"]
            request(
                token,
                "POST",
                f"/change-proposals/{proposal_id}/approve",
                {"expected_base_zone_profile_id": str(uuid4())},
                statuses={409},
            )
            request(
                token,
                "POST",
                f"/change-proposals/{proposal_id}/approve",
                {"expected_base_zone_profile_id": decision["base_zone_profile_id"]},
            )
            state = request(token, "GET", "/onboarding")
            if not state["can_complete"]:
                raise VerificationError(
                    "onboarding remains incomplete after approved calibration"
                )
            request(
                token,
                "POST",
                "/onboarding/complete",
                {"expected_onboarding_revision": state["onboarding_revision"]},
            )
            resumed = request(token, "GET", "/onboarding")
            if resumed["upgrade_required"] or resumed["status"] != "completed":
                raise VerificationError("completed onboarding did not resume")
            actors.append((token, goal["id"], activity["id"], evaluation["id"]))
            print(
                f"PASS Railway user {label}: profile/monitor/timezone/race/history/"
                "calibration/pending/approval/onboarding"
            )

        for actor, other in ((actors[0], actors[1]), (actors[1], actors[0])):
            token, _, _, _ = actor
            request(token, "GET", f"/activities/{other[2]}", statuses={404})
            request(
                token, "PUT", f"/activities/{other[2]}/rpe", {"rpe": 4}, statuses={404}
            )
            request(
                token,
                "POST",
                f"/calibration/evaluations/{other[3]}/threshold/confirm",
                {"confirmed": True},
                statuses={404},
            )
            request(
                token, "PUT", f"/me/goals/{other[1]}", goal_body, statuses={404, 409}
            )
        print("PASS Railway inverse goal/activity/calibration ownership")

        token = actors[0][0]
        plan = request(
            token,
            "POST",
            "/weekly-plans/proposals",
            {
                "week_start": monday.isoformat(),
                "available_dates": [
                    (monday + timedelta(days=i)).isoformat() for i in range(7)
                ],
            },
        )
        print("PASS Railway pending planning proposal")
        proposal = plan["proposal"]
        request(
            actors[1][0], "GET", f"/weekly-plans/{plan['plan']['id']}", statuses={404}
        )
        request(
            token,
            "POST",
            f"/change-proposals/{proposal['id']}/approve",
            {"expected_base_revision": 999},
            statuses={409},
        )
        request(
            token,
            "POST",
            f"/change-proposals/{proposal['id']}/approve",
            {"expected_base_revision": proposal["base_plan_revision"] or 0},
        )
        active_plan = request(token, "GET", f"/weekly-plans/{plan['plan']['id']}")
        planned_workout = active_plan["workouts"][0]
        training_activity = request(
            token,
            "POST",
            "/activities",
            {
                **summary,
                "planned_workout_id": planned_workout["id"],
                "started_at": datetime.combine(
                    datetime.fromisoformat(planned_workout["scheduled_date"]).date(),
                    datetime.min.time(),
                    timezone.utc,
                ).isoformat(),
            },
            headers={"Idempotency-Key": str(uuid4())},
        )
        activity_path = f"/activities/{training_activity['id']}/rpe"
        processed = request(token, "PUT", activity_path, {"rpe": 4})
        if processed["processing_state"] != "complete":
            raise VerificationError("activity processing incomplete")
        request(token, "PUT", activity_path, {"rpe": 4})
        request(
            token,
            "PUT",
            activity_path,
            {"rpe": 5, "expected_current_rpe": 3},
            statuses={409},
        )
        rows = development_query(
            "select count(*) = 1 as verified from private.activity_loads "
            f"where activity_id = '{UUID(training_activity['id'])}'::uuid "
            "and load_status = 'partial_observed' and valid_minutes = 30 "
            "and total_minutes = 40 and coverage_ratio = 0.75 "
            "and realized_tss is not null "
            "and ruleset_version = 'phase-13-joren-ruleset-1'"
        )
        if rows != [{"verified": True}]:
            raise VerificationError("observed-only private provenance not persisted")
        print("PASS Railway plan approval and realized activity processing")
        checkin = request(
            token,
            "POST",
            "/checkins",
            {
                "week_start": (monday + timedelta(days=7)).isoformat(),
            },
        )
        path = f"/checkins/{checkin['id']}"
        context_body = {
            "expected_revision": checkin["context_revision"],
            "recurring_activities_confirmed": True,
        }
        context = request(token, "PUT", path + "/context", context_body)
        request(
            token,
            "PUT",
            path + "/context",
            {**context_body, "fatigue_level": "high"},
            statuses={409},
        )
        request(
            token,
            "POST",
            path + "/context-confirmation",
            {
                "expected_revision": context["context_revision"],
                "context_fingerprint": context["context"]["fingerprint"],
            },
        )
        next_plan = request(token, "POST", path + "/plan-proposals")
        if next_plan["proposal"]["state"] != "pending":
            raise VerificationError("next-week proposal automatically applied")
        if next_plan["plan"]["target_basis"] != "recovery_factor":
            raise VerificationError("next-week recovery progression was not applied")
        print("PASS Railway next-week pending progression and stale context conflict")
        print(
            json.dumps(
                {
                    "status": "pass",
                    "legacy_fixture": "legacy completed session, no historical plan",
                }
            )
        )
    finally:
        failures = sum(not delete_user(db, secret, user) for user in reversed(users))
        print(
            f"{'FAIL' if failures else 'PASS'} Railway temporary-user cleanup: "
            f"{len(users) - failures}/{len(users)}"
        )
        if failures:
            raise VerificationError("temporary-user cleanup failed")


if __name__ == "__main__":
    try:
        main()
    except VerificationError as error:
        print(f"FAIL {error}", file=sys.stderr)
        raise SystemExit(1) from error

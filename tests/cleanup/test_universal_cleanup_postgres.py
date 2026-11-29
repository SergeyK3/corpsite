"""Focused cleanup plans on a disposable database prepared by the project runner."""

import json
import os
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.db.engine import engine
from app.services import test_data_cleanup_service as cleanup


_sequences_synced = False


def _unit_fixture() -> tuple[int, int, int]:
    global _sequences_synced
    suffix = uuid4().hex[:8]
    with engine.begin() as conn:
        if not _sequences_synced:
            for table, key in (('deps_group', 'group_id'), ('org_units', 'unit_id'),
                               ('roles', 'role_id'), ('users', 'user_id')):
                conn.execute(text("SELECT setval(pg_get_serial_sequence(:table,:key), "
                                  f"(SELECT coalesce(max({key}),0)+1 FROM {table}),false)"),
                             {'table': table, 'key': key})
            _sequences_synced = True
        group_id = int(conn.scalar(text('''INSERT INTO deps_group(group_name)
            VALUES (:name) RETURNING group_id'''), {'name': f'pytest_group_{suffix}'}))
        unit_id = int(conn.scalar(text('''INSERT INTO org_units(name,code,group_id)
            VALUES (:name,:name,:group) RETURNING unit_id'''),
            {'name': f'pytest_unit_{suffix}', 'group': group_id}))
        for role in ('executor', 'initiator'):
            role_id = int(conn.scalar(text('''INSERT INTO roles(code,name)
                VALUES (:code,:code) RETURNING role_id'''),
                {'code': f'pytest_{role}_{suffix}'}))
            conn.execute(text('''INSERT INTO users(full_name,google_login,role_id,
                unit_id,is_active) VALUES (:name,:google,:role,:unit,true)'''),
                {'name': f'Pytest {role}', 'google': f'analysis_{role}_{suffix}',
                 'role': role_id, 'unit': unit_id})
        actor_id = int(conn.scalar(text('SELECT user_id FROM users ORDER BY user_id LIMIT 1')))
    return group_id, unit_id, actor_id


def _owned_settings(unit_id: int, actor_id: int) -> None:
    with engine.begin() as conn:
        position_id = conn.scalar(text('SELECT position_id FROM positions ORDER BY position_id LIMIT 1'))
        assert position_id is not None
        conn.execute(text('''INSERT INTO hire_approval_unit_modes
            (unit_id,mode,updated_by_user_id) VALUES (:unit,'paper',:actor)'''),
            {'unit': unit_id, 'actor': actor_id})
        conn.execute(text('''INSERT INTO hire_approval_mode_audit
            (unit_id,old_mode,new_mode,changed_by_user_id,reason)
            VALUES (:unit,'electronic','paper',:actor,'Isolated test setting')'''),
            {'unit': unit_id, 'actor': actor_id})
        conn.execute(text('''INSERT INTO org_unit_allowed_positions
            (org_unit_id,position_id) VALUES (:unit,:position)'''),
            {'unit': unit_id, 'position': position_id})
        conn.execute(text('''INSERT INTO org_unit_managers
            (unit_id,user_id,manager_type,is_active) VALUES (:unit,:actor,'HEAD',true)'''),
            {'unit': unit_id, 'actor': actor_id})


def test_unit_owned_settings_are_archived_directly_and_with_group() -> None:
    direct_group, direct_unit, actor = _unit_fixture()
    grouped_group, grouped_unit, _ = _unit_fixture()
    _owned_settings(direct_unit, actor)
    _owned_settings(grouped_unit, actor)
    direct = cleanup.preview('org_unit', [direct_unit])
    grouped = cleanup.preview('department_group', [grouped_group])
    assert direct['can_delete'], direct['items'][0]['blockers']
    assert grouped['can_delete'], grouped['items'][0]['blockers']
    expected = {'hire_approval_mode_audit', 'hire_approval_unit_modes',
                'org_unit_allowed_positions', 'org_unit_managers'}
    assert all(direct['items'][0]['counts'].get(key) == 1 for key in expected), direct['items'][0]
    assert all(grouped['items'][0]['counts'].get(key) == 1 for key in expected), grouped['items'][0]

    direct_result = cleanup.delete(kind='org_unit', object_ids=[direct_unit],
        actor_user_id=actor, snapshot_hash=direct['snapshot_hash'], confirmed=True)
    grouped_result = cleanup.delete(kind='department_group', object_ids=[grouped_group],
        actor_user_id=actor, snapshot_hash=grouped['snapshot_hash'], confirmed=True)
    assert all(direct_result['deleted_counts'][key] == 1 for key in expected)
    assert all(grouped_result['deleted_counts'][key] == 1 for key in expected)
    with engine.connect() as conn:
        for table in expected:
            assert conn.scalar(text('''SELECT count(*) FROM test_data_history_snapshots
                WHERE deletion_id=CAST(:id AS uuid) AND source_table=:table'''),
                {'id': direct_result['deletion_ids'][0], 'table': table}) == 1
            assert conn.scalar(text('''SELECT count(*) FROM test_data_history_snapshots
                WHERE deletion_id=CAST(:id AS uuid) AND source_table=:table'''),
                {'id': grouped_result['deletion_ids'][0], 'table': table}) == 1
        assert conn.scalar(text('SELECT count(*) FROM org_units WHERE unit_id=:id'),
                           {'id': direct_unit}) == 0
        assert conn.scalar(text('SELECT count(*) FROM org_units WHERE unit_id=:id'),
                           {'id': grouped_unit}) == 0
        assert conn.scalar(text('SELECT count(*) FROM deps_group WHERE group_id=:id'),
                           {'id': direct_group}) == 1


def test_candidate_placement_blocks_unit_and_group() -> None:
    group_id, unit_id, _ = _unit_fixture()
    with engine.begin() as conn:
        person_id = conn.scalar(text('''INSERT INTO persons(full_name,match_key)
            VALUES ('Test candidate',:key) RETURNING person_id'''),
            {'key': f'analysis_{uuid4().hex}'})
        conn.execute(text('''INSERT INTO personnel_record_metadata
            (person_id,ppr_lifecycle_state,hr_relationship_context,intended_org_unit_id)
            VALUES (:person,'CREATED','CANDIDATE',:unit)'''),
            {'person': person_id, 'unit': unit_id})
    direct = cleanup.preview('org_unit', [unit_id])
    grouped = cleanup.preview('department_group', [group_id])
    assert not direct['can_delete']
    assert not grouped['can_delete']
    assert any('personnel_record_metadata' in blocker
               for blocker in direct['items'][0]['blockers'])
    assert any('personnel_record_metadata' in blocker
               for blocker in grouped['items'][0]['blockers'])


def test_group_batch_keeps_existing_composite_plan() -> None:
    fixtures = [_unit_fixture() for _ in range(15)]
    group_ids = [group_id for group_id, _, _ in fixtures]
    preview = cleanup.preview('department_group', group_ids)
    assert preview['can_delete'], preview['items']
    result = cleanup.delete(kind='department_group', object_ids=group_ids,
        actor_user_id=fixtures[0][2], snapshot_hash=preview['snapshot_hash'],
        confirmed=True)
    assert result['deleted_counts']['deps_group'] == 15
    assert result['deleted_counts']['org_units'] == 15
    assert result['deleted_counts']['users'] == 30
    with engine.connect() as conn:
        assert conn.scalar(text('SELECT count(*) FROM deps_group WHERE group_id=ANY(:ids)'),
                           {'ids': group_ids}) == 0


def test_group_delete_error_rolls_back_users_units_and_audit() -> None:
    group_id, unit_id, actor = _unit_fixture()
    suffix = uuid4().hex[:10]
    with engine.begin() as conn:
        conn.execute(text(f'''CREATE FUNCTION analysis_abort_group_{suffix}()
            RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
              RAISE EXCEPTION 'injected group deletion failure';
            END $$'''))
        conn.execute(text(f'''CREATE TRIGGER analysis_abort_group_{suffix}
            BEFORE DELETE ON public.org_units FOR EACH ROW
            WHEN (OLD.unit_id = {unit_id})
            EXECUTE FUNCTION analysis_abort_group_{suffix}()'''))
    preview = cleanup.preview('department_group', [group_id])
    assert preview['can_delete']
    with pytest.raises(Exception, match='injected group deletion failure'):
        cleanup.delete(kind='department_group', object_ids=[group_id],
            actor_user_id=actor, snapshot_hash=preview['snapshot_hash'],
            confirmed=True)
    with engine.connect() as conn:
        assert conn.scalar(text('SELECT count(*) FROM deps_group WHERE group_id=:id'),
                           {'id': group_id}) == 1
        assert conn.scalar(text('SELECT count(*) FROM org_units WHERE unit_id=:id'),
                           {'id': unit_id}) == 1
        assert conn.scalar(text('SELECT count(*) FROM users WHERE unit_id=:id'),
                           {'id': unit_id}) == 2
        assert conn.scalar(text('''SELECT count(*) FROM test_data_deletion_audit
            WHERE object_kind='DEPARTMENT_GROUP' AND object_id=:id'''),
            {'id': group_id}) == 0


def test_missing_hire_application_requires_archived_provenance() -> None:
    with engine.begin() as conn:
        created_at = conn.scalar(text('SELECT now()'))
        person_id = int(conn.scalar(text('''INSERT INTO persons
            (full_name,match_key,created_at)
            VALUES ('Тестовая кандидатка',:key,:created) RETURNING person_id'''),
            {'key': f'analysis_{uuid4().hex}', 'created': created_at}))
        conn.execute(text('''INSERT INTO personnel_record_metadata
            (person_id,ppr_lifecycle_state,hr_relationship_context,created_at)
            VALUES (:person,'CREATED','CANDIDATE',:created)'''),
            {'person': person_id, 'created': created_at})
        conn.execute(text('''INSERT INTO personnel_record_events
            (person_id,record_table_name,record_id,event_type,event_at)
            VALUES (:person,'persons',:person,'PPR_CREATED',:created)'''),
            {'person': person_id, 'created': created_at})
        context = cleanup._electronic_hire_source_context(conn, {
            'source_kind': 'electronic_hire',
            'source_note': 'Электронное заявление №999999999',
            'title': 'Согласовать приём: Тестовая кандидатка',
            'created_at': created_at,
        })
    assert context['application_exists'] is False
    assert context['archived_application_rows'] == 0
    assert context['matching_person_id'] == person_id
    assert 'verified_test_origin' not in context

    group_id, _, actor_id = _unit_fixture()
    group_plan = cleanup.preview('department_group', [group_id])
    deletion = cleanup.delete(kind='department_group', object_ids=[group_id],
        actor_user_id=actor_id, snapshot_hash=group_plan['snapshot_hash'],
        confirmed=True)['deletion_ids'][0]
    with engine.begin() as conn:
        conn.execute(text('''INSERT INTO test_data_history_snapshots
            (deletion_id,source_table,source_key,disposition,row_snapshot)
            VALUES (CAST(:deletion AS uuid),'personnel_applications',
                '999999999','REMOVED',CAST(:row AS jsonb))'''),
            {'deletion': deletion, 'row': json.dumps({'person_id': person_id})})
        conn.execute(text('''INSERT INTO test_personnel_provenance
            (target_type,target_id,environment,test_run_id,creation_source,
             purpose,created_by_user_id,source_artifact_hash)
            VALUES ('APPLICATION',999999999,:environment,:run,'isolated_regression',
                'Verified synthetic application archive',:actor,:hash)'''),
            {'environment': (os.getenv('APP_ENV') or 'dev').strip().lower(),
             'run': uuid4().hex, 'actor': actor_id, 'hash': 'a' * 64})
        proven = cleanup._electronic_hire_source_context(conn, {
            'source_kind': 'electronic_hire',
            'source_note': 'Электронное заявление №999999999',
            'title': 'Согласовать приём: Тестовая кандидатка',
            'created_at': created_at,
        })
    assert proven['archived_application_rows'] == 1
    assert 'verified_test_origin' in proven


def test_reviewed_card_json_history_is_retained_and_pending_is_blocked() -> None:
    # The pinned cleanup branch predates selfcard002. Create that migration's
    # relevant cross-branch table shape after the runner applies its own graph.
    with engine.begin() as conn:
        conn.execute(text('''CREATE TABLE public.person_card_change_requests (
            request_id uuid PRIMARY KEY,
            person_id bigint NOT NULL REFERENCES public.persons(person_id),
            employee_context_id bigint REFERENCES public.employees(employee_id),
            section text NOT NULL, request_kind text NOT NULL,
            current jsonb NOT NULL DEFAULT '{}'::jsonb,
            proposed jsonb NOT NULL, status text NOT NULL,
            submitted_by bigint NOT NULL REFERENCES public.users(user_id)
        )'''))
        actor_id = int(conn.scalar(text('SELECT user_id FROM users ORDER BY user_id LIMIT 1')))
        person_id = int(conn.scalar(text('''INSERT INTO persons(full_name,match_key)
            VALUES ('Reviewed card test',:key) RETURNING person_id'''),
            {'key': f'analysis_{uuid4().hex}'}))
        group_id = int(conn.scalar(text('''SELECT group_id FROM medical_specialty_groups
            ORDER BY group_id LIMIT 1''')))
        specialty_ids = []
        for index in range(4):
            specialty_ids.append(int(conn.scalar(text('''INSERT INTO medical_specialties
                (group_id,code,name,is_active)
                VALUES (:group,:code,:name,true) RETURNING medical_specialty_id'''),
                {'group': group_id, 'code': f'ANALYSIS_{uuid4().hex[:10]}',
                 'name': f'Analysis specialty {index}'})))
        for index, status, named in ((0, 'approved', True),
                                     (1, 'pending', True),
                                     (2, 'approved', False),
                                     (3, 'approved', True)):
            proposed = {'medical_specialty_id': specialty_ids[index]}
            if named:
                proposed['specialty'] = f'Analysis specialty {index}'
            conn.execute(text('''INSERT INTO person_card_change_requests
                (request_id,person_id,section,request_kind,proposed,status,submitted_by)
                VALUES (CAST(:request AS uuid),:person,'category','addition',
                    CAST(:proposed AS jsonb),:status,:actor)'''),
                {'request': str(uuid4()), 'person': person_id,
                 'proposed': json.dumps(proposed),
                 'status': status, 'actor': actor_id})
        conn.execute(text('''INSERT INTO personnel_record_metadata
            (person_id,additional_profile) VALUES (:person,CAST(:profile AS jsonb))'''),
            {'person': person_id, 'profile': json.dumps({
                'qualification_categories': [{
                    'medical_specialty_id': specialty_ids[3],
                    'specialty': 'Analysis specialty 3',
                }],
            })})

    def plan_for(specialty_id: int) -> dict:
        return cleanup.preview('medical_specialty', [specialty_id],
            {f'medical_specialty:{specialty_id}': 'docs/isolated-card-review-42.md'})

    approved = plan_for(specialty_ids[0])
    assert approved['can_delete'], approved['items'][0]['blockers']
    assert approved['items'][0]['retained_counts']['person_card_change_requests'] == 1
    pending = plan_for(specialty_ids[1])
    unnamed = plan_for(specialty_ids[2])
    active = plan_for(specialty_ids[3])
    assert not pending['can_delete'] and not unnamed['can_delete']
    assert not active['can_delete']
    assert active['items'][0]['blocked_counts']['personnel_record_metadata.additional_profile'] == 1
    assert active['items'][0]['retained_counts']['person_card_change_requests'] == 1
    assert any('личной карточки' in value for value in pending['items'][0]['blockers'])

    result = cleanup.delete(kind='medical_specialty', object_ids=[specialty_ids[0]],
        actor_user_id=actor_id, snapshot_hash=approved['snapshot_hash'],
        confirmed=True,
        evidence={f'medical_specialty:{specialty_ids[0]}': 'docs/isolated-card-review-42.md'})
    assert result['deleted_counts']['medical_specialties'] == 1
    assert result['retained_counts']['person_card_change_requests'] == 1
    with engine.connect() as conn:
        assert conn.scalar(text('''SELECT count(*) FROM person_card_change_requests
            WHERE proposed->>'medical_specialty_id'=:id'''),
            {'id': str(specialty_ids[0])}) == 1
        assert conn.scalar(text('''SELECT count(*) FROM test_data_history_snapshots
            WHERE deletion_id=CAST(:id AS uuid)
              AND source_table='person_card_change_requests'
              AND disposition='RETAINED' '''),
            {'id': result['deletion_ids'][0]}) == 1

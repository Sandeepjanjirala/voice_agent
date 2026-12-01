"""A fresh installation opens Home without weakening tenant isolation."""

import os
import subprocess
import sys
import textwrap
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import Client
from django.urls import reverse

from apps.calling.models import PhoneNumber
from apps.telephony import calls
from apps.telephony.models import CallRecord
from apps.tenancy import access, bootstrap
from apps.tenancy.models import Campus, Membership, Organisation, RetentionPolicy
from apps.workforce.models import Employee

pytestmark = pytest.mark.django_db
User = get_user_model()


@pytest.fixture
def platform_user():
    return User.objects.create_superuser("platform", password="pw")


def request_for(user, **session):
    return SimpleNamespace(user=user, session=session)


@pytest.mark.parametrize("debug", [False, True])
@pytest.mark.parametrize("entry", ["home", "employees", "organisation-setup"])
def test_fresh_platform_entry_opens_dashboard(
    client, platform_user, settings, debug, entry
):
    settings.DEBUG = debug
    client.force_login(platform_user)

    response = client.get(reverse(entry), follow=True)

    assert response.status_code == 200
    assert response.redirect_chain == (
        [(reverse("home"), 302)] if entry == "organisation-setup" else []
    )
    assert "no-store" in response["Cache-Control"]
    organisation = Organisation.objects.get()
    assert organisation.name == "Vaani workspace"
    assert list(organisation.campuses.values_list("name", flat=True)) == [
        "Main location"
    ]
    retention = RetentionPolicy.objects.get(organisation=organisation)
    assert (retention.contact_days, retention.call_days) == (0, 0)
    assert (retention.transcript_days, retention.recording_days) == (30, 30)
    assert client.session[access.SESSION_KEY] == str(organisation.pk)
    assert not Membership.objects.exists()


def test_repeated_platform_visits_keep_one_workspace(client, platform_user):
    client.force_login(platform_user)
    for entry in ("home", "employees", "organisation-setup", "home"):
        assert client.get(reverse(entry), follow=True).status_code == 200
    another = Client()
    another.force_login(User.objects.create_superuser("other-platform", password="pw"))
    assert another.get(reverse("home")).status_code == 200
    assert Organisation.objects.count() == Campus.objects.count() == 1
    assert RetentionPolicy.objects.count() == 1


def test_renamed_workspace_is_kept_on_later_visits(client, platform_user):
    client.force_login(platform_user)
    assert client.get(reverse("home")).status_code == 200
    organisation = Organisation.objects.get()
    response = client.post(
        reverse("settings"),
        {
            "action": "organisation",
            "org-name": "My business",
            "org-transcripts": organisation.transcripts,
            "org-recording": organisation.recording,
            "org-recording_notice": organisation.recording_notice,
            "org-cost_per_minute": "0",
            "org-cost_per_analysis": "0",
            "org-monthly_call_minutes": "0",
        },
    )
    assert response.status_code == 302
    another = Client()
    another.force_login(platform_user)
    assert (
        another.get(reverse("home")).context["scope"].organisation.pk == organisation.pk
    )
    organisation.refresh_from_db()
    assert organisation.name == "My business"
    assert Organisation.objects.count() == Campus.objects.count() == 1


def test_bootstrap_does_not_seed_or_start_calls(client, platform_user, monkeypatch):
    start_call = Mock(side_effect=AssertionError("Visiting Home must not place a call"))
    make_gateway = Mock(side_effect=AssertionError("Visiting Home must stay local"))
    monkeypatch.setattr(calls, "start_call", start_call)
    monkeypatch.setattr(calls, "make_gateway", make_gateway)
    client.force_login(platform_user)

    assert client.get(reverse("home")).status_code == 200

    start_call.assert_not_called()
    make_gateway.assert_not_called()
    assert not Employee.objects.exists()
    assert not CallRecord.objects.exists()
    assert not PhoneNumber.objects.exists()


def test_bootstrap_adopts_only_legacy_records_once(client, platform_user):
    employee = Employee.objects.create(
        name="Existing", role="Reception", brief="Legacy"
    )
    call = CallRecord.objects.create(room="legacy", status=CallRecord.Status.COMPLETED)
    client.force_login(platform_user)
    assert client.get(reverse("home")).status_code == 200
    organisation = Organisation.objects.get()
    employee.refresh_from_db()
    call.refresh_from_db()
    assert employee.organisation == call.organisation == organisation

    later_employee = Employee.objects.create(
        name="Unowned", role="Reception", brief="Later"
    )
    later_call = CallRecord.objects.create(
        room="later", status=CallRecord.Status.COMPLETED
    )
    assert client.get(reverse("home")).status_code == 200
    response = client.post(
        reverse("organisation-setup"), {"name": "Another workspace", "campus": "Branch"}
    )
    assert response["Location"] == reverse("home")
    later_employee.refresh_from_db()
    later_call.refresh_from_db()
    employee.refresh_from_db()
    call.refresh_from_db()
    assert later_employee.organisation is later_call.organisation is None
    assert employee.organisation == call.organisation == organisation


def test_existing_selected_organisation_stays_unchanged(client, platform_user):
    first = Organisation.objects.create(name="A business")
    selected = Organisation.objects.create(name="B business", cloud_observability=True)
    employee = Employee.objects.create(name="Unowned", role="Reception", brief="Legacy")
    client.force_login(platform_user)
    session = client.session
    session[access.SESSION_KEY] = str(selected.pk)
    session.save()

    assert client.get(reverse("home")).context["scope"].organisation == selected
    assert client.get(reverse("organisation-setup"))["Location"] == reverse("home")
    assert client.session[access.SESSION_KEY] == str(selected.pk)
    assert access.scope_for(request_for(platform_user)).organisation == first
    assert Organisation.objects.count() == 2
    assert not Campus.objects.exists()
    assert not RetentionPolicy.objects.exists()
    employee.refresh_from_db()
    assert employee.organisation is None
    selected.refresh_from_db()
    assert selected.cloud_observability


@pytest.mark.parametrize(
    "chosen", ["not-a-uuid", "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"]
)
def test_stale_selection_uses_existing_organisation(platform_user, chosen):
    existing = Organisation.objects.create(name="Existing workspace")
    request = request_for(platform_user, **{access.SESSION_KEY: chosen})
    assert access.scope_for(request).organisation == existing
    assert Organisation.objects.count() == 1


def test_optional_add_form_requires_explicit_query(client, platform_user):
    Organisation.objects.create(name="Existing workspace")
    client.force_login(platform_user)
    assert client.get(reverse("organisation-setup"))["Location"] == reverse("home")
    response = client.get(reverse("organisation-setup") + "?new=1")
    assert response.status_code == 200
    assert response.context["form"] is not None
    assert Organisation.objects.count() == 1


def test_optional_manual_creation_requires_csrf(platform_user):
    client = Client(enforce_csrf_checks=True)
    client.force_login(platform_user)
    response = client.post(
        reverse("organisation-setup"), {"name": "Blocked", "campus": "Main"}
    )
    assert response.status_code == 403
    assert not Organisation.objects.exists()


def test_unassigned_user_cannot_bootstrap_or_gain_access(client):
    user = User.objects.create_user("unassigned", password="pw", is_staff=True)
    client.force_login(user)
    assert client.get(reverse("home")).status_code == 200
    assert client.get(reverse("employees")).status_code == 403
    assert client.get(reverse("organisation-setup")).status_code == 403
    assert bootstrap.ensure_default_workspace(user) is None
    assert access.scope_for(request_for(user)) is None
    assert not Organisation.objects.exists()
    assert not Membership.objects.exists()


def test_anonymous_and_inactive_users_cannot_bootstrap(client, platform_user):
    for entry in ("home", "employees", "organisation-setup"):
        response = client.get(reverse(entry))
        assert response.status_code == 302
        assert response["Location"].startswith(reverse("login"))
    platform_user.is_active = False
    for user in (None, AnonymousUser(), platform_user):
        assert bootstrap.ensure_default_workspace(user) is None
        assert access.scope_for(request_for(user)) is None
    assert not Organisation.objects.exists()


def test_membership_still_determines_tenant_and_permissions(platform_user):
    default = bootstrap.ensure_default_workspace(platform_user)
    other = Organisation.objects.create(name="Other workspace")
    campus = Campus.objects.create(organisation=other, name="Other location")
    user = User.objects.create_user("member", password="pw")
    membership = Membership.objects.create(
        user=user, organisation=other, role=Membership.Role.CAMPUS_STAFF
    )
    membership.campuses.add(campus)
    request = request_for(user, **{access.SESSION_KEY: str(default.pk)})

    scope = access.scope_for(request)

    assert scope.organisation == other
    assert scope.campus_ids == frozenset([campus.pk])
    assert not scope.can("organisation.manage")
    assert list(scope.campuses()) == [campus]


def test_initialisation_failure_rolls_back_workspace_and_adoption(
    platform_user, monkeypatch
):
    employee = Employee.objects.create(
        name="Existing", role="Reception", brief="Legacy"
    )
    call = CallRecord.objects.create(room="legacy", status=CallRecord.Status.COMPLETED)
    initialise = bootstrap._initialise

    def fail_after_adoption(*args, **kwargs):
        initialise(*args, **kwargs)
        raise RuntimeError("Initialisation failed")

    monkeypatch.setattr(bootstrap, "_initialise", fail_after_adoption)
    request = request_for(platform_user)
    with pytest.raises(RuntimeError, match="Initialisation failed"):
        access.scope_for(request)

    assert not Organisation.objects.exists()
    assert not Campus.objects.exists()
    assert not RetentionPolicy.objects.exists()
    assert access.SESSION_KEY not in request.session
    employee.refresh_from_db()
    call.refresh_from_db()
    assert employee.organisation is call.organisation is None
    monkeypatch.setattr(bootstrap, "_initialise", initialise)
    assert access.scope_for(request).organisation.name == "Vaani workspace"


def test_parallel_first_visits_share_one_complete_workspace(tmp_path):
    """File-backed SQLite matches local installs; shared-cache :memory: does not."""
    script = textwrap.dedent(
        """
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from unittest.mock import patch
        import django
        django.setup()
        from django.contrib.auth import get_user_model
        from django.core.management import call_command
        from django.db import connections
        from apps.tenancy.bootstrap import ensure_default_workspace
        from apps.tenancy.models import Campus, Organisation, RetentionPolicy

        call_command('migrate', verbosity=0)
        user = get_user_model().objects.create_superuser('platform', password='pw')
        barrier = Barrier(2)
        first = Organisation.objects.first

        def simultaneous_first():
            found = first()
            assert found is None
            barrier.wait(timeout=10)
            return found

        def visit():
            try:
                return ensure_default_workspace(user).pk
            finally:
                connections.close_all()

        with patch.object(Organisation.objects, 'first', simultaneous_first):
            with ThreadPoolExecutor(max_workers=2) as workers:
                ids = list(workers.map(lambda _: visit(), range(2)))
        assert ids[0] == ids[1]
        assert Organisation.objects.count() == Campus.objects.count() == 1
        assert RetentionPolicy.objects.count() == 1
        connections.close_all()
        """
    )
    environment = os.environ.copy()
    environment["DJANGO_SETTINGS_MODULE"] = "tests.django_settings"
    environment["TEST_DATABASE_URL"] = (
        "sqlite:///" + (tmp_path / "concurrent.sqlite3").as_posix()
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr

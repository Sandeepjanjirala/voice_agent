"""Create complete workspaces without changing existing organisations."""

from django.db import IntegrityError, transaction

from .models import Campus, Organisation, RetentionPolicy

DEFAULT_WORKSPACE_NAME = "Vaani workspace"
DEFAULT_LOCATION_NAME = "Main location"


def _initialise(organisation, location_name: str, *, first: bool) -> None:
    """Called inside the transaction that creates the organisation."""
    Campus.objects.create(organisation=organisation, name=location_name)
    RetentionPolicy.objects.create(organisation=organisation)
    if first:
        # Preserve records made before organisations existed. Later workspaces
        # must never claim unrelated, unowned employees or calls.
        from apps.telephony.models import CallRecord
        from apps.workforce.models import Employee

        Employee.objects.filter(organisation__isnull=True).update(
            organisation=organisation
        )
        CallRecord.objects.filter(organisation__isnull=True).update(
            organisation=organisation
        )


@transaction.atomic
def create_workspace(name: str, location_name: str) -> Organisation:
    """The explicit Add organisation flow, including first-workspace adoption."""
    first = not Organisation.objects.exists()
    organisation = Organisation.objects.create(name=name)
    _initialise(organisation, location_name, first=first)
    return organisation


def ensure_default_workspace(user) -> Organisation | None:
    """An active platform administrator can start using an empty installation.

    A shared unique name makes simultaneous first visits converge on one
    workspace. Its location, retention policy and legacy records commit together.
    Existing organisations and ordinary users are never changed here.
    """
    if not (user and user.is_authenticated and user.is_active and user.is_superuser):
        return None
    organisation = Organisation.objects.first()
    if organisation is not None:
        return organisation
    try:
        with transaction.atomic():
            # Insert first: SQLite can wait for a competing writer, whereas a
            # deferred transaction that reads first cannot upgrade its stale
            # snapshot after another request creates the same workspace.
            organisation = Organisation.objects.create(name=DEFAULT_WORKSPACE_NAME)
            _initialise(organisation, DEFAULT_LOCATION_NAME, first=True)
            return organisation
    except IntegrityError:
        # A concurrent first visit may have committed the unique name while
        # this request waited. Other integrity errors must remain visible.
        organisation = Organisation.objects.filter(name=DEFAULT_WORKSPACE_NAME).first()
        if organisation is None:
            raise
        return organisation

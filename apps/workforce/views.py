"""Dashboard home, the employee list, the Hire wizard and the draft editor."""

import logging
import statistics
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from apps.crm import crypto
from apps.crm.models import FollowUp, Lead
from apps.telephony import calls
from apps.telephony.models import CallRecord
from apps.tenancy import audit
from apps.tenancy.access import scope_for, scoped

from . import llm, preview, publishing
from .config import (
    ACTIONS,
    LIMITS,
    MAX_OUTCOMES,
    MAX_QUESTIONS,
    MAX_SITUATIONS,
    MAX_STEPS,
    normalize,
)
from .drafting import EXAMPLES, draft_employee
from .forms import BriefForm, EmployeeForm
from .models import Employee, EmployeeVersion
from .voices import PACE_CHOICES, VOICES

logger = logging.getLogger(__name__)

DRAFT_THROTTLE_SECONDS = 10
PREVIEW_THROTTLE_SECONDS = 2
ACTIVITY_SHOWN = 8
HOME_CALLS = 5
HOME_EMPLOYEES = 4
VERSIONS_SHOWN = 5


def _employees(scope):
    """The organisation's employees this user may see."""
    return scope.limit_shared(Employee.objects.all())


def _employee(request, pk) -> Employee:
    return get_object_or_404(_employees(request.scope), pk=pk)


def _outbound_ready() -> bool:
    try:
        _, plan = calls.outbound_context()
    except calls.CallError:
        return False
    return plan.ready


@never_cache
@login_required
def home(request):
    scope = scope_for(request)
    if scope is None:
        # Not in any organisation yet: nothing to show but how to get in.
        return render(request, "workforce/no_organisation.html")
    now = timezone.now()
    calls_seen = scope.limit(CallRecord.objects.all())
    team = _employees(scope)
    week = calls_seen.filter(created_at__gte=now - timedelta(days=7))
    week_total = week.count()
    answered = week.filter(answered_at__isnull=False).count()
    latencies = list(
        week.exclude(e2e_latency_p50=None).values_list("e2e_latency_p50", flat=True)
    )
    day_start = timezone.localtime(now).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    employees = team.count()
    published = team.filter(live_version__isnull=False).count()
    open_leads = scope.limit(Lead.objects.filter(stage__in=Lead.OPEN_STAGES)).count()
    tasks_due = scope.limit(
        FollowUp.objects.filter(done_at__isnull=True, due_at__lte=now)
    ).count()
    setup = [
        {
            "label": "Contact numbers can be stored encrypted",
            "done": crypto.configured(),
            "help": "Run: python manage.py contactkeys generate",
        },
        {
            "label": "Voice service connected",
            "done": bool(settings.LIVEKIT_URL and settings.LIVEKIT_API_KEY),
            "help": "Set the LiveKit keys in .env.local.",
        },
        {
            "label": "Outbound calling ready",
            "done": _outbound_ready(),
            "help": "Numbers & channels shows what is missing.",
            "url_name": "numbers" if scope.can("numbers.view") else "",
        },
        {
            "label": "Call results reported by the voice worker",
            "done": calls.reporting_configured(),
            "help": "Set CALL_EVENTS_URL and CALL_EVENTS_SECRET.",
        },
        {
            "label": "First AI employee drafted",
            "done": employees > 0,
            "help": "Describe a job in a sentence or two.",
            "url_name": "employee-hire",
        },
        {
            "label": "An employee published",
            "done": published > 0,
            "help": "Review the script and choose Save employee.",
            "url_name": "employees",
        },
    ]
    from apps.calling import calllists
    from apps.calling.models import CallList, CallResult

    lists = CallList.objects.filter(organisation=scope.organisation)
    if scope.campus_ids is not None:
        lists = scope.limit(lists)
    active_list = lists.filter(
        status__in=(CallList.Status.RUNNING, CallList.Status.PAUSED)
    ).first()
    return render(
        request,
        "workforce/home.html",
        {
            "active_list": active_list,
            "active_tally": calllists.counts(active_list) if active_list else None,
            "can_call": scope.can("calls.place"),
            "follow_ups": CallResult.objects.filter(
                follow_up_needed=True, call__in=calls_seen
            ).count(),
            "stats": {
                "employees": employees,
                "published": published,
                "open_leads": open_leads,
                "tasks_due": tasks_due,
                "calls_today": calls_seen.filter(created_at__gte=day_start).count(),
                "week_total": week_total,
                "answer_rate": round(100 * answered / week_total)
                if week_total
                else None,
                "response": round(statistics.median(latencies), 1)
                if latencies
                else None,
            },
            "setup": setup,
            "setup_done": sum(item["done"] for item in setup),
            "team": team[:HOME_EMPLOYEES],
            "recent": [
                calls.serialize(record)
                for record in calls_seen.select_related("placed_by")[:HOME_CALLS]
            ],
        },
    )


@scoped("employees.view")
def employees(request):
    query = request.GET.get("q", "").strip()[:80]
    channel = request.GET.get("channel", "")
    status = request.GET.get("status", "")
    found = _employees(request.scope)
    if status == "draft":
        found = found.filter(live_version__isnull=True)
    elif status == "published":
        found = found.filter(live_version__isnull=False, taking_calls=True)
    elif status == "paused":
        found = found.filter(live_version__isnull=False, taking_calls=False)
    else:
        status = ""
    if query:
        found = found.filter(Q(name__icontains=query) | Q(role__icontains=query))
    if channel in Employee.Channel.values:
        found = found.filter(channel=channel)
    else:
        channel = ""
    return render(
        request,
        "workforce/employees.html",
        {
            "employees": found,
            "can_manage": request.scope.can("employees.manage"),
            "can_call": request.scope.can_place_calls,
            "total": _employees(request.scope).count(),
            "query": query,
            "channel": channel,
            "status": status,
            "statuses": (
                ("draft", "Draft"),
                ("published", "Published"),
                ("paused", "Paused"),
            ),
            "channels": Employee.Channel.choices,
        },
    )


def _create_from_brief(request, form) -> Employee | None:
    """Draft and save an employee, or add a form error and return None."""
    if not cache.add(
        f"employee-draft:{request.user.pk}", True, timeout=DRAFT_THROTTLE_SECONDS
    ):
        form.add_error(None, "Please wait a few seconds before drafting again.")
        return None
    data = form.cleaned_data
    draft = draft_employee(data["brief"], data["channel"], data["language"])
    employee = Employee.objects.create(
        organisation=request.scope.organisation,
        name=draft.config["agent_name"] or "New employee",
        role=draft.config["role"] or "AI calling assistant",
        channel=data["channel"],
        language=data["language"],
        brief=data["brief"],
        draft=draft.config,
        draft_source=draft.source,
        created_by=request.user,
    )
    logger.info(
        "employee drafted",
        extra={"employee_id": str(employee.pk), "draft_source": draft.source},
    )
    if draft.notice:
        messages.warning(request, draft.notice)
    return employee


@scoped("employees.manage")
def hire(request):
    form = BriefForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        employee = _create_from_brief(request, form)
        if employee is not None:
            messages.success(
                request,
                f"{employee.name}'s draft is ready. Review the script, then "
                "save your employee or continue to calls.",
            )
            return redirect("employee-detail", pk=employee.pk)
    return render(
        request,
        "workforce/hire.html",
        {"form": form, "examples": EXAMPLES, "llm_ready": llm.configured()},
    )


def _uuids(post, name: str) -> list:
    """Posted values that are UUIDs; anything else is ignored."""
    found = []
    for value in post.getlist(name):
        try:
            found.append(uuid.UUID(value))
        except ValueError:
            continue
    return found


def _posted_section(post, section: str, *fields: str) -> bool:
    """A rendered list can be cleared; a section absent from the form is kept."""
    return section in post.getlist("edit_sections") or any(
        field in post for field in fields
    )


def _posted_config(post, current: dict) -> dict:
    """Apply only the fields the editor submitted, preserving hidden settings.

    Repeated edit_sections markers distinguish removing every list entry from
    omitting that section entirely. Existing clients posting list inputs still
    work without markers.
    """
    config = normalize(current)
    for field, posted_name in (
        ("agent_name", "name"),
        ("role", "role"),
        ("greeting", "greeting"),
        ("purpose", "purpose"),
        ("limits", "limits"),
        ("ending", "ending"),
        ("strictness", "strictness"),
        ("success", "success"),
        ("escalation", "escalation"),
        ("information", "information"),
    ):
        if posted_name in post:
            config[field] = post[posted_name]
    for section, posted_name in (
        ("questions", "question"),
        ("actions", "action"),
        ("outcomes", "outcome"),
    ):
        if _posted_section(post, section, posted_name):
            config[section] = post.getlist(posted_name)
    if _posted_section(post, "steps", "step_name", "step_guidance"):
        config["steps"] = [
            {"name": name, "guidance": text}
            for name, text in zip(
                post.getlist("step_name"), post.getlist("step_guidance"), strict=False
            )
        ]
    if _posted_section(post, "situations", "situation_when", "situation_then"):
        config["situations"] = [
            {"when": when, "then": then}
            for when, then in zip(
                post.getlist("situation_when"),
                post.getlist("situation_then"),
                strict=False,
            )
        ]
    for field in ("speaker", "pace"):
        if f"voice_{field}" in post:
            config["voice"][field] = post[f"voice_{field}"]
    return normalize(config)


def _save_editor(request, employee, submit_action):
    """Save and optionally publish one edit, rolling back all changes on failure."""
    with transaction.atomic():
        current = Employee.objects.select_for_update().get(pk=employee.pk)
        if (
            submit_action == "save_call"
            and current.live_version_id is not None
            and not current.taking_calls
        ):
            raise publishing.PublishError(
                ["This employee is paused. Resume it before continuing to calls."]
            )
        employee.draft = _posted_config(request.POST, current.draft)
        employee.save(
            update_fields=["name", "role", "channel", "language", "draft", "updated_at"]
        )
        if _posted_section(request.POST, "campuses", "campus"):
            # Only campuses this user can access in this organisation may be chosen.
            employee.campuses.set(
                request.scope.campuses().filter(pk__in=_uuids(request.POST, "campus"))
            )
        if submit_action in ("save_publish", "save_call"):
            # Language lives in the worker payload, not in draft configuration.
            current.draft = employee.draft
            if publishing.has_changes(current) or (
                publishing.worker_payload(employee.draft, employee.language)
                != current.live_version.payload
            ):
                publishing.publish(employee, request.user)


@scoped("employees.manage")
def employee_detail(request, pk):
    employee = _employee(request, pk)
    form = EmployeeForm(request.POST or None, instance=employee)
    submit_action = request.POST.get("submit_action", "save_draft")
    if submit_action == "save_call" and not request.scope.can_place_calls:
        raise PermissionDenied
    if request.method == "POST" and submit_action not in (
        "save_draft",
        "save_publish",
        "save_call",
    ):
        form.add_error(None, "Choose Save employee, Save & make calls, or Save draft.")
    if request.method == "POST" and form.is_valid():
        employee = form.save(commit=False)
        try:
            _save_editor(request, employee, submit_action)
        except publishing.PublishError as error:
            employee.refresh_from_db()
            form.add_error(None, "Not saved. " + " ".join(error.reasons))
        else:
            messages.success(
                request,
                "Employee saved."
                if submit_action in ("save_publish", "save_call")
                else "Draft saved.",
            )
            if submit_action == "save_call":
                return redirect(f"{reverse('make-calls')}?speaker={employee.pk}")
            return redirect("employee-detail", pk=employee.pk)

    # After a rejected save, show what was typed rather than what is stored.
    config = (
        _posted_config(request.POST, employee.draft)
        if request.method == "POST"
        else normalize(employee.draft)
    )
    return render(
        request,
        "workforce/employee.html",
        {
            "employee": employee,
            "form": form,
            "config": config,
            "limits": LIMITS,
            "max_steps": MAX_STEPS,
            "max_questions": MAX_QUESTIONS,
            "max_situations": MAX_SITUATIONS,
            "max_outcomes": MAX_OUTCOMES,
            "strictness_levels": range(1, 6),
            # The live meter adds the same sentence the worker receives.
            "strictness_sentences": {
                str(level): sentence
                for level, sentence in publishing.STRICTNESS_SENTENCES.items()
            },
            "voices": VOICES,
            "paces": PACE_CHOICES,
            "actions": ACTIONS,
            "can_call": request.scope.can_place_calls,
            "campuses": request.scope.campuses().filter(is_active=True),
            "assigned": set(_uuids(request.POST, "campus"))
            if request.method == "POST"
            and _posted_section(request.POST, "campuses", "campus")
            else set(employee.campuses.values_list("pk", flat=True)),
            "problems": publishing.problems(config),
            "prompt_size": publishing.prompt_size(config),
            "prompt_budget": publishing.instruction_budget(),
            "has_changes": publishing.has_changes(employee),
            "versions": employee.versions.select_related("published_by")[
                :VERSIONS_SHOWN
            ],
            "preview_ready": bool(settings.SARVAM_API_KEY),
            **_where_it_works(request.scope, employee),
        },
    )


def _where_it_works(scope, employee) -> dict:
    """Numbers that use the employee, and what it did lately."""
    calls_made = scope.limit(
        CallRecord.objects.filter(employee_version__employee=employee)
    ).select_related("contact", "employee_version", "result")
    return {
        "numbers": scope.limit(employee.numbers.select_related("campus")),
        "recent_calls": calls_made[:ACTIVITY_SHOWN],
        "call_count": calls_made.count(),
    }


@scoped("employees.manage")
@require_POST
def employee_voice_preview(request, pk):
    """The opening line in the chosen voice, as MP3. No phone call is made.
    The form's unsaved choices are used, so a voice can be heard before saving."""
    employee = _employee(request, pk)
    draft = normalize(employee.draft)
    saved_pace = draft["voice"].get("pace")
    language = request.POST.get("language", "")
    try:
        body = preview.options(
            (request.POST.get("text") or draft["greeting"])[: LIMITS["greeting"]],
            request.POST.get("speaker") or draft["voice"].get("speaker", ""),
            request.POST.get("pace") or (f"{saved_pace:.1f}" if saved_pace else ""),
            language
            if language in dict(Employee.Language.choices)
            else employee.language,
        )
    except preview.PreviewError as error:
        return JsonResponse({"error": str(error)}, status=400)
    if not cache.add(
        f"voice-preview:{request.user.pk}", True, timeout=PREVIEW_THROTTLE_SECONDS
    ):
        return JsonResponse(
            {"error": "Please wait a moment before playing again."}, status=429
        )
    try:
        audio, cached = preview.speak(body)
    except preview.PreviewError as error:
        logger.warning("voice preview failed: %s", error)
        return JsonResponse({"error": str(error)}, status=502)
    if not cached:
        # Counted on Usage & costs: each uncached preview is one paid request.
        audit.record(
            request.scope,
            "voice.preview",
            employee,
            speaker=body["speaker"],
            characters=len(body["text"]),
        )
    response = HttpResponse(audio, content_type="audio/mpeg")
    response["Cache-Control"] = "private, no-store"
    return response


@scoped("employees.manage")
@require_POST
def employee_publish(request, pk):
    """Make the saved draft the version that calls use."""
    employee = _employee(request, pk)
    try:
        version = publishing.publish(employee, request.user)
    except publishing.PublishError as error:
        messages.error(request, "Not published. " + " ".join(error.reasons))
    else:
        logger.info(
            "employee published",
            extra={"employee_id": str(employee.pk), "version": version.number},
        )
        messages.success(
            request, f"Version {version.number} of {employee.name} is published."
        )
    return redirect("employee-detail", pk=employee.pk)


@scoped("employees.manage")
@require_POST
def employee_discard(request, pk):
    employee = _employee(request, pk)
    try:
        publishing.discard_changes(employee)
    except publishing.PublishError as error:
        messages.error(request, " ".join(error.reasons))
    else:
        messages.success(
            request, "Changes discarded. The draft matches what is published."
        )
    return redirect("employee-detail", pk=employee.pk)


@scoped("employees.manage")
@require_POST
def employee_restore(request, pk, number):
    """Copy an earlier version into the draft. Nothing changes on calls until
    it is published."""
    employee = _employee(request, pk)
    version = get_object_or_404(EmployeeVersion, employee=employee, number=number)
    publishing.copy_into_draft(employee, version)
    messages.success(
        request,
        f"Version {version.number} is copied into the draft. Publish to use it.",
    )
    return redirect("employee-detail", pk=employee.pk)


@scoped("employees.manage")
@require_POST
def employee_switch(request, pk):
    """Pause or resume a published employee."""
    employee = _employee(request, pk)
    if employee.live_version_id is None:
        messages.error(request, "Publish the employee before switching it on.")
    else:
        employee.taking_calls = request.POST.get("taking_calls") == "on"
        employee.save(update_fields=["taking_calls", "updated_at"])
        messages.success(
            request,
            f"{employee.name} is taking calls."
            if employee.taking_calls
            else f"{employee.name} is paused.",
        )
    return redirect("employee-detail", pk=employee.pk)


@scoped("employees.manage")
@require_POST
def employee_redraft(request, pk):
    """Replace the draft with a fresh one made from the original brief."""
    employee = _employee(request, pk)
    if not cache.add(
        f"employee-draft:{request.user.pk}", True, timeout=DRAFT_THROTTLE_SECONDS
    ):
        messages.error(request, "Please wait a few seconds before drafting again.")
        return redirect("employee-detail", pk=employee.pk)
    draft = draft_employee(employee.brief, employee.channel, employee.language)
    employee.draft = draft.config
    employee.draft_source = draft.source
    employee.name = draft.config["agent_name"] or employee.name
    employee.role = draft.config["role"] or employee.role
    employee.save()
    if draft.notice:
        messages.warning(request, draft.notice)
    else:
        messages.success(request, "Drafted again from your description.")
    return redirect("employee-detail", pk=employee.pk)


@scoped("employees.manage")
@require_POST
def employee_delete(request, pk):
    employee = _employee(request, pk)
    name = employee.name
    employee.delete()
    logger.info("employee deleted", extra={"employee_id": str(pk)})
    messages.success(request, f"{name} was deleted.")
    return redirect("employees")

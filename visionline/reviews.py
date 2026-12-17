import uuid

from django import forms
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseBadRequest, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods

from .models import Inspection, InspectionReview, REVIEWABLE_DECISIONS

PAGE_SIZE = 25
DISPOSITIONS = {
    "FAIL": ("confirmed_defect", "false_reject", "inconclusive"),
    "ERROR": ("technical_issue", "inconclusive"),
}


class ReviewForm(forms.Form):
    reviewer = forms.CharField(max_length=60, label="Reviewer name or initials")
    disposition = forms.ChoiceField(choices=())
    note = forms.CharField(max_length=500, label="Review rationale", widget=forms.Textarea(attrs={"rows": 4}))

    def __init__(self, decision, *args, **kwargs):
        super().__init__(*args, **kwargs)
        labels = dict(InspectionReview.Disposition.choices)
        self.fields["disposition"].choices = [("", "Select a disposition")] + [
            (value, labels[value]) for value in DISPOSITIONS[decision]
        ]

    def clean_reviewer(self):
        reviewer = self.cleaned_data["reviewer"]
        if not reviewer.isprintable():
            raise forms.ValidationError("Enter printable characters for the reviewer.")
        return reviewer

    def clean_note(self):
        note = self.cleaned_data["note"]
        if any(not (char.isprintable() or char in "\n\r\t") for char in note):
            raise forms.ValidationError("Enter printable text for the rationale.")
        return note


class ReviewConflict(Exception):
    pass


@transaction.atomic
def save_review(inspection_id, data):
    # Read the review in a separate query after taking the inspection lock.
    inspection = Inspection.objects.select_for_update().get(pk=inspection_id)
    review, created = InspectionReview.objects.get_or_create(inspection=inspection, defaults=data)
    if not created and any(getattr(review, field) != value for field, value in data.items()):
        raise ReviewConflict


@require_GET
def queue(request):
    decision = request.GET.get("decision", "all")
    state = request.GET.get("state", "open")
    if decision not in {"all", *REVIEWABLE_DECISIONS} or state not in {"all", "open", "reviewed"}:
        return HttpResponseBadRequest("Invalid queue filter.")

    exceptions = Inspection.objects.filter(decision__in=REVIEWABLE_DECISIONS)
    rows = exceptions.select_related("review", "delivery").defer("preview", "delivery__events")
    if decision != "all":
        rows = rows.filter(decision=decision)
    if state != "all":
        rows = rows.filter(review__isnull=state == "open")
    if before := request.GET.get("before"):
        try:
            key = uuid.UUID(before)
        except ValueError:
            return HttpResponseBadRequest("Invalid queue cursor.")
        anchor = get_object_or_404(exceptions.only("created_at"), pk=key)
        rows = rows.filter(Q(created_at__lt=anchor.created_at) | Q(created_at=anchor.created_at, pk__lt=key))

    page = list(rows[:PAGE_SIZE + 1])
    return render(request, "review_queue.html", {
        "nav_active": "review",
        "inspections": page[:PAGE_SIZE],
        "next_before": page[PAGE_SIZE - 1].pk if len(page) > PAGE_SIZE else None,
        "decision_filter": decision, "state_filter": state,
    })


@require_http_methods(["GET", "POST"])
def detail(request, key):
    exceptions = Inspection.objects.filter(decision__in=REVIEWABLE_DECISIONS)
    query = exceptions.select_related("review", "delivery").defer("preview", "delivery__events")
    inspection = get_object_or_404(query, pk=key)
    form = ReviewForm(inspection.decision, request.POST if request.method == "POST" else None)
    status, conflict = 200, False
    if request.method == "POST":
        if form.is_valid():
            try:
                save_review(inspection.pk, form.cleaned_data)
            except ReviewConflict:
                inspection = query.get(pk=key)
                status, conflict = 409, True
            else:
                return HttpResponseRedirect(reverse("review-detail", args=[key]), status=303)
        else:
            status = 400
    return render(request, "review_detail.html", {
        "nav_active": "review",
        "inspection": inspection, "form": form, "conflict": conflict,
    }, status=status)

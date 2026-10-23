"""Colour-coded Excel workbooks for moving reviews between laptops.

``reviewer_workbook`` is the file a reviewer downloads on their own laptop and
sends to the researcher: a readable, colour-coded sheet of their reviews and a
hidden sheet holding the exact rows ``review_transfer.import_review_file``
checks.  Only the hidden rows are imported; the readable sheet is protected and
says so, because an edit typed there would otherwise be silently ignored.
``comparison_workbook`` puts every reviewer's labels side by side for the
researcher (agreements green, disagreements red, the differing labels orange)
with the final decisions recorded so far and per-label agreement.
"""

from __future__ import annotations

import io
import json
from collections import Counter, defaultdict
from datetime import datetime

from django.core.exceptions import ValidationError
from django.utils import timezone
from edutriage_core.metrics.agreement import cohens_kappa, interpret_kappa
from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from apps.curriculum.models import Chapter

from .models import Annotation, AnnotationTask, Assignment, DatasetReviewDecision
from .review_compare import compared_fields, field_matches, item_states
from .review_transfer import check_review_file

XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DATA_SHEET = "edutriage_data"
#: Excel holds at most 32,767 characters per cell: longer JSON rows span cells, longer text is cut.
CELL_CHUNK = 30000
MAX_SHOWN = 32000


def _fill(colour: str) -> PatternFill:
    return PatternFill("solid", start_color=colour, end_color=colour)


#: tone -> (background, text)
TONES = {
    "green": ("C6EFCE", "006100"),
    "red": ("FFC7CE", "9C0006"),
    "amber": ("FFEB9C", "9C5700"),
    "blue": ("DDEBF7", "1F4E78"),
    "purple": ("E4DFEC", "5B2C83"),
    "teal": ("D0EFEA", "0B5C55"),
    "gray": ("EDEDED", "404040"),
    "diff": ("FCE4D6", "C55A11"),
}
SLICE_TONES = {"S1": "blue", "S2": "purple", "S3": "amber", "S4": "teal", "S5": "gray"}
CHOICE_TONES = ("blue", "green", "amber", "purple", "teal", "gray")
STATES = {"agree": ("Agree", "green"), "disagree": ("Disagree", "red"), "waiting": ("Waiting", "gray")}
TITLE_FILL, HEADER_FILL, ZEBRA_FILL = _fill("1F4E78"), _fill("2F5597"), _fill("F3F6FB")
REVIEWER_FILLS = (_fill("2E75B6"), _fill("7030A0"), _fill("C55A11"), _fill("548235"))
THIN = Side(style="thin", color="D9D9D9")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

#: (label field, column title, width, wrap) for a dataset review.
REVIEW_COLUMNS = (
    ("decision", "Decision", 11, False),
    ("slice", "Slice", 7, False),
    ("is_answerable", "Answerable", 11, False),
    ("has_false_premise", "False premise", 11, False),
    ("false_premise_statement", "False-premise statement", 34, True),
    ("gold_answer", "Gold answer", 30, True),
    ("gold_option", "Gold option", 8, False),
    ("scope_max_chapter_id", "Scope chapter", 24, True),
    ("evidence_verified", "Evidence checked", 10, False),
    ("scope_verified", "Scope checked", 10, False),
    ("rationale", "Reviewer rationale", 50, True),
)
#: The comparison leaves out the two checks: every approval has both ticked.
COMPARE_COLUMNS = tuple(column for column in REVIEW_COLUMNS if not column[0].endswith("_verified"))
FIELD_TITLES = {field: title for field, title, _, _ in REVIEW_COLUMNS} | {"label": "Label"}


# --- cells ------------------------------------------------------------------


def _text(value):
    if isinstance(value, str):
        value = ILLEGAL_CHARACTERS_RE.sub("", value)
        return value if len(value) <= MAX_SHOWN else value[:MAX_SHOWN] + "…"
    return value


def _put(sheet, row, column, value, *, tone=None, wrap=False, zebra=False, bold=False):
    cell = sheet.cell(row=row, column=column, value=_text(value))
    if isinstance(cell.value, str):
        cell.data_type = "s"  # text, never a formula, whatever it starts with
    cell.border = BORDER
    cell.alignment = Alignment(vertical="top", wrap_text=wrap)
    if tone:
        background, colour = TONES[tone]
        cell.fill = _fill(background)
        cell.font = Font(color=colour, bold=True)
    else:
        if zebra:
            cell.fill = ZEBRA_FILL
        if bold:
            cell.font = Font(bold=True)
    return cell


def _banner(sheet, lines, width) -> int:
    """Title and information rows across ``width`` columns; returns the header row number."""
    for row, (text, style) in enumerate(lines, start=1):
        sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=max(width, 1))
        cell = sheet.cell(row=row, column=1, value=_text(text))
        cell.data_type = "s"
        cell.alignment = Alignment(vertical="center")
        if style == "title":
            cell.font, cell.fill = Font(bold=True, size=14, color="FFFFFF"), TITLE_FILL
            sheet.row_dimensions[row].height = 26
        elif style == "note":
            background, colour = TONES["amber"]
            cell.font, cell.fill = Font(italic=True, color=colour), _fill(background)
        else:
            cell.font = Font(color="404040")
    return len(lines) + 2


def _header(sheet, row, columns, fills=None):
    """``columns`` are ``(title, width)``; ``fills`` maps a column number to its header colour."""
    for column, (title, width) in enumerate(columns, start=1):
        cell = sheet.cell(row=row, column=column, value=title)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = (fills or {}).get(column, HEADER_FILL)
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        cell.border = BORDER
        sheet.column_dimensions[get_column_letter(column)].width = width
    sheet.row_dimensions[row].height = 32


def _finish(sheet, header_row, last_row, last_column, freeze_column="D"):
    if last_row > header_row:
        sheet.auto_filter.ref = f"A{header_row}:{get_column_letter(last_column)}{last_row}"
    sheet.freeze_panes = f"{freeze_column}{header_row + 1}"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True


def _save(workbook) -> bytes:
    workbook.properties.creator = "EduTriage"
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


# --- values -----------------------------------------------------------------


def _when(value) -> str:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
    if not isinstance(value, datetime):
        return ""
    return timezone.localtime(value).strftime("%Y-%m-%d %H:%M %Z")


def _chapters(label_rows) -> dict[int, str]:
    ids = {labels.get("scope_max_chapter_id") for labels in label_rows if isinstance(labels, dict)}
    return {
        chapter.pk: f"Ch {chapter.number} · {chapter.title}"
        for chapter in Chapter.objects.filter(pk__in=[pk for pk in ids if isinstance(pk, int)])
    }


def _choice_tones(task) -> dict[str, str]:
    labels = (task.label_schema or {}).get("labels") or []
    return {
        str(label).casefold(): CHOICE_TONES[index % len(CHOICE_TONES)] for index, label in enumerate(labels)
    }


def _label_cell(task, field, labels, chapters, choice_tones):
    """``(text, tone)`` for one label of a review."""
    value = (labels or {}).get(field)
    if field == "decision":
        return {"approve": ("Approve", "green"), "reject": ("Reject", "red")}.get(value, (value or "", None))
    if field == "slice":
        return value or "", SLICE_TONES.get(value)
    if field == "label":
        return value or "", choice_tones.get(str(value or "").casefold())
    if value is None:
        return "", None
    if field in {"evidence_verified", "scope_verified"}:
        return ("Yes", "green") if value else ("No", "red")
    if isinstance(value, bool):
        return ("Yes" if value else "No"), None
    if field == "scope_max_chapter_id":
        return chapters.get(value, str(value)), None
    return str(value), None


def _label_columns(task):
    """``(field, title, width, wrap)`` for the labels of a review of ``task``."""
    if task.type == AnnotationTask.TaskType.DATASET_REVIEW:
        return REVIEW_COLUMNS
    if "labels" in (task.label_schema or {}):
        return (("label", "Label", 18, False),)
    return (("labels", "Labels", 50, True),)


def _questions(task, item_ids=None) -> dict[int, tuple[int, str, str]]:
    """``{item_id: (position, question, candidate slice)}`` without loading evidence snapshots."""
    items = task.items.all() if item_ids is None else task.items.filter(pk__in=item_ids)
    return {
        pk: (position, question or "", slice_ or "")
        for pk, position, question, slice_ in items.values_list(
            "pk", "display_order", "payload__question", "payload__public_review__record__slice"
        )
    }


# --- the reviewer's file ----------------------------------------------------


def _summary(task, rows) -> str:
    if task.type == AnnotationTask.TaskType.DATASET_REVIEW:
        decisions = Counter((row.get("labels") or {}).get("decision") for row in rows)
        slices = Counter(
            (row.get("labels") or {}).get("slice") for row in rows if row.get("labels", {}).get("slice")
        )
        by_slice = "   ".join(f"{name} {count}" for name, count in sorted(slices.items()))
        text = f"{len(rows)} reviews:   {decisions['approve']} approved   ·   {decisions['reject']} rejected"
        return f"{text}      Approved by slice:   {by_slice}" if by_slice else text
    labels = Counter(str((row.get("labels") or {}).get("label", "")) for row in rows)
    return f"{len(rows)} reviews:   " + "   ·   ".join(
        f"{label} {count}" for label, count in labels.most_common()
    )


def reviewer_workbook(task, header: dict, rows: list[dict]) -> bytes:
    """The workbook a reviewer sends: a readable sheet plus the hidden rows to import."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "My reviews"
    label_columns = _label_columns(task)
    with_comment = task.type != AnnotationTask.TaskType.DATASET_REVIEW or any(
        row.get("comment") for row in rows
    )
    columns = [("#", 6), ("Item ID", 9), ("Question", 60)]
    columns += [(title, width) for _, title, width, _ in label_columns]
    columns += [("Comment", 30)] if with_comment else []
    columns += [("Minutes", 9), ("Reviewed at", 21)]
    name = header.get("annotator_name") or header["annotator_email"]
    header_row = _banner(
        sheet,
        [
            (f"EduTriage reviews · {task.title}", "title"),
            (
                f"Reviewer: {name} ({header['annotator_email']})      Task {task.pk}      "
                f"Exported {_when(header['exported_at'])}",
                "info",
            ),
            (_summary(task, rows), "info"),
            (
                "Send this file to the researcher exactly as it is. This sheet is read-only: to change a "
                "review, change it in EduTriage and download the file again.",
                "note",
            ),
        ],
        len(columns),
    )
    _header(sheet, header_row, columns)
    questions = _questions(task, [row["item_id"] for row in rows])
    chapters = _chapters(row.get("labels") for row in rows)
    choice_tones = _choice_tones(task)
    ordered = sorted(rows, key=lambda row: (questions.get(row["item_id"], (0,))[0], row["item_id"]))
    row_number = header_row
    for index, row in enumerate(ordered):
        row_number = header_row + 1 + index
        zebra = index % 2 == 1
        position, question, _ = questions.get(row["item_id"], ("", "", ""))
        values = [(position, None, False), (row["item_id"], None, False), (question, None, True)]
        for field, _, _, wrap in label_columns:
            if field == "labels":
                values.append((json.dumps(row.get("labels"), ensure_ascii=False), None, True))
            else:
                values.append((*_label_cell(task, field, row.get("labels"), chapters, choice_tones), wrap))
        if with_comment:
            values.append((row.get("comment") or "", None, True))
        values.append((round((row.get("time_spent_ms") or 0) / 60000, 1), None, False))
        values.append((_when(row.get("created_at")), None, False))
        for column, (value, tone, wrap) in enumerate(values, start=1):
            _put(sheet, row_number, column, value, tone=tone, wrap=wrap, zebra=zebra)
    _finish(sheet, header_row, row_number, len(columns))
    # Read-only against accidental typing; sorting, filtering and resizing still work.
    sheet.protection.sheet = True
    sheet.protection.autoFilter = sheet.protection.sort = False
    sheet.protection.formatColumns = sheet.protection.formatRows = False

    data = workbook.create_sheet(DATA_SHEET)
    for row_number, line in enumerate([header, *rows], start=1):
        text = json.dumps(line, ensure_ascii=True)  # ASCII: nothing Excel or XML could refuse
        for column, start in enumerate(range(0, len(text), CELL_CHUNK), start=1):
            data.cell(row=row_number, column=column, value=text[start : start + CELL_CHUNK]).data_type = "s"
    data.sheet_state = "veryHidden"
    workbook.properties.title = f"EduTriage reviews, task {task.pk}, {header['annotator_email']}"
    return _save(workbook)


def read_reviewer_workbook(source) -> tuple[dict, list[dict]]:
    """The checked ``(header, rows)`` of a reviewer's workbook (a path or a binary file)."""
    try:
        workbook = load_workbook(source, read_only=True, data_only=True)
    except Exception as exc:  # any unreadable upload is the sender's problem, not a server error
        raise ValidationError(
            "This is not an Excel workbook (.xlsx). Send the file from “Download my reviews” as it is."
        ) from exc
    try:
        if DATA_SHEET not in workbook.sheetnames:
            raise ValidationError(
                "This workbook holds no EduTriage reviews. Download it again with “Download my reviews”."
            )
        lines = []
        for values in workbook[DATA_SHEET].iter_rows(values_only=True):
            text = "".join(value for value in values if isinstance(value, str))
            if text:
                lines.append(text)
    finally:
        workbook.close()
    if not lines:
        raise ValidationError("The review file is empty")
    try:
        header, rows = json.loads(lines[0]), [json.loads(line) for line in lines[1:]]
    except json.JSONDecodeError as exc:
        raise ValidationError("The reviews in this workbook are damaged") from exc
    check_review_file(header, rows)
    return header, rows


# --- the researcher's comparison ---------------------------------------------


def _reviewers(task, annotations):
    assigned = [row.annotator for row in Assignment.objects.filter(task=task).select_related("annotator")]
    known = {user.pk for user in assigned}
    others = {row.annotator_id: row.annotator for row in annotations if row.annotator_id not in known}
    return sorted(assigned + list(others.values()), key=lambda user: user.pk)


def _field_agreement(task, by_item) -> list[tuple[str, int, int]]:
    """``(field, questions compared, questions where every reviewer gave the same label)``."""
    review = task.type == AnnotationTask.TaskType.DATASET_REVIEW
    results = []
    for field in compared_fields(task):
        compared = same = 0
        for reviews in by_item.values():
            labels = [row.labels or {} for row in reviews]
            if len(labels) < 2 or (
                review and field != "decision" and any(row.get("decision") != "approve" for row in labels)
            ):
                continue
            compared += 1
            same += all(field_matches(field, labels[0].get(field), other.get(field)) for other in labels[1:])
        results.append((field, compared, same))
    return results


def _summary_sheet(sheet, task, states, decisions, reviewers, annotations, by_item):
    review = task.type == AnnotationTask.TaskType.DATASET_REVIEW
    undecided = Counter(state["state"] for item_id, state in states.items() if item_id not in decisions)
    final = Counter(decision.labels.get("decision") for decision in decisions.values())
    row = _banner(
        sheet,
        [
            (f"EduTriage review comparison · {task.title}", "title"),
            (f"Task {task.pk}      {len(states)} questions      Exported {_when(timezone.now())}", "info"),
            (
                "Green: the reviewers agree.  Red: they disagree, so decide these yourself in EduTriage.  "
                "Orange cells on the Comparison sheet show exactly which labels differ.",
                "note",
            ),
        ],
        4,
    )
    _header(sheet, row, [("Status", 52), ("Questions", 14), ("", 21), ("", 30)])
    lines = [
        ("Both reviews in, reviewers agree: waiting for your decision", undecided["agree"], "green"),
        ("Both reviews in, reviewers disagree: waiting for your decision", undecided["disagree"], "red"),
        ("Waiting for reviews", undecided["waiting"], "gray"),
    ]
    if review:
        lines += [
            ("Final decision recorded: approved", final["approve"], "green"),
            ("Final decision recorded: rejected", final["reject"], "red"),
        ]
    for text, count, tone in lines:
        row += 1
        _put(sheet, row, 1, text, tone=tone)
        _put(sheet, row, 2, count, bold=True)

    row += 2
    _header(sheet, row, [("Reviewer", 52), ("Reviews", 14), ("Last review", 21), ("Email", 30)])
    done, last = Counter(), {}
    for annotation in annotations:
        done[annotation.annotator_id] += 1
        last[annotation.annotator_id] = max(
            last.get(annotation.annotator_id, annotation.created_at), annotation.created_at
        )
    for index, user in enumerate(reviewers):
        row += 1
        _put(sheet, row, 1, user.display_name, bold=True, zebra=index % 2 == 1)
        _put(sheet, row, 2, done[user.pk], zebra=index % 2 == 1)
        _put(sheet, row, 3, _when(last.get(user.pk)), zebra=index % 2 == 1)
        _put(sheet, row, 4, user.email, zebra=index % 2 == 1)

    row += 2
    _header(
        sheet,
        row,
        [("Agreement between reviewers", 52), ("Questions", 14), ("Same label", 21), ("Agreement", 30)],
    )
    for field, compared, same in _field_agreement(task, by_item):
        row += 1
        share = same / compared if compared else None
        tone = None if share is None else "green" if share >= 0.8 else "amber" if share >= 0.6 else "red"
        name = FIELD_TITLES.get(field, field)
        _put(
            sheet, row, 1, name if field in {"decision", "label"} or not review else f"{name} (both approved)"
        )
        _put(sheet, row, 2, compared)
        _put(sheet, row, 3, same)
        _put(sheet, row, 4, f"{share:.0%}" if share is not None else "—", tone=tone)
    if len(reviewers) == 2:
        key = "decision" if review else "label"
        first, second = (user.pk for user in reviewers)
        pairs = []
        for reviews in by_item.values():
            labels = {row.annotator_id: str((row.labels or {}).get(key, "")).casefold() for row in reviews}
            if first in labels and second in labels:
                pairs.append((labels[first], labels[second]))
        kappa = cohens_kappa(pairs)
        row += 1
        _put(sheet, row, 1, f"Cohen's κ on the {FIELD_TITLES[key].lower()}", bold=True)
        _put(sheet, row, 2, len(pairs))
        _put(sheet, row, 3, "—" if kappa is None else round(kappa, 3), bold=True)
        _put(sheet, row, 4, interpret_kappa(kappa), wrap=True)


def comparison_workbook(task) -> bytes:
    """Every question with each reviewer's labels side by side and the final decision so far."""
    review = task.type == AnnotationTask.TaskType.DATASET_REVIEW
    annotations = list(Annotation.objects.filter(item__task=task).select_related("annotator").order_by("pk"))
    by_item = defaultdict(list)
    for annotation in annotations:
        by_item[annotation.item_id].append(annotation)
    reviews = {(row.item_id, row.annotator_id): row for row in annotations}
    reviewers = _reviewers(task, annotations)
    states = item_states(task)
    decisions = {
        row.item_id: row
        for row in DatasetReviewDecision.objects.filter(item__task=task).select_related("adjudicated_by")
    }
    questions = _questions(task)
    chapters = _chapters([row.labels for row in annotations] + [row.labels for row in decisions.values()])
    choice_tones = _choice_tones(task)

    workbook = Workbook()
    _summary_sheet(workbook.active, task, states, decisions, reviewers, annotations, by_item)
    workbook.active.title = "Summary"
    sheet = workbook.create_sheet("Comparison")

    label_columns = COMPARE_COLUMNS if review else _label_columns(task) + (("comment", "Comment", 26, True),)
    columns = [("#", 6), ("Item ID", 8), ("Question", 50)]
    columns += [("Candidate slice", 9)] if review else []
    columns += [("Agreement", 11), ("Labels that differ", 22)]
    fills = {}
    for index, user in enumerate(reviewers):
        for _, title, width, _ in label_columns:
            columns.append((f"{user.display_name}: {title}", width))
            fills[len(columns)] = REVIEWER_FILLS[index % len(REVIEWER_FILLS)]
    if review:
        columns += [
            ("Final decision", 12),
            ("Decided by", 16),
            ("Adjudication rationale", 40),
            ("Decided at", 21),
        ]
    header_row = _banner(
        sheet,
        [
            (f"Reviews side by side · {task.title}", "title"),
            (
                "Each reviewer has their own heading colour. Orange cells are the labels that differ.",
                "note",
            ),
        ],
        len(columns),
    )
    _header(sheet, header_row, columns, fills)

    row_number = header_row
    ordered = sorted(questions.items(), key=lambda entry: (entry[1][0], entry[0]))
    for index, (item_id, (position, question, candidate_slice)) in enumerate(ordered):
        row_number = header_row + 1 + index
        zebra = index % 2 == 1
        state = states.get(item_id, {"state": "waiting", "differences": []})
        differences = set(state["differences"])
        text, tone = STATES[state["state"]]
        values = [(position, None, False), (item_id, None, False), (question, None, True)]
        if review:
            values.append((candidate_slice, SLICE_TONES.get(candidate_slice), False))
        values.append((text, tone, False))
        values.append(
            (", ".join(FIELD_TITLES.get(field, field) for field in state["differences"]), None, True)
        )
        for user in reviewers:
            annotation = reviews.get((item_id, user.pk))
            for field, _, _, wrap in label_columns:
                if annotation is None:
                    values.append(("", None, False))
                    continue
                if field == "comment":
                    values.append((annotation.comment, None, True))
                    continue
                if field == "labels":
                    values.append((json.dumps(annotation.labels, ensure_ascii=False), None, True))
                    continue
                shown, shown_tone = _label_cell(task, field, annotation.labels, chapters, choice_tones)
                if field in differences and field != "decision":
                    shown_tone = "diff"
                values.append((shown, shown_tone, wrap))
        if review:
            decision = decisions.get(item_id)
            if decision is None:
                values += [("", None, False)] * 4
            else:
                values += [
                    _label_cell(task, "decision", decision.labels, chapters, choice_tones) + (False,),
                    (decision.adjudicated_by.display_name, None, False),
                    (decision.rationale, None, True),
                    (_when(decision.created_at), None, False),
                ]
        for column, (value, tone, wrap) in enumerate(values, start=1):
            _put(sheet, row_number, column, value, tone=tone, wrap=wrap, zebra=zebra)
    _finish(sheet, header_row, row_number, len(columns))
    workbook.properties.title = f"EduTriage review comparison, task {task.pk}"
    return _save(workbook)


__all__ = [
    "XLSX_CONTENT_TYPE",
    "comparison_workbook",
    "read_reviewer_workbook",
    "reviewer_workbook",
]

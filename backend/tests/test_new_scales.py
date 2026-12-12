"""PHQ-9 / GAD-7 / DASS-21 / SDQ integration.

Covers the generic JSON scorer, audience-based access control (including the new
college grade level), risk rules, export columns and class-report scale scopes.
"""

import io
import json
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import select

from app.engine.risk import evaluate_risks, should_notify_admin
from app.engine.scoring import score_assessment
from app.main import _load_scale_payloads
from app.models import Class, GradeLevel, Notification, UserRole
from tests.conftest import auth_token, create_user

DATA_DIR = Path(__file__).parent.parent / "app" / "scales" / "data"
NEW_SCALES = ("phq9", "gad7", "dass21", "sdq")


def _load(name: str) -> dict:
    return json.loads((DATA_DIR / f"{name}.json").read_text(encoding="utf-8"))


def _answers(scale: dict, value: int = 0) -> dict[int, int]:
    return {item["id"]: value for item in scale["items"]}


def _distribute(scale: dict, total: int) -> dict[int, int]:
    """Spread ``total`` points across items, honouring the 0–3 option ceiling."""
    answers = _answers(scale)
    remaining = total
    for item in scale["items"]:
        if remaining <= 0:
            break
        value = min(3, remaining)
        answers[item["id"]] = value
        remaining -= value
    assert remaining == 0, f"total {total} exceeds instrument maximum"
    return answers


async def _college_class(db, name: str = "2024级计算机1班") -> Class:
    cls = Class(name=name, grade_level=GradeLevel.COLLEGE)
    db.add(cls)
    await db.commit()
    await db.refresh(cls)
    return cls


# ---------------------------------------------------------------- seeding


def test_bundled_scales_include_new_instruments():
    ids = {p["id"] for p in _load_scale_payloads()}
    assert set(NEW_SCALES).issubset(ids)
    assert {"mht", "mssmhs", "teacher_ref"}.issubset(ids)


# ---------------------------------------------------------------- scoring


def test_phq9_band_boundaries():
    scale = _load("phq9")
    for total, level in [
        (4, "normal"),
        (5, "mild"),
        (9, "mild"),
        (10, "subthreshold"),
        (14, "subthreshold"),
        (15, "moderate_plus"),
        (19, "moderate_plus"),
        (20, "high"),
    ]:
        answers = _distribute(scale, total)
        scores = score_assessment(scale, answers)
        assert scores["total_score"] == total
        assert scores["total_level"] == level, (total, scores["total_level"])
        assert scores["total_label"]


def test_gad7_band_boundaries():
    scale = _load("gad7")
    answers = _distribute(scale, 10)
    assert score_assessment(scale, answers)["total_level"] == "subthreshold"
    answers = _distribute(scale, 16)
    scores = score_assessment(scale, answers)
    assert scores["total_score"] == 16
    assert scores["total_level"] == "high"


def test_dass21_uses_standard_score_multiplier():
    scale = _load("dass21")
    answers = _answers(scale)
    # depression items 3,5,10,13,16,17,21 — set two items to 3 and one to 4? max 3.
    depression_ids = next(s for s in scale["subscales"] if s["key"] == "depression")["item_ids"]
    for iid in depression_ids[:3]:
        answers[iid] = 3          # raw 9 -> standard 18 (moderate)
    anxiety_ids = next(s for s in scale["subscales"] if s["key"] == "anxiety")["item_ids"]
    for iid in anxiety_ids[:2]:
        answers[iid] = 3          # raw 6 -> standard 12 (moderate)
    scores = score_assessment(scale, answers)
    assert scores["factors"]["depression"]["sum"] == 9
    assert scores["factors"]["depression"]["score"] == 18
    assert scores["factor_bands"]["depression"]["level"] == "moderate_plus"
    assert scores["factors"]["anxiety"]["score"] == 12
    assert scores["factor_bands"]["anxiety"]["level"] == "moderate_plus"
    # No total band is defined for DASS-21, only per-dimension severity.
    assert "total_level" not in scores
    assert scores["total_mean"] == round(15 / 21, 2)


def test_sdq_reverse_scoring_and_total_excludes_prosocial():
    scale = _load("sdq")
    answers = _answers(scale)
    # Item 7 is reverse-scored: raw 0 -> 2.
    answers[7] = 0
    answers[5] = 2
    scores = score_assessment(scale, answers)
    assert scores["factors"]["conduct"]["sum"] == 4  # 2 + 2 + 0 + 0 + 0
    assert scores["factor_bands"]["conduct"]["level"] == "mild"

    # Prosocial items must not contribute to the total-difficulties score.
    baseline = score_assessment(scale, _answers(scale))
    only_prosocial = _answers(scale)
    prosocial_ids = next(s for s in scale["subscales"] if s["key"] == "prosocial")["item_ids"]
    for iid in prosocial_ids:
        only_prosocial[iid] = 2
    scores = score_assessment(scale, only_prosocial)
    assert scores["total_score"] == baseline["total_score"]
    assert scores["factors"]["prosocial"]["sum"] == 10
    assert scores["factor_bands"]["prosocial"]["level"] == "normal"


def test_new_scale_risk_rules_notify_only_for_high_and_critical():
    scale = _load("phq9")
    answers = _answers(scale)
    answers[9] = 1  # suicidal ideation
    scores = score_assessment(scale, answers)
    flags = evaluate_risks(scale, answers, scores)
    assert any(f["rule_id"] == "phq9-suicidal-ideation" for f in flags)
    assert any(should_notify_admin(f, "phq9") for f in flags)

    sdq = _load("sdq")
    sdq_answers = _answers(sdq)
    sdq_scores = score_assessment(sdq, sdq_answers)
    sdq_flags = evaluate_risks(sdq, sdq_answers, sdq_scores)
    assert all(f["severity"] == "info" for f in sdq_flags)
    assert not any(should_notify_admin(f, "sdq") for f in sdq_flags)
    assert not should_notify_admin({"severity": "info"}, "teacher_ref")


# ---------------------------------------------------------------- access


async def test_college_student_sees_adult_scales_but_not_school_ones(client, db):
    cls = await _college_class(db)
    await create_user(db, UserRole.STUDENT, "stu_college", class_id=cls.id)
    token = await auth_token(client, "stu_college")
    headers = {"Authorization": f"Bearer {token}"}

    resp = await client.get("/api/assess/scales", headers=headers)
    assert resp.status_code == 200, resp.text
    ids = {s["scale_id"] for s in resp.json()}
    assert {"phq9", "gad7", "dass21"}.issubset(ids)
    # MHT/SDQ audiences exclude college students.
    assert "mht" not in ids and "sdq" not in ids
    assert "teacher_ref" not in ids


async def test_junior_student_cannot_start_senior_only_scale(client, db):
    from tests.conftest import create_class

    cls = await create_class(db, "八年级(1)班")
    await create_user(db, UserRole.STUDENT, "stu_junior", class_id=cls.id)
    token = await auth_token(client, "stu_junior")
    headers = {"Authorization": f"Bearer {token}"}

    ok = await client.post("/api/assess/start", json={"scale_id": "phq9"}, headers=headers)
    assert ok.status_code == 200, ok.text

    denied = await client.post("/api/assess/start", json={"scale_id": "dass21"}, headers=headers)
    assert denied.status_code == 403, denied.text


async def test_phq9_full_flow_and_notification(client, db):
    from tests.conftest import create_class

    cls = await create_class(db, "八年级(2)班")
    student = await create_user(db, UserRole.STUDENT, "stu_phq", class_id=cls.id)
    token = await auth_token(client, "stu_phq")
    headers = {"Authorization": f"Bearer {token}"}

    start = await client.post("/api/assess/start", json={"scale_id": "phq9"}, headers=headers)
    assert start.status_code == 200, start.text
    aid = start.json()["assessment_id"]

    answered = set()
    for _ in range(20):
        nxt = await client.get(f"/api/assess/{aid}/next", headers=headers)
        assert nxt.status_code == 200, nxt.text
        data = nxt.json()
        if data["finished"]:
            break
        # Item 9 positive triggers the critical rule; everything else negative.
        value = 1 if data["item_id"] == 9 else 0
        resp = await client.post(
            f"/api/assess/{aid}/answer",
            json={"item_id": data["item_id"], "value": value},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        answered.add(data["item_id"])

    assert len(answered) == 9
    finish = await client.post(f"/api/assess/{aid}/finish", headers=headers)
    assert finish.status_code == 200, finish.text

    report = await client.get(f"/api/assess/{aid}/report", headers=headers)
    assert report.status_code == 200, report.text
    body = report.json()
    assert body["scale_id"] == "phq9"
    assert body["scores"]["total_score"] == 1
    assert body["scores"]["total_level"] == "normal"
    assert any(f["rule_id"] == "phq9-suicidal-ideation" for f in body["risk_flags"])

    rows = (await db.execute(select(Notification))).scalars().all()
    assert any(
        n.severity.value == "critical"
        and n.ref_student_id == student.id
        and "PHQ-9" in n.body
        for n in rows
    )


# ---------------------------------------------------------------- reporting


async def _completed_phq(db, student, total: int = 5) -> None:
    from app.models import Assessment, AssessmentStatus, Result

    assessment = Assessment(
        user_id=student.id, scale_id="phq9", status=AssessmentStatus.COMPLETED
    )
    db.add(assessment)
    await db.flush()
    db.add(
        Result(
            assessment_id=assessment.id,
            scores={
                "total_score": total,
                "total_mean": round(total / 9, 2),
                "total_level": "mild",
                "total_label": "轻度抑郁症状",
                "factors": {
                    "depression": {"name": "抑郁症状", "sum": total, "mean": round(total / 9, 2), "score": total}
                },
                "factor_bands": {"depression": {"level": "mild", "label": "轻度"}},
            },
            risk_flags=[],
        )
    )
    await db.commit()


async def test_phq9_export_has_total_and_rating_columns(client, db):
    from tests.conftest import create_class

    cls = await create_class(db, "八年级(3)班")
    done = await create_user(db, UserRole.STUDENT, "stu_phq_done", real_name="完成生", class_id=cls.id)
    await create_user(db, UserRole.STUDENT, "stu_phq_pending", real_name="未完成生", class_id=cls.id)
    await _completed_phq(db, done)
    await create_user(db, UserRole.SCHOOL_ADMIN, "admin_new")

    token = await auth_token(client, "admin_new")
    resp = await client.get(
        f"/api/admin/reports/export?class_id={cls.id}&scale_id=phq9&format=xlsx",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.text
    wb = load_workbook(io.BytesIO(resp.content))
    rows = list(wb.active.iter_rows(values_only=True))
    header, data = rows[0], rows[1:]
    assert "总分" in header and "评级" in header
    assert "抑郁症状" not in header  # single-factor scale: no dimension column
    by_name = {r[0]: r for r in data}
    assert by_name["未完成生"][3] == "未完成"
    assert by_name["完成生"][3] == "已完成"
    assert by_name["完成生"][header.index("总分")] == 5
    assert by_name["完成生"][header.index("评级")] == "轻度抑郁症状"


async def test_dass21_export_uses_dimension_columns(client, db):
    from app.models import Assessment, AssessmentStatus, Result
    from tests.conftest import create_class

    cls = await create_class(db, "高二(1)班")
    student = await create_user(db, UserRole.STUDENT, "stu_dass_exp", real_name="DASS生", class_id=cls.id)
    assessment = Assessment(
        user_id=student.id, scale_id="dass21", status=AssessmentStatus.COMPLETED
    )
    db.add(assessment)
    await db.flush()
    db.add(
        Result(
            assessment_id=assessment.id,
            scores={
                "total_mean": 1.0,
                "factors": {
                    "depression": {"name": "抑郁", "sum": 5, "mean": 0.71, "score": 10},
                    "anxiety": {"name": "焦虑", "sum": 6, "mean": 0.86, "score": 12},
                    "stress": {"name": "压力", "sum": 10, "mean": 1.43, "score": 20},
                },
                "factor_bands": {
                    "depression": {"level": "mild", "label": "轻度"},
                    "anxiety": {"level": "moderate_plus", "label": "中度"},
                    "stress": {"level": "moderate_plus", "label": "中度"},
                },
            },
            risk_flags=[],
        )
    )
    await db.commit()
    await create_user(db, UserRole.SCHOOL_ADMIN, "admin_dass")

    token = await auth_token(client, "admin_dass")
    resp = await client.get(
        f"/api/admin/reports/export?class_id={cls.id}&scale_id=dass21&format=xlsx",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.text
    wb = load_workbook(io.BytesIO(resp.content))
    rows = list(wb.active.iter_rows(values_only=True))
    header, data = rows[0], rows[1:]
    assert header[7] == "总均分"
    assert "抑郁" in header and "焦虑" in header and "压力" in header
    row = next(r for r in data if r[0] == "DASS生")
    assert row[header.index("评级")] == "见各维度"


async def test_teacher_scale_cannot_be_exported(client, db):
    from tests.conftest import create_class

    cls = await create_class(db, "八年级(4)班")
    await create_user(db, UserRole.SCHOOL_ADMIN, "admin_new2")
    token = await auth_token(client, "admin_new2")
    resp = await client.get(
        f"/api/admin/reports/export?class_id={cls.id}&scale_id=teacher_ref&format=xlsx",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 400


async def test_class_report_scale_scope_accepts_new_scale(client, db):
    from tests.conftest import create_class

    cls = await create_class(db, "八年级(5)班")
    student = await create_user(db, UserRole.STUDENT, "stu_scope_new", class_id=cls.id)
    await _completed_phq(db, student)
    await create_user(db, UserRole.SCHOOL_ADMIN, "admin_scope_new")
    token = await auth_token(client, "admin_scope_new")
    headers = {"Authorization": f"Bearer {token}"}

    phq = await client.get("/api/admin/reports/classes?scale_id=phq9", headers=headers)
    assert phq.status_code == 200, phq.text
    row = next(r for r in phq.json() if r["class_id"] == cls.id)
    assert row["completed_count"] == 1
    assert row["pending"] == 0

    allscales = await client.get("/api/admin/reports/classes?scale_id=all", headers=headers)
    assert allscales.status_code == 200
    assert next(r for r in allscales.json() if r["class_id"] == cls.id)["completed_count"] == 1

    bogus = await client.get("/api/admin/reports/classes?scale_id=bogus", headers=headers)
    assert bogus.status_code == 400


async def test_teacher_scales_endpoint_excludes_teacher_self_assessment(client, db):
    from tests.conftest import create_class

    cls = await create_class(db, "八年级(6)班")
    await create_user(db, UserRole.TEACHER, "tea_scales", class_id=cls.id, is_homeroom=True)
    token = await auth_token(client, "tea_scales")
    resp = await client.get(
        "/api/teacher/scales", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 200, resp.text
    ids = {s["scale_id"] for s in resp.json()}
    assert {"mht", "mssmhs", "phq9", "gad7", "dass21", "sdq"}.issubset(ids)
    assert "teacher_ref" not in ids


async def test_admin_can_sync_missing_bundled_scales(client, db):
    """发布新镜像/恢复数据库后，管理员可补齐缺失的内置量表。"""
    from sqlalchemy import delete

    from app.models import ScaleDef
    from tests.conftest import create_class

    # Simulate an old database that predates the new instruments.
    await db.execute(delete(ScaleDef).where(ScaleDef.scale_id == "phq9"))
    await db.commit()
    await create_user(db, UserRole.SCHOOL_ADMIN, "admin_sync")
    token = await auth_token(client, "admin_sync")
    headers = {"Authorization": f"Bearer {token}"}

    before = await client.get("/api/admin/scales", headers=headers)
    assert before.status_code == 200
    assert "phq9" not in {s["scale_id"] for s in before.json()}

    sync = await client.post("/api/admin/scales/sync", headers=headers)
    assert sync.status_code == 200, sync.text
    assert "phq9" in sync.json()["added"]
    assert sync.json()["total"] >= 7

    cls = await create_class(db, "八年级(9)班")
    await create_user(db, UserRole.STUDENT, "stu_sync", class_id=cls.id)
    student_token = await auth_token(client, "stu_sync")
    scales = await client.get(
        "/api/assess/scales", headers={"Authorization": f"Bearer {student_token}"}
    )
    assert "phq9" in {s["scale_id"] for s in scales.json()}

    # Idempotent: a second sync adds nothing.
    again = await client.post("/api/admin/scales/sync", headers=headers)
    assert again.json()["added"] == []


async def test_scale_sync_requires_admin(client, db):
    await create_user(db, UserRole.TEACHER, "tea_sync")
    token = await auth_token(client, "tea_sync")
    resp = await client.post(
        "/api/admin/scales/sync", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 403

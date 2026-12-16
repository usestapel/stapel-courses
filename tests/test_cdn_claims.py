"""Course covers and lesson media are claimed, so the CDN's unclaimed-upload sweep never reaps them.

Every test drives the module's own public path (the author API) against the
real CDN sweep a TTL plus an hour ahead (``stapel_cdn.testing.sweep_survival``).
Before 0.2.0 nothing registered ``Course.cover_media_id`` / ``Lesson.blocks``
(and the column was too short to hold a ref at all), so an uploaded cover or
video was destroyed 48 h after upload.
"""
import pytest
from django.db import transaction

from stapel_courses.models import Course, Lesson

from .factories import V1, make_course, make_lesson, make_module

pytestmark = pytest.mark.django_db

HASH = "a" * 64


def _holders(ref):
    from stapel_cdn.models import Image

    return Image.objects.get(file_hash=ref.split("/")[1]).refs


@pytest.fixture
def authoring(staff, client_for):
    return client_for(staff)


def test_the_claim_keys_are_frozen():
    """Claims written under these keys are what a later release must find and release."""
    from stapel_core.django.cdn.claims import claim_key, claim_refs

    course = Course(pk=7, slug="c", title="C", author_id="1", cover_media_id=f"course/{HASH}")
    assert claim_key(course) == ("courses", "course", "7")
    assert claim_refs(course) == {f"course/{HASH}"}

    lesson = Lesson(pk=9, title="L", blocks=[
        {"type": "video", "media_id": f"lesson/{HASH}"},
        {"type": "attachment", "media_id": f"lesson/{'b' * 64}", "name": "a.pdf"},
        {"type": "text", "text": "hello"},
    ])
    assert claim_key(lesson) == ("courses", "lesson", "9")
    assert claim_refs(lesson) == {f"lesson/{HASH}", f"lesson/{'b' * 64}"}


def test_ids_that_are_not_refs_are_stored_and_claim_nothing():
    """Opaque ids (recordings, legacy test ids, a bare hash) keep working and are never guessed into refs."""
    from stapel_core.django.cdn.claims import claim_refs

    for opaque in ("demo-video-1", "cdn-1", HASH, "rec_01HZ"):
        course = Course.objects.create(slug=f"c-{opaque[:8]}", title="C", author_id="1", cover_media_id=opaque)
        assert Course.objects.get(pk=course.pk).cover_media_id == opaque
        assert claim_refs(course) == frozenset()
    lesson = make_lesson(make_module(make_course(None)))
    lesson.blocks = [{"type": "video", "media_id": "demo-video-1"}, {"type": "video", "media_id": HASH}]
    lesson.save()
    assert claim_refs(Lesson.objects.get(pk=lesson.pk)) == frozenset()


def test_course_cover_survives_sweep(authoring, staff):
    from stapel_cdn.testing import sweep_survival

    with sweep_survival() as media:
        old = media.upload_image(staff, kind="course")
        resp = authoring.post(f"{V1}/author/courses/", {"slug": "intro", "title": "Intro",
                                                         "cover_media_id": old}, format="json")
        assert resp.status_code == 201, resp.content
        course_id = resp.json()["id"]
        media.assert_survives(old)
        assert _holders(old) == [f"courses/course/{course_id}"]

        # replacing the cover releases the old one and claims the new one
        # (uploaded now: an earlier sweep would reap it unclaimed)
        new = media.upload_image(staff, kind="course")
        resp = authoring.patch(f"{V1}/author/courses/{course_id}/", {"cover_media_id": new}, format="json")
        assert resp.status_code == 200, resp.content
        media.assert_reaped(old)
        media.assert_survives(new)

        # a write that does not touch the cover keeps the claim
        resp = authoring.patch(f"{V1}/author/courses/{course_id}/", {"title": "Intro 2"}, format="json")
        assert resp.status_code == 200
        media.assert_survives(new)

        assert authoring.delete(f"{V1}/author/courses/{course_id}/").status_code == 204
        media.assert_reaped(new)


def test_lesson_block_media_survives_sweep(authoring, staff):
    from stapel_cdn.testing import sweep_survival

    course = make_course(staff, status="draft")
    module = make_module(course)
    with sweep_survival() as media:
        video, doc = media.upload_image(staff, kind="lesson"), media.upload_image(staff, kind="lesson")
        resp = authoring.post(f"{V1}/author/modules/{module.pk}/lessons/", {"title": "L1", "blocks": [
            {"type": "text", "text": "Hello"},
            {"type": "video", "media_id": video},
            {"type": "attachment", "media_id": doc, "name": "notes.pdf"},
        ]}, format="json")
        assert resp.status_code == 201, resp.content
        lesson_id = resp.json()["id"]
        media.assert_survives(video)
        media.assert_survives(doc)
        assert _holders(video) == [f"courses/lesson/{lesson_id}"]

        # dropping a block releases its media, the other one stays
        resp = authoring.patch(f"{V1}/author/lessons/{lesson_id}/", {"blocks": [
            {"type": "video", "media_id": video},
        ]}, format="json")
        assert resp.status_code == 200, resp.content
        media.assert_reaped(doc)
        media.assert_survives(video)

        # a write that does not touch the blocks keeps the claim
        assert authoring.patch(f"{V1}/author/lessons/{lesson_id}/", {"free_preview": True},
                               format="json").status_code == 200
        media.assert_survives(video)

        assert authoring.delete(f"{V1}/author/lessons/{lesson_id}/").status_code == 204
        media.assert_reaped(video)


def test_deleting_a_course_releases_its_lessons_media_by_cascade(staff):
    from stapel_cdn.testing import sweep_survival

    with sweep_survival() as media:
        cover, video = media.upload_image(staff, kind="course"), media.upload_image(staff, kind="lesson")
        course = make_course(staff, status="draft", cover_media_id=cover)
        lesson = make_lesson(make_module(course))
        lesson.blocks = [{"type": "video", "media_id": video}]
        lesson.save()
        media.assert_survives(cover)
        media.assert_survives(video)
        course.delete()
        media.assert_reaped(cover)
        assert media.resolve(video) is None


def test_a_bare_queryset_update_of_a_ref_is_refused(staff):
    from stapel_core.django.cdn import claims
    from stapel_core.django.cdn.claims import UntrackedCdnRefWrite

    course = make_course(staff)
    lesson = make_lesson(make_module(course))
    with pytest.raises(UntrackedCdnRefWrite), transaction.atomic():
        Course.objects.filter(pk=course.pk).update(cover_media_id=f"course/{HASH}")
    with pytest.raises(UntrackedCdnRefWrite), transaction.atomic():
        Lesson.objects.filter(pk=lesson.pk).update(blocks=[{"type": "video", "media_id": f"lesson/{HASH}"}])
    # the sanctioned route works
    assert claims.update(Course.objects.filter(pk=course.pk), cover_media_id="") == 1


def test_the_migration_widens_the_cover_column_and_nothing_else():
    """0002 widens varchar(64) to the ref shape (expand-only) and re-types blocks (no DDL)."""
    from importlib import import_module

    migration = import_module("stapel_courses.migrations.0002_cdn_ref_fields").Migration
    assert [(type(o).__name__, o.model_name, o.name) for o in migration.operations] == [
        ("AlterField", "course", "cover_media_id"),
        ("AlterField", "lesson", "blocks"),
    ]
    assert migration.operations[0].field.max_length == 150

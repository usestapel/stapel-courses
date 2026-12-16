# Changelog

All notable changes to stapel-courses are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Pre-1.0 semver: **minor = breaking**, patch = compatible.

## [0.2.0] - 2026-12-16

Course covers and lesson media are claimed, and the columns can hold a real
ref. **Breaking for deployments** (floors, one column widened, backfill); no
endpoint, field or error is added or removed.

- **Fix: a cover or lesson video uploaded to the CDN was destroyed 48 h
  later.** `Course.cover_media_id` and `Lesson.blocks` never registered a
  claim, so the CDN's unclaimed-upload sweep reaped them. And the id could not
  be a ref at all: the model column and the API validators capped it at 64
  characters while a stapel-cdn ref (`<kind>/<64 hex>`) is 70 or more. Both are
  now `CdnRefField` / `CdnRefListField` (stapel-core 0.105), claimed by
  construction under the frozen keys `courses/course/<id>` and
  `courses/lesson/<id>`. A course keeps its cover while it exists (draft,
  published, archived); a lesson keeps the media of its video and attachment
  blocks (any block carrying a string `media_id`, host block types included).
  Replacing or removing media, deleting a lesson, module or course (cascade)
  releases it.
- **Ids that are not refs are untouched.** Before 0.2.0 the column stored
  whatever the host sent, unvalidated (a recordings id, an opaque string, a
  bare hash). Those rows keep working and claim nothing; the field never
  guesses a `<kind>/` prefix. No data migration.
- **Migration `0002_cdn_ref_fields`**: **real DDL, expand-only** -
  `ALTER TABLE courses_course ALTER COLUMN cover_media_id TYPE varchar(150)`
  (64 to 150; on PostgreSQL a metadata-only change, no table rewrite, no data
  change) - and a no-op re-typing of `Lesson.blocks` (`sqlmigrate` prints
  `-- (no-op)`). Old code keeps working against the wider column.
- **API**: `maxLength` of `cover_media_id` and of the video / attachment
  `media_id` is 150 (was 64) in `docs/schema.json` / `schema.v2.json`; this is
  the only contract change besides core's own `error.403.delegation_scope`
  entering the error catalog with the new core floor.
- **Floors**: `stapel-core>=0.105.0,<1.0`; test extra `stapel-cdn>=0.33.0,<1.0`;
  `cdn_claim_proof = "require"` in the pytest config.
- **Tests**: `tests/test_cdn_claims.py` proves survival at TTL + 1 h for the
  cover and for block media through the author API, release on replace, block
  removal, delete and course cascade, pins both keys, and asserts a bare
  `QuerySet.update` of a ref is refused; 6 of its 7 tests are red against 0.1.0.
- **Upgrade (hosts running the CDN)**: pause the CDN sweep, deploy, run
  `manage.py cdn_claims_sync --json` (re-asserts every claim from the rows),
  run it again and check `added: 0`, check
  `manage.py cdn_sweep_unclaimed --dry-run --as-of +49h --json` lists none of
  your media, restore the sweep. Details in MODULE.md.

## [0.1.0] - 2026-11-28

- **Contract profile 2:** `docs/schema.v2.json` beside `docs/schema.json`, for
  a native client generator; `tests/test_contract_profile2.py` on stapel-tools
  0.84.0 `contract_gates`; `make contract-check` in CI. Requires
  stapel-core 0.99.3 (errors.json and the generic 404 binding).

First release: courses, lessons, enrollment, progress, quizzes and
certificates — the base of an education product.

### Added
- **Content**: `Course` (slug, draft/published/archived, author, cover media
  id, level, language, summary, description) → `Module` → `Lesson` (ordered;
  typed content blocks text / video / attachment / embed with a merge
  registry `BLOCK_TYPES`, typed on the wire as the `LessonBlock` union with
  an open `CustomBlock` for host types; duration; free preview; required;
  review flag).
- **Enrollment** with a table FSM (pending → active → completed / expired /
  cancelled; re-grant), sources free / purchase / entitlement / staff, an
  optional expiry from `Course.access_days` (beat `expire_enrollments`,
  `manage.py courses_housekeeping`).
- **Access gate**: strategy registry `ACCESS_STRATEGIES` (free, enrolled,
  purchased, entitlement; REPLACE by dotted path), lock reasons per lesson in
  the outline and in `error.403.lesson_locked` (params `reason`,
  `unlocks_at`, `after_lesson_id`, `after_quiz_id`, declared in
  `errors.json` and gated by `tests/test_error_params.py`); drip by days since
  enrollment or by fixed date; sequential unlock (required lessons and
  quizzes). An unreachable entitlement Function answers 503, never a guess.
- **Purchases** through the orders seam: `courses.purchasables` resolver,
  `preset.SETTINGS_DEFAULTS` registering type `course`, consumers of
  `orders.order.placed` / `.paid` / `.status_changed` / `.refunded`
  (idempotent ledger `CoursePurchase`; `PURCHASE_ACTIVATION` paid /
  confirmed / placed; cancel and refund close only the order's own grant).
- **Progress**: idempotent forward-only upserts with the playback position, a
  progress cache on the enrollment recounted under its row lock, the
  completion rule (`COMPLETION_RULE`), a staff/author review verdict.
- **Quizzes** on a lesson or a module: single / multiple choice, true/false,
  short text (exact / normalised); server grading, pass mark, attempt limits
  counted under a lock, a stored shuffle seed, reveal modes; no right answer
  is sent before submission.
- **Author API shapes**: author writes take request components
  (`Author<Resource>Request` for POST, `PatchedAuthor<Resource>` for PATCH)
  without read-only fields; author/staff enrollments are `AuthorEnrollment`
  with `user_id` and a `LearnerCard` resolved through `CARDS_FUNCTION`
  (`profiles.public_cards`, never imported; absent → `user_id` only).
- **Review queue** `GET author/reviews/` (anchor, `?course=`): the lessons
  submitted for review in the caller's courses, with the learner.
- **Course certificates** `GET author/courses/{id}/certificates/` (anchor,
  `?revoked=`): number, holder, learner, issue and revocation;
  `POST author/certificates/{number}/revoke/` answers `AuthorCertificate`.
- **`embed_hosts`** on the outline, the lesson and the author tree (the
  `EMBED_HOSTS` allowlist authoring enforces); `EMBED_HOSTS` is a
  capabilities axis. It fails closed, as in stapel-cms: the default is the
  YouTube, Vimeo and Google Maps hosts, an empty list accepts no embed block,
  a host matches exactly (case-folded, no userinfo, no port), and an entry
  that is not a bare host name is `stapel_courses.E007`.
- **`GET author/access-strategies/`**: the registered access strategies
  (built-ins and the host's `ACCESS_STRATEGIES`) and `DEFAULT_ACCESS`, the
  set `Course.access` is validated against.
- **Error catalogs** `translations/errors.{ru,es}.json` for every code in
  `errors.py` (with the `.state.json` provenance sidecar), shipped in the
  wheel, and the per-language error reference `docs/errors.{en,ru,es}.md`;
  `tests/test_error_i18n.py` gates coverage, drift, placeholders, foreign
  keys and packaging.
- **Certificates**: issued once on completion, `PREFIX-YYYY-XXXXXXXX`
  numbers, public verification showing only `PUBLIC_VERIFY_FIELDS`,
  revocation.
- **API** `/courses/api/v1/` (learner + author/staff), facts
  `courses.enrollment.activated|status_changed`, `courses.course.completed`,
  `courses.certificate.issued`, Functions `courses.purchasables`,
  `courses.enrollment.status`, `courses.certificate.verify`, GDPR provider and
  owner, `user.merged` handler, admin, system checks E001–E006/W001,
  `manage.py courses_seed_demo`.

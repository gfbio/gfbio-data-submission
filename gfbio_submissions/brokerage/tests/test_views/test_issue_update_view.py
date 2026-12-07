import json
from pprint import pprint
from unittest import skip
from unittest.mock import patch

import arrow
import requests
import responses
from django.conf import settings
from django.contrib.auth.models import Group
from django.core import mail
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from gfbio_submissions.brokerage.configuration.settings import (
    ENA,
    ENA_PANGAEA,
    GENERIC,
    GFBIO_HELPDESK_TICKET,
    SUBMISSION_DELAY,
)
from gfbio_submissions.brokerage.tests.utils import (
    _create_submission_via_serializer,
    _get_jira_hook_request_data,
)
from gfbio_submissions.generic.models.request_log import RequestLog
from gfbio_submissions.users.models import User

from ...models.additional_reference import AdditionalReference
from ...models.submission import Submission


class TestJiraIssueUpdateView(APITestCase):
    embargo_changelog = {"items": [{"fieldId": "customfield_10200"}]}

    @staticmethod
    def _create_user(username, email):
        user = User.objects.create_user(
            username=username,
            email=email,
            password="password",
        )
        user.is_user = True
        user.is_site = False
        user.save()

        curators_group, created = Group.objects.get_or_create(name="Curators")
        curators_group.user_set.add(user)
        return user

    @classmethod
    @responses.activate
    def setUpTestData(cls):
        super().setUpTestData()

        cls._create_user("horst", "horst@horst.de")
        cls._create_user("brokeragent", "brokeragent@gfbio.org")

        submission = _create_submission_via_serializer(username="horst")

        submission.brokerobject_set.create(type="study", user=submission.user, data={"data": True})
        studies = submission.brokerobject_set.filter(type="study")
        studies.first().persistentidentifier_set.create(
            archive="ENA", pid_type="PRJ", pid="PRJEB0815", status="PRIVATE"
        )

        AdditionalReference.objects.create(
            submission=submission,
            type=GFBIO_HELPDESK_TICKET,
            primary=True,
            reference_key="SAND-007",
        )

        cls.base_url = reverse("brokerage:submissions_jira_update")
        cls.url = "{}{}".format(
            cls.base_url,
            "?user_id=maweber%40mpi-bremen.de&user_key=maweber%40mpi-bremen.de",
        )

    @classmethod
    def tearDownClass(cls):
        Submission.objects.first().additionalreference_set.all().delete()
        super(TestJiraIssueUpdateView, cls).tearDownClass()

    def _jira_payload(self, submission, embargo_date=None, changelog=None):
        if embargo_date is None:
            embargo_date = arrow.now().shift(years=1)
        if changelog is None:
            changelog = self.embargo_changelog

        return {
            "user": {"emailAddress": "horst@horst.de"},
            "issue": {
                "key": "SAND-007",
                "fields": {
                    "customfield_10200": embargo_date.for_json(),
                    "customfield_10303": "{}".format(submission.broker_submission_id),
                    "reporter": {
                        "name": "repo123_loginame",
                        "emailAddress": "repo@repo.de",
                    },
                },
            },
            "changelog": changelog,
        }

    @staticmethod
    def _delete_primary_accessions(submission):
        for broker_object in submission.brokerobject_set.filter(type="study"):
            broker_object.persistentidentifier_set.filter(archive="ENA", pid_type="PRJ").delete()

    def test_jira_invalid_request_data(self):
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(self.url, "{foo}", content_type="application/json")
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertEqual(0, len(RequestLog.objects.all()))

    def test_jira_endpoint_status_400(self):
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(self.url, {"foo", "bar"}, content_type="application/json")
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertEqual(0, len(RequestLog.objects.all()))

    def test_jira_endpoint_status_201(self):
        submission = Submission.objects.first()
        one_year = arrow.now().shift(years=1)
        self.assertEqual(RequestLog.objects.last(), None)
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": one_year.for_json(),
                        "customfield_10303": "{0}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "repo123_loginame",
                            "emailAddress": "repo@repo.de",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )

        self.assertEqual(status.HTTP_201_CREATED, response.status_code)
        self.assertEqual(1, len(RequestLog.objects.all()))

    def test_jira_brokeragent_error(self):
        submission = Submission.objects.first()
        one_year = arrow.now().shift(years=1)
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "brokeragent@gfbio.org"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": one_year.for_json(),
                        "customfield_10303": "{0}".format(submission.broker_submission_id),
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )

        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertEqual(1, len(RequestLog.objects.all()))

    def test_successful_embargo_update(self):
        submission = Submission.objects.first()
        six_months = arrow.now().shift(months=6)
        submission.embargo = six_months.date()
        submission.save()
        self.assertEqual(six_months.date(), submission.embargo)

        one_year = arrow.now().shift(years=1)
        post_data = {
            "user": {"emailAddress": "horst@horst.de"},
            "issue": {
                "key": "SAND-007",
                "fields": {
                    "customfield_10200": one_year.for_json(),
                    "customfield_10303": "{0}".format(submission.broker_submission_id),
                    "reporter": {
                        "name": "repo123_loginame",
                        "emailAddress": "repo@repo.de",
                    },
                },
            },
            "changelog": self.embargo_changelog,
        }
        self.client.post(self.url, post_data, format="json")

        submission = Submission.objects.first()
        self.assertEqual(one_year.date(), submission.embargo)

        # change status to SUPPRESSED
        study = submission.brokerobject_set.filter(type="study").first().persistentidentifier_set.first()
        study.status = "SUPPRESSED"
        study.save()
        submission.embargo = six_months.date()
        submission.save()
        self.assertEqual(six_months.date(), submission.embargo)

        self.client.post(self.url, post_data, format="json")

        submission = Submission.objects.first()
        self.assertEqual(one_year.date(), submission.embargo)

    @skip("request to real server")
    def test_real_call_to_development_server(self):
        # one_year = arrow.now().shift(years=1)
        # allowany:
        #   400: b'{"issue":["\'user\': user is not in curators group"]}'
        # --> add to curators group
        #   FIXME: filter for 'Curators' in serializer
        # 500: --> add persistent identifier to BO study
        #   FIXME: tests !
        # add url params user_id and user_key
        # NOW THIS BELOW WORKS
        post_data = {
            "user": {"emailAddress": "marcw@nord-com.net"},
            "issue": {
                "key": "SAND-1797",
                "fields": {
                    "customfield_10200": "2021-09-11T12:47:04.964721+01:00",
                    # one_year.for_json(),
                    "customfield_10303": "a260377d-8509-4bdc-b0bd-b859460d064d",
                },
            },
            "changelog": self.embargo_changelog,
        }

        requests.post(
            url="https://c103-171.cloud.gwdg.de/api/submissions/jira/update/"
            "?user_id=marcw@nord-com.net&user_key=marcw@nord-com.net",
            # WORKs WITHOUT AUTH
            # auth=('marc', ''),
            headers={"Content-Type": "application/json"},
            json=post_data,
        )

    def test_wrong_status_embargo_update(self):
        submission = Submission.objects.first()
        six_months = arrow.now().shift(months=6)
        submission.embargo = six_months.date()
        submission.save()
        self.assertEqual(six_months.date(), submission.embargo)
        # change status to SUPPRESSED
        study = submission.brokerobject_set.filter(type="study").first().persistentidentifier_set.first()
        study.status = "PUBLIC"
        study.save()
        self.assertEqual("PUBLIC", study.status)

        one_year = arrow.now().shift(years=1)
        post_data = {
            "user": {"emailAddress": "horst@horst.de"},
            "issue": {
                "key": "SAND-007",
                "fields": {
                    "customfield_10200": one_year.for_json(),
                    "customfield_10303": "{0}".format(submission.broker_submission_id),
                },
            },
            "changelog": self.embargo_changelog,
        }
        self.client.post(self.url, post_data, format="json")

        submission = Submission.objects.first()
        self.assertNotEqual(one_year.date(), submission.embargo)

    def test_brokeragent_get_paramter(self):
        submission = Submission.objects.first()
        six_months = arrow.now().shift(months=6)
        submission.embargo = six_months.date()
        submission.save()
        url = "{}{}".format(
            self.base_url,
            "?user_id=brokeragent%40mpi-bremen.de&user_key=maweber%40mpi-bremen.de",
        )

        one_year = arrow.now().shift(years=1)
        response = self.client.post(
            url,
            {
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": one_year.for_json(),
                        "customfield_10303": "{0}".format(submission.broker_submission_id),
                    },
                }
            },
            format="json",
        )
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertEqual(1, len(RequestLog.objects.all()))

    def test_jirauser_get_parameter(self):
        submission = Submission.objects.first()
        six_months = arrow.now().shift(months=6)
        submission.embargo = six_months.date()
        submission.save()

        self.assertNotIn("brokeragent", self.url)
        one_year = arrow.now().shift(years=1)
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": one_year.for_json(),
                        "customfield_10303": "{0}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "repo123_loginame",
                            "emailAddress": "repo@repo.de",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )
        self.assertEqual(status.HTTP_201_CREATED, response.status_code)
        self.assertEqual(1, len(RequestLog.objects.all()))

    def test_real_world_request(self):
        submission = Submission.objects.first()
        six_months = arrow.now().shift(months=6).date()
        submission.embargo = six_months
        submission.save()

        hook_content = _get_jira_hook_request_data()
        payload = json.loads(hook_content)
        payload["user"]["emailAddress"] = "horst@horst.de"
        payload["issue"]["key"] = "SAND-007"
        payload["issue"]["fields"]["customfield_10200"] = arrow.now().shift(years=1).for_json()
        payload["issue"]["fields"]["customfield_10303"] = "{}".format(submission.broker_submission_id)

        response = self.client.post(self.url, payload, format="json")
        print(response.content)
        self.assertEqual(status.HTTP_201_CREATED, response.status_code)
        self.assertEqual(status.HTTP_201_CREATED, RequestLog.objects.first().response_status)
        submission.refresh_from_db()
        self.assertEqual(six_months, submission.embargo)

    def test_real_world_request_no_changelog(self):
        submission = Submission.objects.first()
        six_months = arrow.now().shift(months=6).date()
        submission.embargo = six_months
        submission.save()

        hook_content = _get_jira_hook_request_data(no_changelog=True)
        payload = json.loads(hook_content)
        payload["user"]["emailAddress"] = "horst@horst.de"
        payload["issue"]["key"] = "SAND-007"
        payload["issue"]["fields"]["customfield_10200"] = arrow.now().shift(years=1).for_json()
        payload["issue"]["fields"]["customfield_10303"] = "{}".format(submission.broker_submission_id)

        response = self.client.post(self.url, payload, format="json")
        self.assertEqual(status.HTTP_201_CREATED, response.status_code)
        self.assertEqual(status.HTTP_201_CREATED, RequestLog.objects.first().response_status)
        submission.refresh_from_db()
        self.assertEqual(six_months, submission.embargo)

    def test_irrelevant_changelog_skips_embargo_validation_and_warnings(self):
        submission = Submission.objects.first()
        original_embargo = arrow.now().shift(months=6).date()
        submission.embargo = original_embargo
        submission.save()

        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": "2020-04-09T00:00:00+00:00",
                        "customfield_10303": "{}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "repo123_loginame",
                            "emailAddress": "repo@repo.de",
                        },
                    },
                },
                "changelog": {"items": [{"field": "description"}]},
            },
            format="json",
        )

        self.assertEqual(status.HTTP_201_CREATED, response.status_code)
        self.assertEqual(len(mail.outbox), 0)
        submission.refresh_from_db()
        self.assertEqual(original_embargo, submission.embargo)

    def test_ena_embargo_changelog_missing_primary_accession_returns_400(self):
        submission = Submission.objects.first()
        submission.target = ENA
        submission.save()
        self._delete_primary_accessions(submission)

        response = self.client.post(
            self.url,
            self._jira_payload(submission),
            format="json",
        )

        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertIn(b"submission without a primary accession", response.content)

    def test_irrelevant_changelog_missing_primary_accession_does_not_warn(self):
        submission = Submission.objects.first()
        self._delete_primary_accessions(submission)

        response = self.client.post(
            self.url,
            self._jira_payload(submission, changelog={"items": [{"field": "description"}]}),
            format="json",
        )

        self.assertEqual(status.HTTP_201_CREATED, response.status_code)
        self.assertNotIn(b"submission without a primary accession", response.content)
        self.assertEqual(len(mail.outbox), 0)

    def test_non_ena_embargo_changelog_missing_primary_accession_does_not_warn(self):
        submission = Submission.objects.first()
        submission.target = GENERIC
        submission.save()
        self._delete_primary_accessions(submission)

        response = self.client.post(
            self.url,
            self._jira_payload(submission),
            format="json",
        )

        self.assertEqual(status.HTTP_201_CREATED, response.status_code)
        self.assertNotIn(b"submission without a primary accession", response.content)
        self.assertEqual(len(mail.outbox), 0)

    def test_no_issue_in_request(self):
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(self.url, {"a": True}, format="json")
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertEqual(status.HTTP_400_BAD_REQUEST, RequestLog.objects.first().response_status)

    def test_error_in_issue(self):
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {"key": "SAND-007"},
                "changelog": self.embargo_changelog,
            },
            format="json",
        )

        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertIn(b"fields", response.content)
        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertEqual(status.HTTP_400_BAD_REQUEST, RequestLog.objects.first().response_status)

    def test_missing_fields(self):
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {"key": "SAND-007", "fields": {}},
                "changelog": self.embargo_changelog,
            },
            format="json",
        )
        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertIn(b"'customfield_10200' is a required property", response.content)
        self.assertIn(b"'customfield_10303' is a required property", response.content)
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertEqual(status.HTTP_400_BAD_REQUEST, RequestLog.objects.first().response_status)

    def test_errors_in_field(self):
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": "",
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )
        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertIn(b"'customfield_10303' is a required property", response.content)
        self.assertIn(b"customfield_10200 : '' is too short", response.content)
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertEqual(status.HTTP_400_BAD_REQUEST, RequestLog.objects.first().response_status)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("horst@horst.de", mail.outbox[0].to)
        self.assertEqual(
            "{0}Submission update via jira hook failed".format(settings.EMAIL_SUBJECT_PREFIX),
            mail.outbox[0].subject,
        )
        self.assertEqual(
            str(mail.outbox[0].body.strip()),
            "Data provided by Jira hook is not valid.\n{'issue': [\"customfield_10200 : '' is too short\", "
            "\"fields : 'customfield_10303' is a required property\", \"fields : 'reporter' is a required property\"]}",
        )

    def test_broker_submission_id_field_error(self):
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": "2022-03-01",
                        "customfield_10303": "",
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )
        self.assertEqual(1, len(RequestLog.objects.all()))

        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertIn(b"customfield_10303 : '' does not match", response.content)
        self.assertEqual(status.HTTP_400_BAD_REQUEST, RequestLog.objects.first().response_status)

    def test_date_format_check(self):
        submission = Submission.objects.first()
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": "2021-xxx-09",
                        "customfield_10303": "{}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "repo123_loginame",
                            "emailAddress": "repo@repo.de",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )

        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)

        self.assertIn(b"'customfield_10200': Could not match input", response.content)

        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertEqual(status.HTTP_400_BAD_REQUEST, RequestLog.objects.first().response_status)

    def test_timestamp_date(self):
        submission = Submission.objects.first()
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": arrow.now().shift(years=1).for_json(),
                        "customfield_10303": "{}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "repo123_loginame",
                            "emailAddress": "repo@repo.de",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )
        self.assertEqual(status.HTTP_201_CREATED, response.status_code)
        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertEqual(status.HTTP_201_CREATED, RequestLog.objects.first().response_status)

    def test_jira_reporter_gfbio_unknown(self):
        submission = Submission.objects.first()
        self.assertEqual(0, len(RequestLog.objects.all()))
        # number of all users at the start:
        users_in_db = len(User.objects.all())

        self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": arrow.now().shift(years=1).for_json(),
                        "customfield_10303": "{}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "repo123_loginame",
                            "emailAddress": "repo@repo.de",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )

        self.assertEqual(users_in_db + 1, len(User.objects.all()))
        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertEqual(status.HTTP_201_CREATED, RequestLog.objects.first().response_status)
        submission = Submission.objects.first()
        self.assertEqual(submission.user.username, "repo123_loginame")
        self.assertEqual(submission.user.email, "repo@repo.de")

    def test_jira_reporter_gfbio_known(self):
        submission = Submission.objects.first()
        # submission.user.email at the start:
        user_mail = submission.user.email
        self.assertEqual(0, len(RequestLog.objects.all()))
        # number of all users at the start:
        users_in_db = len(User.objects.all())

        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": arrow.now().shift(years=1).for_json(),
                        "customfield_10303": "{}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "brokeragent",
                            "emailAddress": "brokeragent@gfbio.org",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )

        pprint(response.content)

        self.assertEqual(users_in_db, len(User.objects.all()))
        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertEqual(status.HTTP_201_CREATED, RequestLog.objects.first().response_status)
        submission = Submission.objects.first()
        self.assertNotEqual(submission.user.email, user_mail)
        self.assertEqual(submission.user.email, "brokeragent@gfbio.org")

    def test_jira_reporter_gfbio_same(self):
        submission = Submission.objects.first()
        # submission.user.email at the start:
        user_mail = submission.user.email
        self.assertEqual(0, len(RequestLog.objects.all()))
        # number of all users at the start:
        users_in_db = len(User.objects.all())

        self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": arrow.now().shift(years=1).for_json(),
                        "customfield_10303": "{}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "horst",
                            "emailAddress": "horst@horst.de",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )

        self.assertEqual(users_in_db, len(User.objects.all()))
        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertEqual(status.HTTP_201_CREATED, RequestLog.objects.first().response_status)
        submission = Submission.objects.first()
        self.assertEqual(submission.user.email, user_mail)

    def test_jira_reporter_gfbio_mail_empty(self):
        submission = Submission.objects.first()
        self.assertEqual(0, len(RequestLog.objects.all()))
        # number of all users at the start:
        users_in_db = len(User.objects.all())

        self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": arrow.now().shift(years=1).for_json(),
                        "customfield_10303": "{}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "repo123_loginame",
                            "emailAddress": "",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )

        self.assertEqual(users_in_db, len(User.objects.all()))
        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertEqual(status.HTTP_400_BAD_REQUEST, RequestLog.objects.first().response_status)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("horst@horst.de", mail.outbox[0].to)
        self.assertEqual(
            "{0}WARNING: no submission user change, reporter's Jira emailAddress is empty!".format(
                settings.EMAIL_SUBJECT_PREFIX
            ),
            mail.outbox[0].subject,
        )
        self.assertEqual(
            str(mail.outbox[0].body.strip()),
            "WARNING: JIRA hook requested an user update, but reporter's Jira emailAddress is empty!\n"
            "Submission ID: {0}\n"
            "Issue Key: SAND-007".format(submission.broker_submission_id),
        )

    def test_date_in_the_past(self):
        submission = Submission.objects.first()
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": "2020-04-09T00:00:00+00:00",
                        "customfield_10303": "{}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "repo123_loginame",
                            "emailAddress": "repo@repo.de",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertIn(b"'customfield_10200': embargo date in the past", response.content)

        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertEqual(status.HTTP_400_BAD_REQUEST, RequestLog.objects.first().response_status)

    @patch(
        "gfbio_submissions.brokerage.tasks.jira_tasks.notify_user_embargo_changed."
        "notify_user_embargo_changed_task.apply_async"
    )
    def test_date_tomorrow(self, notify_apply_async_mock):
        submission = Submission.objects.first()
        embargo_tomorrow = arrow.now().shift(days=1).format("YYYY-MM-DD")
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": embargo_tomorrow,
                        "customfield_10303": "{}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "repo123_loginame",
                            "emailAddress": "repo@repo.de",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )
        self.assertEqual(status.HTTP_201_CREATED, response.status_code)
        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertEqual(status.HTTP_201_CREATED, RequestLog.objects.first().response_status)
        notify_apply_async_mock.assert_called_once_with(kwargs={"submission_id": submission.pk}, countdown=2 * SUBMISSION_DELAY)

    @patch("gfbio_submissions.brokerage.tasks.process_tasks.update_ena_embargo." "update_ena_embargo_task.apply_async")
    @patch(
        "gfbio_submissions.brokerage.tasks.jira_tasks.notify_user_embargo_changed."
        "notify_user_embargo_changed_task.apply_async"
    )
    def test_embargo_changelog_updates_submission_and_starts_ena_update(
        self, notify_apply_async_mock, apply_async_mock
    ):
        submission = Submission.objects.first()
        new_embargo = arrow.now().shift(days=14)

        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": new_embargo.for_json(),
                        "customfield_10303": "{}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "repo123_loginame",
                            "emailAddress": "repo@repo.de",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )

        self.assertEqual(status.HTTP_201_CREATED, response.status_code)
        submission.refresh_from_db()
        self.assertEqual(new_embargo.date(), submission.embargo)
        apply_async_mock.assert_called_once_with(kwargs={"submission_id": submission.pk}, countdown=SUBMISSION_DELAY)
        notify_apply_async_mock.assert_called_once_with(kwargs={"submission_id": submission.pk}, countdown=2 * SUBMISSION_DELAY)

    @patch("gfbio_submissions.brokerage.tasks.process_tasks.update_ena_embargo." "update_ena_embargo_task.apply_async")
    @patch(
        "gfbio_submissions.brokerage.tasks.jira_tasks.notify_user_embargo_changed."
        "notify_user_embargo_changed_task.apply_async"
    )
    def test_ena_pangaea_near_embargo_changelog_notifies_submitter(
        self, notify_apply_async_mock, update_apply_async_mock
    ):
        submission = Submission.objects.first()
        submission.target = ENA_PANGAEA
        submission.save()
        new_embargo = arrow.now().shift(days=14)

        response = self.client.post(
            self.url,
            self._jira_payload(submission, embargo_date=new_embargo),
            format="json",
        )

        self.assertEqual(status.HTTP_201_CREATED, response.status_code)
        update_apply_async_mock.assert_called_once_with(kwargs={"submission_id": submission.pk}, countdown=SUBMISSION_DELAY)
        notify_apply_async_mock.assert_called_once_with(kwargs={"submission_id": submission.pk}, countdown=2 * SUBMISSION_DELAY)

    @patch("gfbio_submissions.brokerage.tasks.process_tasks.update_ena_embargo." "update_ena_embargo_task.apply_async")
    @patch(
        "gfbio_submissions.brokerage.tasks.jira_tasks.notify_user_embargo_changed."
        "notify_user_embargo_changed_task.apply_async"
    )
    def test_ena_embargo_changelog_after_fourteen_days_does_not_notify_submitter(
        self, notify_apply_async_mock, update_apply_async_mock
    ):
        submission = Submission.objects.first()
        new_embargo = arrow.now().shift(days=15)

        response = self.client.post(
            self.url,
            self._jira_payload(submission, embargo_date=new_embargo),
            format="json",
        )

        self.assertEqual(status.HTTP_201_CREATED, response.status_code)
        update_apply_async_mock.assert_called_once_with(kwargs={"submission_id": submission.pk}, countdown=SUBMISSION_DELAY)
        notify_apply_async_mock.assert_not_called()

    @patch("gfbio_submissions.brokerage.tasks.process_tasks.update_ena_embargo." "update_ena_embargo_task.apply_async")
    @patch(
        "gfbio_submissions.brokerage.tasks.jira_tasks.notify_user_embargo_changed."
        "notify_user_embargo_changed_task.apply_async"
    )
    def test_non_ena_near_embargo_changelog_does_not_notify_submitter(
        self, notify_apply_async_mock, update_apply_async_mock
    ):
        submission = Submission.objects.first()
        submission.target = GENERIC
        submission.save()
        new_embargo = arrow.now().shift(days=14)

        response = self.client.post(
            self.url,
            self._jira_payload(submission, embargo_date=new_embargo),
            format="json",
        )

        self.assertEqual(status.HTTP_201_CREATED, response.status_code)
        update_apply_async_mock.assert_called_once_with(kwargs={"submission_id": submission.pk}, countdown=SUBMISSION_DELAY)
        notify_apply_async_mock.assert_not_called()

    @patch("gfbio_submissions.brokerage.tasks.process_tasks.update_ena_embargo." "update_ena_embargo_task.apply_async")
    @patch(
        "gfbio_submissions.brokerage.tasks.jira_tasks.notify_user_embargo_changed."
        "notify_user_embargo_changed_task.apply_async"
    )
    def test_near_embargo_without_embargo_changelog_does_not_notify_submitter(
        self, notify_apply_async_mock, update_apply_async_mock
    ):
        submission = Submission.objects.first()
        new_embargo = arrow.now().shift(days=14)

        response = self.client.post(
            self.url,
            self._jira_payload(
                submission,
                embargo_date=new_embargo,
                changelog={"items": [{"field": "description"}]},
            ),
            format="json",
        )

        self.assertEqual(status.HTTP_201_CREATED, response.status_code)
        update_apply_async_mock.assert_not_called()
        notify_apply_async_mock.assert_not_called()

    def test_date_in_the_far_future(self):
        submission = Submission.objects.first()
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": "2049-04-09T00:00:00+00:00",
                        "customfield_10303": "{}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "repo123_loginame",
                            "emailAddress": "repo@repo.de",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertIn(b"'customfield_10200': embargo date too far in the future", response.content)

        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertEqual(status.HTTP_400_BAD_REQUEST, RequestLog.objects.first().response_status)

    def test_embargo_today(self):
        submission = Submission.objects.first()
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": arrow.now().for_json(),
                        "customfield_10303": "{}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "repo123_loginame",
                            "emailAddress": "repo@repo.de",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertIn(b"'customfield_10200': embargo date in the past", response.content)

        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertEqual(status.HTTP_400_BAD_REQUEST, RequestLog.objects.first().response_status)

    @patch(
        "gfbio_submissions.brokerage.tasks.jira_tasks.notify_user_embargo_changed."
        "notify_user_embargo_changed_task.apply_async"
    )
    def test_embargo_is_identical(self, notify_apply_async_mock):
        submission = Submission.objects.first()
        embargo_date = arrow.now().shift(days=13).format("YYYY-MM-DD")
        embargo_date_hour_offset = arrow.now().shift(days=14).format("YYYY-MM-DD")
        submission.embargo = embargo_date
        submission.save()
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": embargo_date_hour_offset,
                        "customfield_10303": "{}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "repo123_loginame",
                            "emailAddress": "repo@repo.de",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )
        self.assertEqual(status.HTTP_201_CREATED, response.status_code)
        self.assertNotIn(b"'customfield_10200': no changes detected", response.content)
        notify_apply_async_mock.assert_called_once_with(kwargs={"submission_id": submission.pk}, countdown=2 * SUBMISSION_DELAY)

    def test_missing_issue_reference(self):
        submission = Submission.objects.first()
        submission.additionalreference_set.all().delete()
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": arrow.now().shift(years=1).for_json(),
                        "customfield_10303": "{}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "repo123_loginame",
                            "emailAddress": "repo@repo.de",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertIn(b"no related issue with key", response.content)
        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertEqual(status.HTTP_400_BAD_REQUEST, RequestLog.objects.first().response_status)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("horst@horst.de", mail.outbox[0].to)
        self.assertEqual(
            "{0}WARNING: submission embargo date, issue not found".format(settings.EMAIL_SUBJECT_PREFIX),
            mail.outbox[0].subject,
        )
        self.assertEqual(
            str(mail.outbox[0].body.strip()),
            "WARNING: JIRA hook requested an Embargo Date update, "
            "but issue could not be found for the submission\n"
            "Submission ID: {0}\n"
            "Issue Key: SAND-007".format(submission.broker_submission_id),
        )

    def test_missing_user_reference(self):
        submission = Submission.objects.first()
        submission.additionalreference_set.all().delete()
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(
            self.url,
            {
                "issue": {
                    "key": "SAND-007",
                    "issue": {
                        "key": "SAND-007",
                        "fields": {
                            "customfield_10200": arrow.now().for_json(),
                            "customfield_10303": "{}".format(submission.broker_submission_id),
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertIn(b'{"user":["This field is required."]}', response.content)
        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertEqual(status.HTTP_400_BAD_REQUEST, RequestLog.objects.first().response_status)

    def test_invalid_submission(self):
        submission = Submission.objects.first()
        submission.additionalreference_set.all().delete()
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": arrow.now().shift(years=1).for_json(),
                        "customfield_10303": "a49a1008-866b-4ada-a60d-38cd21273475",
                        "reporter": {
                            "name": "repo123_loginame",
                            "emailAddress": "repo@repo.de",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertIn(b"Submission matching query does not exist", response.content)
        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertEqual(status.HTTP_400_BAD_REQUEST, RequestLog.objects.first().response_status)

    def test_invalid_ena_status(self):
        submission = Submission.objects.first()
        submission.brokerobject_set.all().delete()
        submission.brokerobject_set.create(type="study", user=submission.user, data={"data": True})
        studies = submission.brokerobject_set.filter(type="study")
        studies.first().persistentidentifier_set.create(
            archive="ENA", pid_type="PRJ", pid="PRJEB0815", status="NOT-PRIVATE"
        )
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": arrow.now().shift(years=1).for_json(),
                        "customfield_10303": "{0}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "repo123_loginame",
                            "emailAddress": "repo@repo.de",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)

        self.assertIn(b"status prevents update of submission", response.content)
        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertEqual(status.HTTP_400_BAD_REQUEST, RequestLog.objects.first().response_status)

    def test_no_persistent_identifier_to_check_status(self):
        submission = Submission.objects.first()
        bos = submission.brokerobject_set.all()
        for b in bos:
            b.persistentidentifier_set.all().delete()
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "horst@horst.de"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": arrow.now().shift(years=1).for_json(),
                        "customfield_10303": "{0}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "repo123_loginame",
                            "emailAddress": "repo@repo.de",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertIn(b"submission without a primary accession", response.content)
        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertEqual(status.HTTP_400_BAD_REQUEST, RequestLog.objects.first().response_status)

    def test_not_curator(self):
        submission = Submission.objects.first()
        self.assertEqual(0, len(RequestLog.objects.all()))
        response = self.client.post(
            self.url,
            {
                "user": {"emailAddress": "test@test.com"},
                "issue": {
                    "key": "SAND-007",
                    "fields": {
                        "customfield_10200": arrow.now().shift(years=1).for_json(),
                        "customfield_10303": "{}".format(submission.broker_submission_id),
                        "reporter": {
                            "name": "repo123_loginame",
                            "emailAddress": "repo@repo.de",
                        },
                    },
                },
                "changelog": self.embargo_changelog,
            },
            format="json",
        )
        self.assertEqual(status.HTTP_400_BAD_REQUEST, response.status_code)
        self.assertIn(b'{"issue":["\'user\': user is not in curators group"]}', response.content)

        self.assertEqual(1, len(RequestLog.objects.all()))
        self.assertEqual(status.HTTP_400_BAD_REQUEST, RequestLog.objects.first().response_status)

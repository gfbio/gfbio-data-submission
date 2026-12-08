import json

from django.test import Client, TestCase
from django.urls import reverse

from unittest.mock import PropertyMock, patch
from gfbio_submissions.brokerage.models.submission import Submission
from gfbio_submissions.brokerage.models.submission_cloud_upload import SubmissionCloudUpload
from gfbio_submissions.users.models import User

from dt_upload.models import FileUploadRequest, MultiPartUpload

class FileValidationReportViewTestCase(TestCase):
    def setUp(self):
        self.test_user = User.objects.create_user(username="testuser")

        self.client = Client()

    def _create_cloud_upload(self, submission, filename, meta=False, fur_status="COMPLETED", scu_status=SubmissionCloudUpload.STATUS_UPLOADED_WITH_CHECKED_CHECKSUM):
        fur = FileUploadRequest.objects.create(
            original_filename=filename,
            file_key=f"{filename}-key",
            file_type="fastq" if not meta else "csv",
            user=submission.user,
        )
        MultiPartUpload.objects.create(
            file_upload_request=fur
        )
        fur.status = fur_status
        fur.save()
        scu = SubmissionCloudUpload.objects.create(
            submission=submission,
            attach_to_ticket=False,
            meta_data=meta,
            file_upload=fur,
            status=scu_status,
        )
        return scu
    
    @patch(
        "gfbio_submissions.brokerage.views.file_validation_report_view.get_referenced_files_from_metadata_file"
    )
    def test_get_file_validation_report_working(self, mock_parse):
        submission = Submission.objects.create(user=self.test_user)
        submission.save()
        meta_upload = self._create_cloud_upload(submission, "meta.csv", meta=True)
        meta_upload.file_upload.uploaded_file.name = "meta.csv"
        meta_upload.save()

        fastq_upload_valid_chksm = self._create_cloud_upload(submission, "forward_1.fastq.gz")
        fastq_upload_valid_chksm.save()
        
        mock_parse.return_value = ["forward_1.fastq.gz"]
        
        self.client.force_login(user=self.test_user)
        url = reverse(
            "brokerage:file_validation_report",
            kwargs={"broker_submission_id": str(submission.broker_submission_id)},
        )
        with patch(
            "django.db.models.fields.files.FieldFile.url",
            new_callable=PropertyMock,
            return_value="http://example.test/meta.csv",
        ):
            response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/json')
        content = json.loads(response.content)
        self.assertEqual("SUCCESS", content["status"])
        self.assertEqual(1, content["success_count"])
        self.assertEqual(0, content["error_count"])
        self.assertEqual(0, content["warning_count"])
        self.assertIn("1 files were referenced, 1 were provided correctly.", content["message"])

    @patch(
        "gfbio_submissions.brokerage.views.file_validation_report_view.get_referenced_files_from_metadata_file"
    )
    def test_get_file_validation_report_no_fastqs(self, mock_parse):
        submission = Submission.objects.create(user=self.test_user)
        submission.save()
        meta_upload = self._create_cloud_upload(submission, "meta.csv", meta=True)
        meta_upload.file_upload.uploaded_file.name = "meta.csv"
        meta_upload.save()

        mock_parse.return_value = []
        
        self.client.force_login(user=self.test_user)
        url = reverse(
            "brokerage:file_validation_report",
            kwargs={"broker_submission_id": str(submission.broker_submission_id)},
        )
        with patch(
            "django.db.models.fields.files.FieldFile.url",
            new_callable=PropertyMock,
            return_value="http://example.test/meta.csv",
        ):
            response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/json')
        content = json.loads(response.content)
        self.assertEqual("SUCCESS", content["status"])
        self.assertEqual(0, content["success_count"])
        self.assertEqual(0, content["error_count"])
        self.assertEqual(0, content["warning_count"])
        self.assertIn("0 files were referenced, 0 were provided correctly.", content["message"])
        
    @patch(
        "gfbio_submissions.brokerage.views.file_validation_report_view.get_referenced_files_from_metadata_file"
    )
    def test_get_file_validation_report_broken(self, mock_parse):
        submission = Submission.objects.create(user=self.test_user)
        submission.save()
        meta_upload = self._create_cloud_upload(submission, "meta.csv", meta=True)
        meta_upload.file_upload.uploaded_file.name = "meta.csv"
        meta_upload.save()

        extra_upload = self._create_cloud_upload(submission, "meta2.csv")
        extra_upload.save()
        
        file_upload_bad_chksm = self._create_cloud_upload(submission, "forward_1.fastq.gz", scu_status=SubmissionCloudUpload.STATUS_UPLOADED_WITH_BAD_CHECKSUM)
        file_upload_bad_chksm.save()

        file_upload_upload_failed = self._create_cloud_upload(submission, "forward_3.fastq.gz", fur_status="FAILED", scu_status=SubmissionCloudUpload.STATUS_UPLOADED)
        file_upload_upload_failed.save()
        
        file_upload_not_checked_yet = self._create_cloud_upload(submission, "forward_2.fastq.gz", scu_status=SubmissionCloudUpload.STATUS_UPLOADED)
        file_upload_not_checked_yet.save()
        
        file_upload_upload_deleted = self._create_cloud_upload(submission, "deleted_file.fastq.gz", scu_status=SubmissionCloudUpload.STATUS_DELETED)
        file_upload_upload_deleted.save()
        
        mock_parse.return_value = ["forward_1.fastq.gz", "forward_2.fastq.gz", "forward_3.fastq.gz", "missing_file.fastq.gz"]

        self.client.force_login(user=self.test_user)
        url = reverse(
            "brokerage:file_validation_report",
            kwargs={"broker_submission_id": str(submission.broker_submission_id)},
        )
        
        with patch(
            "django.db.models.fields.files.FieldFile.url",
            new_callable=PropertyMock,
            return_value="http://example.test/meta.csv",
        ):
            response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/json')
        content = json.loads(response.content)
        self.assertEqual("ERROR", content["status"])
        self.assertEqual(4, content["total_referenced"])
        self.assertEqual(2, content["total_uploaded"])
        self.assertEqual(0, content["success_count"])
        self.assertEqual(3, content["error_count"])
        self.assertEqual(2, content["warning_count"])
        self.assertEqual(1, content["info_count"])
        self.assertEqual(2, len(content["missing"]))
        self.assertEqual(2, len(content["found"]))
        self.assertIn("After upload to us the checksum-check wasn't executed:", content["found_with_problems"])
        self.assertEqual(1, len(content["found_with_problems"]["After upload to us the checksum-check wasn't executed:"]))
        self.assertIn("There are extra files uploaded, that are not referenced in the meta CSV.", content["message"])
        self.assertIn("Some files are still missing. Please upload them to get a full report.", content["message"])
        self.assertIn("Some files were not are in bad states. Please check on them before continuing.", content["message"])
        self.assertIn("Some files were not uploaded correctly. Please reupload them before continuing.", content["message"])

    def test_get_file_validation_report_no_metadata(self):
        submission = Submission.objects.create(user=self.test_user)
        submission.save()

        self.client.force_login(user=self.test_user)
        url = reverse(
            "brokerage:file_validation_report",
            kwargs={"broker_submission_id": str(submission.broker_submission_id)},
        )
        response = self.client.get(url)

        self.assertEqual(404, response.status_code)
        content = json.loads(response.content)
        self.assertIn("Metadata CSV not found", content["error"])

    def test_get_file_validation_report_no_permission(self):
        submission = Submission.objects.create(user=self.test_user)
        submission.save()
        self.client.force_login(user=User.objects.create_user(username="otheruser"))
        url = reverse(
            "brokerage:file_validation_report",
            kwargs={"broker_submission_id": str(submission.broker_submission_id)},
        )
        response = self.client.get(url)
        self.assertEqual(response.status_code, 403)

    def test_get_file_validation_report_not_found(self):
        self.client.force_login(user=self.test_user)
        url = reverse(
            "brokerage:file_validation_report",
            kwargs={"broker_submission_id": "00000000-0000-0000-0000-000000000000"},
        )
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)
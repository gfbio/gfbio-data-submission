from django.http import JsonResponse
from django.http import HttpResponse
from rest_framework.views import APIView
from rest_framework.authentication import SessionAuthentication, TokenAuthentication, BasicAuthentication

from gfbio_submissions.brokerage.models.submission import Submission
from gfbio_submissions.brokerage.models.submission_cloud_upload import SubmissionCloudUpload
from gfbio_submissions.brokerage.utils.upload_report import BAD_STATES, generate_upload_report, get_referenced_files_from_metadata_file


class FileValidationReportView(APIView):
    authentication_classes = (SessionAuthentication, TokenAuthentication, BasicAuthentication)
    
    def get(self, request, broker_submission_id):    
        submission = Submission.objects.filter(broker_submission_id=broker_submission_id).first()
        if not submission:
            return HttpResponse(status=404)
        if submission.user != request.user and not request.user.is_staff and not request.user.is_superuser and not request.user.has_perm("brokerage.curate_submissions"):
            return HttpResponse(status=403, content="You do not have permission to view this submission's file validation report.")

        meta_uploads = SubmissionCloudUpload.objects.filter(submission=submission, meta_data=True).exclude(status=SubmissionCloudUpload.STATUS_DELETED)
        if not meta_uploads.exists():
            return JsonResponse({"error": "Metadata CSV not found"}, status=409)
        if meta_uploads.count() > 1:
            return JsonResponse({"error": "More than one non-deleted metadata CSV found"}, status=409)
        meta_upload = meta_uploads.first()
        
        referenced_files = get_referenced_files_from_metadata_file(meta_upload, submission)
        report = generate_upload_report(submission, meta_upload, referenced_files)

        files_with_problems = {}
        for key, files in report["found_with_problems"].items():
            msg = "Unknown problem, please contact support."
            for k, v in BAD_STATES:
                if key == k:
                    msg = v
                    break
            files_with_problems[msg] = files
        report["found_with_problems"] = files_with_problems

        uploads_in_bad_state = {}
        for key, files in report["uploads_in_bad_state"].items():
            msg = "Unknown problem, please contact support."
            for k, v in BAD_STATES:
                if key == k:
                    msg = v
                    break
            uploads_in_bad_state[msg] = files
        report["uploads_in_bad_state"] = uploads_in_bad_state

        return JsonResponse(report, safe=not isinstance(report, list))

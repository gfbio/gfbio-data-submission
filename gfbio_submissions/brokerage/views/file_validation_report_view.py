from django.contrib.sites import requests
from django.http import JsonResponse
from django.http import HttpResponse
from rest_framework.views import APIView
from rest_framework.authentication import SessionAuthentication, TokenAuthentication, BasicAuthentication

from dt_upload.models import FileUploadRequest

from gfbio_submissions.brokerage.models.submission import Submission
from gfbio_submissions.brokerage.utils.upload_report import BAD_STATES, generate_upload_report, get_meta_upload_for_submission, get_referenced_files_from_metadata_file


class FileValidationReportView(APIView):
    authentication_classes = (SessionAuthentication, TokenAuthentication, BasicAuthentication)
    
    def get(self, request, broker_submission_id):
        submission = Submission.objects.filter(broker_submission_id=broker_submission_id).first()
        if not submission:
            return JsonResponse({"error": "No submission found for this broker_submission_id"}, status=404)
        if submission.user != request.user and not request.user.is_staff and not request.user.is_superuser and not request.user.has_perm("brokerage.curate_submissions"):
            return HttpResponse(status=403, content={"error": "You do not have permission to view this submission's file validation report."})

        meta_upload, error = get_meta_upload_for_submission(submission)
        if error:
            return JsonResponse({"error": error["message"]}, status=error["status"])

        try:
            referenced_files = get_referenced_files_from_metadata_file(meta_upload, submission)
        except requests.exceptions.Timeout:
            return JsonResponse({"error": "Timeout while trying to download the metadata CSV file. Your file might be too large or the server is busy."}, status=504)
        report = generate_upload_report(submission, meta_upload, referenced_files)

        files_with_problems = {}
        for key, files in report["found_with_problems"].items():
            msg = "Unknown problem, please contact support."
            for state in BAD_STATES:
                if key == state["key"]:
                    msg = state["headline"]
                    break
            files_with_problems[msg] = files
        report["found_with_problems"] = files_with_problems

        uploads_in_bad_state = {}
        for key, files in report["uploads_in_bad_state"].items():
            msg = "Unknown problem, please contact support."
            for state in BAD_STATES:
                if key == state["key"]:
                    msg = state["headline"]
                    break
            uploads_in_bad_state[msg] = files
        report["uploads_in_bad_state"] = uploads_in_bad_state

        return JsonResponse(report, safe=not isinstance(report, list))

import tempfile

from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.http import HttpResponse
import requests
from rest_framework.views import APIView
from rest_framework.authentication import SessionAuthentication, TokenAuthentication, BasicAuthentication

from gfbio_submissions.brokerage.models.submission import Submission
from gfbio_submissions.brokerage.models.submission_cloud_upload import SubmissionCloudUpload
from gfbio_submissions.brokerage.tasks.submission_upload_tasks.check_meta_referenced_files_in_cloud_uploads import _normalize_filename, generate_upload_report
from gfbio_submissions.brokerage.utils.csv import parse_molecular_csv_with_encoding_detection




class FileValidationReportView(APIView):
    authentication_classes = (SessionAuthentication, TokenAuthentication, BasicAuthentication)
    
    def get(self, request, broker_submission_id):    
        submission = Submission.objects.filter(broker_submission_id=broker_submission_id).first()
        if not submission:
            return HttpResponse(status=404)
        if submission.user != request.user and not request.user.is_staff and not request.user.is_superuser and not request.user.has_perm("brokerage.curate_submissions"):
            return HttpResponse(status=403, content="You do not have permission to view this submission's checksum validation report.")

        meta_uploads = SubmissionCloudUpload.objects.filter(submission=submission, meta_data=True).exclude(status=SubmissionCloudUpload.STATUS_DELETED)
        if not meta_uploads.exists():
            return JsonResponse({"error": "Metadata CSV not found"}, status=404)
        if meta_uploads.count() > 1:
            return JsonResponse({"error": "More than one non-deleted metadata CSV found"}, status=409)
        meta_upload = meta_uploads.first()
        
        # Download meta CSV to temp file and parse
        with tempfile.NamedTemporaryFile() as tf:
            with requests.get(meta_upload.file_upload.uploaded_file.url, stream=True) as r:
                r.raise_for_status()
                tf.write(r.content)
                tf.flush()
                molecular_requirements = parse_molecular_csv_with_encoding_detection(tf.name, submission)

        # Collect referenced filenames from experiments (forward and reverse)
        referenced_files = []
        for experiment in molecular_requirements.get("experiments", []):
            files = experiment.get("files", {})
            fwd = _normalize_filename(files.get("forward_read_file_name", ""))
            rev = _normalize_filename(files.get("reverse_read_file_name", ""))
            if fwd:
                referenced_files.append(fwd)
            if rev:
                referenced_files.append(rev)
    
        report = generate_upload_report(submission, meta_upload, referenced_files)
        return JsonResponse(report, safe=not isinstance(report, list))

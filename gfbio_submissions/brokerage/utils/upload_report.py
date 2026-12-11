import os
import requests
import tempfile

from collections import Counter
from dt_upload.models import FileUploadRequest

from gfbio_submissions.brokerage.models.submission_cloud_upload import SubmissionCloudUpload
from gfbio_submissions.brokerage.configuration.settings import ENA_POST_TRANSFER_CHECKSUM_ENABLED
from ..utils.csv import parse_molecular_csv_with_encoding_detection

def _normalize_filename(name):
    if name is None:
        return ""
    # normalize by stripping and using only the basename
    return os.path.basename(name.strip())


BAD_STATES = [
    {
        "key": "file_upload_missing",
        "headline": "The Cloud-Upload was created, but no file provided:",
    },
    {
        "key": f"file_upload_state_{FileUploadRequest.PENDING}",
        "headline": "Not completely uploaded by the submitter:",
    },
    {
        "key": f"file_upload_state_{FileUploadRequest.FAILED}",
        "headline": "Ran into errors during upload:",
    },
    {
        "key": f"cloud_upload_state_{SubmissionCloudUpload.STATUS_IS_TRANSFERRED_WITH_BAD_CHECKSUM}",
        "headline": "After transfer to ENA the checksum-check failed:",
    },
    {
        "key": f"cloud_upload_state_{SubmissionCloudUpload.STATUS_IS_TRANSFERRED}",
        "headline": "After transfer to ENA the checksum-check wasn't executed:",
    },
    {
        "key": f"cloud_upload_state_{SubmissionCloudUpload.STATUS_TRANSFER_FAILED}",
        "headline": "Transfer to ENA failed:",
    },
    {
        "key": f"cloud_upload_state_{SubmissionCloudUpload.STATUS_UPLOADED_WITH_BAD_CHECKSUM}",
        "headline": "After upload to us the checksum-check failed:",
    },
    {
        "key": f"cloud_upload_state_{SubmissionCloudUpload.STATUS_UPLOADED}",
        "headline": "After upload to us the checksum-check wasn't executed:",
    },
    {
        "key": f"cloud_upload_state_{SubmissionCloudUpload.STATUS_NEW}",
        "headline": "Not properly processed after upload:",
    },
]

def get_meta_upload_for_submission(submission):
    meta_uploads = SubmissionCloudUpload.objects.filter(submission=submission, meta_data=True).exclude(
        status=SubmissionCloudUpload.STATUS_DELETED
    )
    if meta_uploads.count() == 0:
        return None, {"message": "Metadata CSV not found", "status": 404}
    if meta_uploads.count() > 1:
        return None, {"message": "More than one non-deleted metadata CSV found", "status": 409}
    meta_upload = meta_uploads.first()
    if meta_upload.file_upload is None or meta_upload.file_upload.status != FileUploadRequest.COMPLETED or not meta_upload.file_upload.uploaded_file.url:
        return None, {"message": "Metadata CSV cloud upload has no associated file or url / wasn't uploaded properly", "status": 409}

    return meta_upload, None

def get_referenced_files_from_metadata_file(meta_upload, submission):
    # Download meta CSV to temp file and parse
    with tempfile.NamedTemporaryFile() as tf:
        with requests.get(meta_upload.file_upload.uploaded_file.url, stream=True, timeout=20) as r:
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
    return referenced_files

def generate_upload_report(submission, meta_upload, referenced_files):
    # Detect duplicates in CSV references
    counts = Counter(referenced_files)
    duplicates_in_csv = sorted([name for name, cnt in counts.items() if cnt > 1])

    # Existing cloud-uploaded filenames for this submission (exclude the meta CSV itself)
    fully_uploaded = []
    all_uploads = SubmissionCloudUpload.objects.filter(submission=submission, meta_data=False).exclude(
        status=SubmissionCloudUpload.STATUS_DELETED
    )
    uploads_in_bad_state = {}
    upload_in_bad_state_names = []
    for upload in all_uploads:
        if upload.file_upload and upload.file_upload.original_filename:
            if upload.file_upload.status == FileUploadRequest.COMPLETED:
                normalized_name = _normalize_filename(upload.file_upload.original_filename)
                fully_uploaded.append({"name": normalized_name, "status": upload.status})
            else:
                key = f"file_upload_state_{upload.file_upload.status}"
                file_name = _normalize_filename(upload.file_upload.original_filename)
                if key not in uploads_in_bad_state:
                    uploads_in_bad_state[key] = []
                uploads_in_bad_state[key].append(file_name)
                upload_in_bad_state_names.append(file_name)
        else:
            key = "file_upload_missing"
            file_name = f"Submission-upload {upload.pk}"
            if "file_upload_missing" not in uploads_in_bad_state:
                uploads_in_bad_state["file_upload_missing"] = []
            uploads_in_bad_state["file_upload_missing"].append(file_name)
            upload_in_bad_state_names.append(file_name)
                

    referenced_set = set(referenced_files)
    missing = sorted(list(referenced_set - {file["name"] for file in fully_uploaded} - set(upload_in_bad_state_names)))
    extra_uploads = [file for file in fully_uploaded if file["name"] not in referenced_set]
    fully_uploaded = [file for file in fully_uploaded if file["name"] in referenced_set]
    acceptable_statuses = {
        SubmissionCloudUpload.STATUS_UPLOADED_WITH_CHECKED_CHECKSUM,
        SubmissionCloudUpload.STATUS_IS_TRANSFERRED_WITH_CHECKED_CHECKSUM,
    }
    # With the FTP checksum disabled, a completed transfer is not a problem.
    # The "checksum-check wasn't executed" headline stays in BAD_STATES for when
    # the check is enabled again and the status is still transferred.
    if not ENA_POST_TRANSFER_CHECKSUM_ENABLED:
        acceptable_statuses.add(SubmissionCloudUpload.STATUS_IS_TRANSFERRED)
    uploads_with_issues = [file for file in fully_uploaded if file["status"] not in acceptable_statuses]
    uploads_successfull = [file for file in fully_uploaded if file["status"] in acceptable_statuses and file["name"] not in upload_in_bad_state_names]

    message = f"{len(referenced_set)} files were referenced, {len(uploads_successfull)} were provided correctly.\n"
    status = "SUCCESS"
    if extra_uploads:
        status = "INFO"
        message = "There are extra files uploaded, that are not referenced in the meta CSV.\n"
    if missing:
        status = "WARNING"
        message += "Some files are still missing. Please upload them to get a full report.\n"
    if uploads_with_issues:
        status = "WARNING"
        message += "Some files are in bad states. Please check on them before continuing.\n"
    if duplicates_in_csv:
        status = "ERROR"
        message += "Some files were referenced multiple times in the CSV. Please correct the CSV before continuing.\n"
    if uploads_in_bad_state:
        status = "ERROR"
        message += "Some files were not uploaded correctly. Please reupload them before continuing.\n"        
    
    return {
        "submission_id": submission.pk,
        "meta_cloud_upload_id": meta_upload.pk,
        "meta_cloud_upload_name": f"{meta_upload}",
        "total_referenced": len(referenced_set),
        "total_uploaded": len(fully_uploaded),
        "success_count": len(uploads_successfull),
        "error_count": len(upload_in_bad_state_names) + len(missing),
        "warning_count": len(uploads_with_issues),
        "info_count": len(extra_uploads),
        "found": fully_uploaded,
        "found_with_problems": group_uploads_by_status(uploads_with_issues),
        "missing": missing,
        "duplicates_in_csv": duplicates_in_csv,
        "extra_uploads": extra_uploads,
        "uploads_in_bad_state": uploads_in_bad_state,
        "message": message,
        "status": status
    }


def group_uploads_by_status(uploads):
    uploads_in_bad_state = {}
    for upload in uploads:
        key = f"cloud_upload_state_{upload['status']}"
        if key not in uploads_in_bad_state:
            uploads_in_bad_state[key] = []
        uploads_in_bad_state[key].append(_normalize_filename(upload['name']))
    
    return uploads_in_bad_state
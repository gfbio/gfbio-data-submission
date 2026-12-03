import logging
from kombu.utils import json
from config.celery_app import app

from gfbio_submissions.brokerage.utils.jira import JiraClient
from gfbio_submissions.brokerage.utils.task_utils import get_submission_and_site_configuration
from gfbio_submissions.brokerage.utils.upload_report import BAD_STATES, generate_upload_report, get_referenced_files_from_metadata_file

from ...models.submission_cloud_upload import SubmissionCloudUpload
from ...models.task_progress_report import TaskProgressReport
from ..submission_task import SubmissionTask

logger = logging.getLogger(__name__)


@app.task(
    base=SubmissionTask,
    bind=True,
    name="tasks.check_meta_referenced_files_in_cloud_uploads_task",
)
def check_meta_referenced_files_in_cloud_uploads_task(self, previous_task_result=None, submission_id=None):
    # Create initial report entry
    report, created = TaskProgressReport.objects.create_initial_report(submission=None, task=self)

    if previous_task_result == TaskProgressReport.CANCELLED:
        logger.warning(
            "check_meta_referenced_files_in_cloud_uploads_task | previous task reported=CANCELLED | submission_id=%s",
            submission_id,
        )
        return TaskProgressReport.CANCELLED

    submission, site_configuration = get_submission_and_site_configuration(
        submission_id=submission_id, task=self, include_closed=True
    )
    if submission == TaskProgressReport.CANCELLED:
        logger.error(
            "check_meta_referenced_files_in_cloud_uploads_task | submission does not exist | submission_id=%s",
            submission_id,
        )
        return TaskProgressReport.CANCELLED

    report.submission = submission
    report.save()

    # Find meta CSV among cloud uploads
    meta_qs = SubmissionCloudUpload.objects.exclude(status=SubmissionCloudUpload.STATUS_DELETED).filter(submission=submission, meta_data=True).order_by("-modified")
    if meta_qs.count() == 0:
        msg = "No meta CSV cloud upload found for this submission"
        logger.error(
            "check_meta_referenced_files_in_cloud_uploads_task | %s | submission_id=%s",
            msg,
            submission_id,
        )
        report.task_exception_info = json.dumps({"error": msg})
        report.save()
        return TaskProgressReport.CANCELLED
    if meta_qs.count() > 1:
        pks = list(meta_qs.values_list("pk", flat=True))
        msg = f"Multiple meta CSV cloud uploads found: {pks}"
        logger.error(
            "check_meta_referenced_files_in_cloud_uploads_task | %s | submission_id=%s",
            msg,
            submission_id,
        )
        report.task_exception_info = json.dumps({"error": msg, "meta_upload_ids": pks})
        report.save()
        return TaskProgressReport.CANCELLED
    meta_upload = meta_qs.first()
    if meta_upload.file_upload is None or not meta_upload.file_upload.uploaded_file.url:
        msg = "Meta CSV cloud upload has no associated file or url"
        logger.error(
            "check_meta_referenced_files_in_cloud_uploads_task | %s | submission_id=%s",
            msg,
            submission_id,
        )
        report.task_exception_info = json.dumps({"error": msg, "meta_upload_id": meta_upload.pk})
        report.save()
        return TaskProgressReport.CANCELLED

    referenced_files = get_referenced_files_from_metadata_file(meta_upload, submission)
    upload_report = generate_upload_report(submission, meta_upload, referenced_files)

    logger.info(
        "check_meta_referenced_files_in_cloud_uploads_task | submission_id=%s | result=%s",
        submission_id,
        upload_report,
    )

    jira_message = generate_jira_message(upload_report)
    send_completeness_report_to_jira(submission, site_configuration, jira_message)
    return upload_report


def generate_jira_message(result):
    jira_message = f"Check for referenced files in csv-meta-file was executed for '{result['meta_cloud_upload_name']}' "
    if result['missing'] or result['duplicates_in_csv'] or result['found_with_problems']:
        jira_message = "{color:#de350b}" + jira_message + "with errors! {color}"
    elif result['extra_uploads'] or result['uploads_in_bad_state']:
        jira_message = "{color:#ff8b00}" + jira_message + "with warnings {color}"
    else:
        jira_message = "{color:#00875a}" + jira_message + "successfully {color}"
    
    jira_message = f"h3. {jira_message} \n\n"
    jira_message += f"Files in csv: {result['total_referenced']} | files uploaded: {result['total_uploaded']}\n\n"

    if result['duplicates_in_csv']:
        jira_message += "h4. The following files are referenced multiple times in the csv:\n"
        jira_message += "\n".join([f"- {file}" for file in result['duplicates_in_csv']]) + "\n\n"

    if result['found_with_problems']:
        jira_message += "h4. Files that were uploaded and referenced, but ran into problems:\n"
        jira_message += append_problems_grouped(result['found_with_problems'])

    if result['missing']:
        jira_message += "h4. Files missing (referenced in csv, but were not uploaded or have issues):\n"
        jira_message += "\n".join([f"- {file}" for file in result['missing']]) + "\n\n"

    if result['extra_uploads']:
        jira_message += "h4. Files that were uploaded, but not referenced in the csv:\n"
        jira_message += "\n".join([f"- {file['name']}" for file in result['extra_uploads']]) + "\n\n"
    
    if result['uploads_in_bad_state']:
        jira_message += "h4. Some files ran into problems while being processed (please check them and set their state to DELETED if no loger of concern):\n"
        jira_message += append_problems_grouped(result['uploads_in_bad_state'])
    return jira_message


def append_problems_grouped(uploads):
    jira_message = ""
    for state in BAD_STATES:
        if state['key'] in uploads:
            jira_message += state['headline'] + "\n"
            jira_message += "\n".join([f"- {file}" for file in uploads[state['key']]]) + "\n\n"
    for key in uploads:
        if key not in [state["key"] for state in BAD_STATES]:
            jira_message += f"Some files have the unexpected state {key} (please maybe contact an Admin about this): \n"
            jira_message += "\n".join([f"- {file}" for file in uploads[key]]) + "\n\n"
    return jira_message


def send_completeness_report_to_jira(submission, site_configuration, jira_message):
    jira_client = JiraClient(resource=site_configuration.helpdesk_server)
    reference = submission.get_primary_helpdesk_reference()
    jira_client.add_comment(key_or_issue=reference.reference_key, text=jira_message, is_internal=True)

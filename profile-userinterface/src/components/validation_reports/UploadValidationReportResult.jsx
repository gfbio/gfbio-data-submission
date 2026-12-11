import PropTypes from "prop-types";
import { ROUTER_URL_VALIDATIONS } from "../../settings.jsx";
import { useEffect, useState } from "react";
import getValidationStatusIcon from "./utils.jsx";
import getUploadValidationReport from "../../api/getUploadValidationReport.jsx";

const UploadValidationReportResult = ({ submissionData, setValidationResults }) => {
    const [uploadValidationReport, setUploadValidationReport] = useState(null);
    const [isFetchingLatestReport, setIsFetchingLatestReport] = useState(false);

    useEffect(() => {
        const brokerSubmissionId = submissionData?.broker_submission_id;
        if (!brokerSubmissionId) {
            setIsFetchingLatestReport(false);
            setUploadValidationReport(null);
            return;
        }

        setIsFetchingLatestReport(true);

        getUploadValidationReport(brokerSubmissionId)
            .then(report => {
                if (report) {
                    setUploadValidationReport(report);
                    setValidationResults(prev => ({ ...prev, upload: report.status }));
                }
            })
            .catch(() => {
                setUploadValidationReport(null);
            })
            .finally(() => {
                setIsFetchingLatestReport(false);
            });
    }, [submissionData?.broker_submission_id]);
    
	return <>
        <div className="data-field" title={uploadValidationReport?.message}>
            {uploadValidationReport ? (
                <span className="validation-report-status d-flex justify-content-between align-items-center">
                    <a
                        href={
                            ROUTER_URL_VALIDATIONS
                            + `${submissionData.broker_submission_id}/files/`
                        }
                        target="_blank"
                        rel="noopener noreferrer"
                        className="external"
                    >
                        File validation report
                    </a>
                    {getValidationStatusIcon([uploadValidationReport?.status])}
                </span>
            ) : isFetchingLatestReport ? (
                <span className="validation-report-status d-flex justify-content-between align-items-center">
                    <span>Loading upload report...</span>
                    <i className="fa fa-spinner fa-spin p-0" aria-hidden="true" />
                </span>
            ) : (
                'No upload report available'
            )}
        </div>
    </>;
};

UploadValidationReportResult.propTypes = {
    submissionData: PropTypes.object,
    setValidationResults: PropTypes.func
};

export default UploadValidationReportResult;

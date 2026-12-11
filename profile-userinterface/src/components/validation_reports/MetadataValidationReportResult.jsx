import PropTypes from "prop-types";
import { ROUTER_URL_VALIDATIONS } from "../../settings.jsx";
import { useEffect, useState } from "react";
import getLatestValidationReport from "../../api/getLatestValidationReport.jsx";
import getValidationStatusIcon from "./utils.jsx";


const MetadataValidationReportResult = ({ submissionData, setValidationResults }) => {

    const [latestValidationReport, setLatestValidationReport] = useState(null);
    const [isFetchingLatestReport, setIsFetchingLatestReport] = useState(false);

    useEffect(() => {
        const brokerSubmissionId = submissionData?.broker_submission_id;
        if (!brokerSubmissionId) {
            setIsFetchingLatestReport(false);
            setLatestValidationReport(null);
            return;
        }

        setIsFetchingLatestReport(true);

        getLatestValidationReport(brokerSubmissionId)
            .then(report => {
                if (report) {
                    setLatestValidationReport(report);
                    setValidationResults(prev => ({ ...prev, metadata: report.status }));
                }
            })
            .catch(() => {
                setLatestValidationReport(null);
            })
            .finally(() => {
                setIsFetchingLatestReport(false);
            });
    }, [submissionData?.broker_submission_id]);

    const validationReport = latestValidationReport ?? submissionData?.validation_reports;
    
	return <>
        <div className="data-field">
            {validationReport ? (
                <span className="validation-report-status d-flex justify-content-between align-items-center">
                    <a
                        href={
                            ROUTER_URL_VALIDATIONS
                            + `${submissionData.broker_submission_id}/validation-report/${validationReport.id}/`
                        }
                        target="_blank"
                        rel="noopener noreferrer"
                        className="external"
                    >
                        Metadata validation report
                    </a>
                    {getValidationStatusIcon([validationReport?.status])}
                </span>
            ) : isFetchingLatestReport ? (
                <span className="validation-report-status d-flex justify-content-between align-items-center">
                    <span>Loading latest validation report...</span>
                    <i className="fa fa-spinner fa-spin p-0" aria-hidden="true" />
                </span>
            ) : (
                'No validation report available'
            )}
        </div>
    </>;
};


MetadataValidationReportResult.propTypes = {
    submissionData: PropTypes.object,
    setValidationResults: PropTypes.func
};

export default MetadataValidationReportResult;

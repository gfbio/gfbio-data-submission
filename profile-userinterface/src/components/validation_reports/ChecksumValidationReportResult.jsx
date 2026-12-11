import PropTypes from "prop-types";
import { ROUTER_URL_VALIDATIONS } from "../../settings.jsx";
import { useEffect, useState } from "react";
import getChecksumValidationReport from "../../api/getChecksumValidationReport.jsx";
import getValidationStatusIcon from "./utils.jsx";

const ChecksumValidationReportResult = ({ submissionData, setValidationResults }) => {
    const [checksumValidationReport, setChecksumValidationReport] = useState(null);
    const [isFetchingLatestReport, setIsFetchingLatestReport] = useState(false);

    useEffect(() => {
        const brokerSubmissionId = submissionData?.broker_submission_id;
        if (!brokerSubmissionId) {
            setIsFetchingLatestReport(false);
            setChecksumValidationReport(null);
            return;
        }

        setIsFetchingLatestReport(true);

        getChecksumValidationReport(brokerSubmissionId)
            .then(report => {
                if (report) {
                    setChecksumValidationReport(report);
                    setValidationResults(prev => ({ ...prev, checksum: report.status }));
                }
            })
            .catch(() => {
                setChecksumValidationReport(null);
            })
            .finally(() => {
                setIsFetchingLatestReport(false);
            });
    }, [submissionData?.broker_submission_id]);
    
	return <>
        <div className="data-field" title={checksumValidationReport?.message}>
            {checksumValidationReport ? (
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
                        Checksum validation report
                    </a>
                    {getValidationStatusIcon([checksumValidationReport?.status])}
                </span>
            ) : isFetchingLatestReport ? (
                getValidationStatusIcon(["PENDING"])
            ) : (
                'No checksum report available'
            )}
        </div>
    </>;
};


ChecksumValidationReportResult.propTypes = {
    submissionData: PropTypes.object,
    setValidationResults: PropTypes.func
};

export default ChecksumValidationReportResult;

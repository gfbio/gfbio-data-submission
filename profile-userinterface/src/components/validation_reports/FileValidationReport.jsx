import {useEffect, useState} from "react";
import {useParams, useNavigate} from "react-router-dom";
import {Loader} from "@mantine/core";
import NavigationMenu from "../NavigationMenu.jsx";
import getChecksumValidationReport from "../../api/getChecksumValidationReport.jsx";
import getUploadValidationReport from "../../api/getUploadValidationReport.jsx";

const FileValidationReport = () => {
    const {brokerageId} = useParams();

    const [checksumValidationReport, setChecksumValidationReport] = useState(null);
    const [uploadValidationReport, setUploadValidationReport] = useState(null);

    useEffect(() => {
        getChecksumValidationReport(brokerageId)
            .then(report => {
                if (report) {
                    setChecksumValidationReport(report);
                }
            })
            .catch(() => {
                setChecksumValidationReport(null);
            })
    }, [brokerageId]);

    useEffect(() => {
        getUploadValidationReport(brokerageId)
            .then(report => {
                if (report) {
                    setUploadValidationReport(report);
                }
            })
            .catch(() => {
                setUploadValidationReport(null);
            })
    }, [brokerageId]);

    if (!uploadValidationReport || !checksumValidationReport) {
        return (
            <>
                <NavigationMenu />
                <div className="validation-report-container">
                    <div className="text-center py-5">
                        <Loader size="lg" />
                    </div>
                </div>
            </>
        );
    }

    return (
        <>
            <NavigationMenu />
            <div className="validation-report-container">
                <div className="container mt-4">
                    <h2 className="mandatory">Upload completeness Validation Report</h2>
                    <pre className="bg-light p-2 border rounded">
                        {JSON.stringify(uploadValidationReport || {}, null, 2)}
                    </pre>

                    <h2 className="mandatory">Upload Checksum Validation Report</h2>
                    <pre className="bg-light p-2 border rounded">
                        {JSON.stringify(checksumValidationReport || {}, null, 2)}
                    </pre>
                </div>
            </div>
        </>
    );
};

export default FileValidationReport;
